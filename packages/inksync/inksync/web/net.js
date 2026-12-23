// 同步通道（手写板的「传输」），协议 v2（docs/design/inksync-interface.zh-CN.md）。
//
// 手写板只通过下面这组成员使用传输，自定义传输实现同样的成员即可：
//
//   connect()              开始同步；收到的消息交给 onMessage，状态变化交给 onStatus
//   open(board, options)   在同一连接上换一块白板（options：create、readonly）
//   send(msg)              发一条控制消息（例如 unlock），发不出去返回 false
//   sendLive(msg)          实时笔迹，丢了无妨
//   sendOp(op)             正式操作，返回 cid；收到回执前留在 outbox 里，并记下所属的白板
//   restoreOutbox(items)   把上次没发出去的操作放回 outbox
//   close()                停止同步
//   outbox / boardId / lastSeq / epoch / status   手写板读写的状态
//
// Net 是 WebSocket 实现：断线重连、按序号补齐、离线操作排队。LocalTransport 不连任何
// 服务器，内容由宿主通过手写板的事件自行保存。

export const PROTOCOL = 2;
// 服务端可能不声不响地没了：Mac 睡着、网络断开、应用卡住时，连接不会报错也不会关闭。浏览器自己要
// 等很久才认：正在连的等 1 到 4 分钟，close() 之后等对方回话又是 60 秒，WebKit 干脆一直不报 onclose
// （docs/backlog/027）。所以每一步都自己限时，到点就扔下这条连接另起一条，不等浏览器。
const CONNECT_TIMEOUT = 5000; // 从开始连到连接打开
const PING_INTERVAL = 4000;
const SILENCE_LIMIT = 10000; // 发过 ping 还这么久没收到任何消息，算断开
const JOIN_LIMIT = 20000; // 刚连上、整块白板还在传的时候宽一些：传完之前别的消息都排在它后面
const PROBE_TIMEOUT = 3000; // 回到前台时先问一声，这么久没回音就重连
const WATCH_INTERVAL = 1000;
// 最后一档也是 Mac 回来之后最多要等的时间
const BACKOFF = [400, 800, 1500, 3000];

export class Net {
  /**
   * @param {object} options
   * @param {string} options.clientId
   * @param {string} [options.device]   只用于服务端日志，例如 "ipad"
   * @param {object} [options.target]   {space, board, create, readonly, follow}
   * @param {string} [options.url]      WebSocket 地址；省略时连本页所在服务的 /ws
   */
  constructor({ clientId, device, target, url, onMessage, onStatus }) {
    this.clientId = clientId;
    this.device = device || "";
    this.url = url || null;
    this.target = { space: "", follow: false, ...(target || {}) };
    this.onMessage = onMessage;
    this.onStatus = onStatus || (() => {});
    this.onOutboxChange = () => {};
    this.ws = null;
    // 当前显示的白板；跟随模式下由服务端决定
    this.boardId = this.target.follow ? null : this.target.board || null;
    this.lastSeq = 0;
    this.epoch = null;
    this.outbox = []; // [{cid, board, op}]：尚未收到回执的操作，重连后按序重发
    this.opCounter = 0;
    this.status = "offline";
    this.attempt = 0;
    this.refused = null; // 服务端拒绝了握手的原因；之后不再重连
    this._joined = false;
    this._timer = 0;
    this._connectTimer = 0;
    this._watchTimer = 0;
    this._watchedAt = 0;
    this._pingAt = 0;
    this._silentSince = 0; // 最近一次收到消息的时刻
    this._closed = false;

    this._onOnline = () => this.connect(true);
    this._onFocus = () => this._wake();
    this._onVisible = () => {
      if (!document.hidden) this._wake();
    };
    addEventListener("online", this._onOnline);
    addEventListener("focus", this._onFocus);
    document.addEventListener("visibilitychange", this._onVisible);
  }

  /** 停止同步：断开连接，不再重连。手写板被移除时调用。 */
  close() {
    this._closed = true;
    clearTimeout(this._timer);
    removeEventListener("online", this._onOnline);
    removeEventListener("focus", this._onFocus);
    document.removeEventListener("visibilitychange", this._onVisible);
    this._drop();
  }

  get online() {
    return this.ws && this.ws.readyState === WebSocket.OPEN;
  }

  /** 服务端已经把白板给了这条连接，之后一直有回音。 */
  get joined() {
    return !!this.online && this._joined;
  }

  /**
   * 扔下现在这条连接。先摘掉它的回调：对方没有回音时，它的 onclose 可能几十秒后才来，
   * 那时新的连接早就好了，不能再被它标成断开。
   */
  _drop() {
    clearTimeout(this._connectTimer);
    clearInterval(this._watchTimer);
    const ws = this.ws;
    this.ws = null;
    this._joined = false;
    if (!ws) return;
    ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
    try {
      ws.close();
    } catch (err) {
      /* 忽略：本来就是要丢掉这条连接 */
    }
  }

  /** 这条连接没用了（对方关了，或者没有回音）：标成断开，过一会儿再连。 */
  _lost() {
    this._drop();
    this._setStatus("offline");
    this._scheduleReconnect();
  }

  /** 回到前台、窗口重新得到焦点：没连着就马上连；看着连着的先问一声，睡了一觉的连接多半已经死了。 */
  _wake() {
    if (this.online) this._probe();
    else this.connect(false);
  }

  _probe() {
    if (!this._joined) {
      this._silentSince = Date.now(); // 白板还在传，重新给足时间
      return;
    }
    this._silentSince = Date.now() - SILENCE_LIMIT + PROBE_TIMEOUT;
    this._pingAt = Date.now();
    this.send({ t: "ping", ts: Date.now() });
  }

  _setStatus(status) {
    if (this.status === status) return;
    this.status = status;
    this.onStatus(status);
  }

  _hello() {
    const target = this.target;
    const msg = {
      t: "hello",
      v: PROTOCOL,
      client: this.clientId,
      space: target.space || "",
      since: this.lastSeq,
      epoch: this.epoch,
      device: this.device,
    };
    if (target.follow) {
      msg.follow = true;
      msg.board = this.boardId;
    } else {
      msg.board = target.board;
      if (target.create) msg.create = target.create;
      if (this.boardId !== target.board) {
        msg.since = 0;
        msg.epoch = null;
      }
    }
    if (target.readonly) msg.readonly = true;
    return msg;
  }

  connect(force = false) {
    if (this._closed || this.refused) return;
    if (this.online && !force) return;
    if (!force && this.ws && this.ws.readyState === WebSocket.CONNECTING) return;
    clearTimeout(this._timer);
    this._drop();

    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(this.url || `${protocol}//${location.host}/ws`);
    this.ws = ws;
    this._setStatus("syncing");
    this._connectTimer = setTimeout(() => this._lost(), CONNECT_TIMEOUT);

    ws.onopen = () => {
      clearTimeout(this._connectTimer);
      ws.send(JSON.stringify(this._hello()));
      this._watch();
    };

    ws.onmessage = (event) => {
      this._silentSince = Date.now();
      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (err) {
        console.warn("net 收到的消息不是 JSON，丢掉", err);
        return;
      }
      this._receive(msg);
    };

    ws.onclose = ws.onerror = () => this._lost();
  }

  _receive(msg) {
    const kind = msg.t;
    if (kind === "pong") return;
    if (kind === "ack") {
      this._ack(msg);
      return;
    }
    if (kind === "error" && !this._joined) {
      // 握手被拒：服务端会关掉连接，不再重连（重连只会得到同样的回答）
      this.refused = msg.reason || "error";
    }
    const snapshot = kind === "init" || kind === "sync" || kind === "switch";
    if (snapshot) {
      this._joined = true;
      this.attempt = 0;
      if (msg.board && msg.board.id) this.boardId = msg.board.id;
      if (msg.epoch) this.epoch = msg.epoch;
      if (typeof msg.seq === "number") this.lastSeq = msg.seq;
      this._setStatus("online");
    } else if (kind === "op" && msg.op && typeof msg.op.seq === "number") {
      if (!msg.board || msg.board === this.boardId) this.lastSeq = msg.op.seq;
    }
    this.onMessage(msg);
    if (snapshot) this._flush();
  }

  _scheduleReconnect() {
    if (this._closed || this.refused) return;
    const delay = BACKOFF[Math.min(this.attempt, BACKOFF.length - 1)];
    this.attempt += 1;
    clearTimeout(this._timer);
    this._timer = setTimeout(() => this.connect(), delay);
  }

  /** 服务端拒绝握手之后，宿主改好条件（例如换了白板）再试。 */
  retry() {
    this.refused = null;
    this.connect(true);
  }

  /** 盯着这条连接：隔一会儿 ping 一下，太久没有回音就当它断了。 */
  _watch() {
    this._silentSince = this._pingAt = this._watchedAt = Date.now();
    clearInterval(this._watchTimer);
    this._watchTimer = setInterval(() => {
      const now = Date.now();
      // 计时器自己停过（切到后台、iPad 锁屏）：这段时间收不到消息不能怪对方，先问一声再说
      const slept = now - this._watchedAt > WATCH_INTERVAL + PROBE_TIMEOUT;
      this._watchedAt = now;
      if (slept) {
        this._probe();
        return;
      }
      if (now - this._silentSince > (this._joined ? SILENCE_LIMIT : JOIN_LIMIT)) {
        this._lost();
        return;
      }
      if (now - this._pingAt >= PING_INTERVAL) {
        this._pingAt = now;
        this.send({ t: "ping", ts: now });
      }
    }, WATCH_INTERVAL);
  }

  send(msg) {
    if (!this.online) return false;
    try {
      this.ws.send(JSON.stringify(msg));
      return true;
    } catch (err) {
      console.warn(`net.send 发不出 ${msg && msg.t}`, err);
      return false;
    }
  }

  /** 在同一连接上换一块白板。``since``/``epoch`` 用调用方设好的 lastSeq/epoch（来自本地缓存）。 */
  open(board, { create, readonly } = {}) {
    this.target = { ...this.target, board, create, readonly: !!readonly, follow: false };
    this.boardId = board;
    const msg = { t: "open", board, since: this.lastSeq, epoch: this.epoch };
    if (create) msg.create = create;
    if (readonly) msg.readonly = true;
    if (this.refused) {
      this.retry();
      return;
    }
    if (!this.send(msg)) this.connect(true);
  }

  /** 实时笔迹：掉线时直接丢弃，笔画结束时的正式操作会补上。 */
  sendLive(msg) {
    this.send(msg);
  }

  /** 正式操作：进待发队列，收到回执才移除，断线重连后重发。 */
  sendOp(op) {
    // 用自增计数器而不是队列长度，避免回执之后再发时撞上同一个 cid。
    const cid = `${this.clientId}-${Date.now().toString(36)}-${(this.opCounter++).toString(36)}`;
    const item = { cid, board: this.boardId, op };
    this.outbox.push(item);
    this.onOutboxChange(this.outbox);
    this.send({ t: "op", cid, board: item.board, op });
    return cid;
  }

  restoreOutbox(items) {
    if (!Array.isArray(items) || !items.length) return;
    const known = new Set(this.outbox.map((item) => item.cid));
    for (const item of items) {
      if (item && item.cid && item.op && !known.has(item.cid)) this.outbox.push(item);
    }
    this._flush();
  }

  _ack(msg) {
    const index = this.outbox.findIndex((item) => item.cid === msg.cid);
    const item = index >= 0 ? this.outbox[index] : null;
    if (index >= 0) {
      this.outbox.splice(index, 1);
      this.onOutboxChange(this.outbox);
    }
    const board = msg.board || (item && item.board) || this.boardId;
    if (typeof msg.seq === "number" && board === this.boardId) this.lastSeq = Math.max(this.lastSeq, msg.seq);
    if (msg.rejected && item) {
      this.onMessage({ t: "rejected", board, op: item.op, reason: msg.rejected });
    } else if (msg.op) {
      this.onMessage({ t: "op", op: msg.op, src: this.clientId, mine: true, board });
    }
    this._setStatus(this.outbox.length ? "syncing" : "online");
  }

  _flush() {
    for (const item of this.outbox) {
      this.send({ t: "op", cid: item.cid, board: item.board || this.boardId, op: item.op });
    }
    this._setStatus(this.outbox.length ? "syncing" : "online");
  }
}

/**
 * 不同步的传输：操作只在本机生效，不需要服务器。
 *
 * 状态固定为 "local"，outbox 始终为空。宿主通过手写板的 ``op`` 事件或
 * ``snapshot()`` 拿到内容自行保存，下次用 ``initial`` 选项或 ``load()`` 放回来。
 */
export class LocalTransport {
  constructor({ onStatus, target } = {}) {
    this.local = true;
    this.onStatus = onStatus || (() => {});
    this.onOutboxChange = () => {};
    this.outbox = [];
    this.boardId = (target && target.board) || null;
    this.lastSeq = 0;
    this.epoch = null;
    this.status = "local";
    this.counter = 0;
  }

  connect() {
    this.onStatus("local");
  }

  open(board) {
    this.boardId = board;
  }

  send() {
    return false;
  }

  sendLive() {}

  sendOp() {
    this.counter += 1;
    return `local-${this.counter}`;
  }

  restoreOutbox() {}

  close() {}
}
