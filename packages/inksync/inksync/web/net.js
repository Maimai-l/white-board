// 同步通道（手写板的「传输」），协议 v2（docs/design/inksync-interface.zh-CN.md）。
//
// 手写板只通过下面这组成员使用传输，自定义传输实现同样的成员即可：
//
//   connect()              开始同步；收到的消息交给 onMessage，状态变化交给 onStatus
//   open(board, options)   在同一连接上换一块白板（options：create、readonly）
//   send(msg)              发一条控制消息（例如 unlock），发不出去返回 false
//   sendLive(msg)          实时笔迹，丢了无妨
//   sendOp(op, from)       正式操作，返回 cid；收到回执前留在 outbox 里。from 是写它的那块白板
//                          {board, epoch, transient, base}，board、epoch 省略时是现在这块。base 是
//                          改掉、删掉的文字框原来的样子 {编号: 文字框}，服务端用它合并别人的改动
//   restoreOutbox(items)   把上次没发出去的操作放回 outbox
//   onOutboxChange(item)   手写板设的回调，待发队列变了就要调用：sendOp 刚放进去的那一项作参数，手写板当场把它
//                          记进本地缓存，刷新也不丢；收到回执等别的变化不带参数。每项至少有 {cid, n, board, op}，
//                          n 随先后增大；临时白板的带 transient，不存
//   beforeSnapshot()       手写板设的回调，换上收到的整块或差量之前调用（可以不调用）：攒着的擦除先进待发队列
//   close()                停止同步
//   outbox / boardId / lastSeq / epoch / status   手写板读写的状态
//   merges                 服务端会不会合并文字框（1.3 和更早的不会）
//
// Net 是 WebSocket 实现：断线重连、按序号补齐、离线操作排队。LocalTransport 不连任何
// 服务器，内容由宿主通过手写板的事件自行保存。

import { carry, layoutIn, movesSince } from "./moves.js";
import { eachStroke, fitted, mergeOutbox, withoutStrokes } from "./ops.js";
import { reportError } from "./report.js";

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
// 服务端不收时留在队列里的操作：写上去的和擦掉的一起留，先写后擦的东西才不会只留下写的
const INK_OPS = new Set(["add", "restore", "update", "remove", "mask", "tag"]);
const CONTENT_OPS = new Set(["add", "restore", "update"]);
// 服务端收下之后过几秒才存盘（自动保存一轮 3 秒，卡住的 20 秒后算没存上）。这么久之内收下的多留一份：
// 那几秒里断电、应用退出了，重连后再发一次，见 _bringBack
const UNSAVED_FOR = 30000;
const RECENT_LIMIT = 4000;
const HOLD_REASONS = new Set(["denied", "locked", "deleted", "error"]);

/**
 * 两个 epoch 是不是同一块白板的。epoch 里带着白板的标记（``<随机>.<时刻>.<标记>-<签名>``，签名前可能还有
 * 版面，见 moves.js）：删掉之后又用同一个 id 新建的是另一块，标记不同。没带标记的（旧版本给的）看不出来，当成同一块。
 */
export function sameBoard(a, b) {
  const [one, two] = [a, b].map((epoch) => String(epoch || "").split("-")[0].split(".")[2]);
  return !one || !two || one === two;
}

const sameItemBoard = (a, b) => a.board === b.board && sameBoard(a.epoch, b.epoch);

export class Net {
  /**
   * @param {object} options
   * @param {string} options.clientId
   * @param {string} [options.device]   只用于服务端日志，例如 "ipad"
   * @param {object} [options.target]   {space, board, create, readonly, follow}
   * @param {string} [options.url]      WebSocket 地址；省略时连本页所在服务的 /ws
   * @param {Function} [options.Socket] 用什么连，默认是浏览器的 WebSocket；iPad App 代连时是 app-host.js 的
   *     AppSocket（接口相同）
   */
  constructor({ clientId, device, target, url, Socket, onMessage, onStatus }) {
    this.Socket = Socket || null; // 没给就在连的时候取 window 上的：宿主页面可能后来才换掉它
    this.clientId = clientId;
    this.device = device || "";
    this.url = url || null;
    this.target = { space: "", follow: false, ...(target || {}) };
    this.onMessage = onMessage;
    this.onStatus = onStatus || (() => {});
    this.onOutboxChange = () => {}; // 参数是刚写的一项；别的变化没有参数
    this.beforeSnapshot = () => {}; // 要换上收到的白板了（参数是那条消息）：还攒着没写进待发队列的，现在写
    this._order = 0;
    this.ws = null;
    // 当前显示的白板；跟随模式下由服务端决定
    this.boardId = this.target.follow ? null : this.target.board || null;
    this.lastSeq = 0;
    this.epoch = null;
    // [{cid, n, board, op, epoch?, transient?, base?, covers?, run?, link?, held?, since?}]：尚未收到回执的操作，
    // 重连后按序重发。n 是写的先后；held 是服务端不收的原因：内容留着，见 _hold，since 是什么时候开始的；covers 是
    // 并进这一条的操作编号；run、link 是发给了服务端的哪一次运行、从哪条连接发的
    this.outbox = [];
    this._recent = []; // 刚收下、服务端可能还没存盘的操作：[{item, at}]，见 UNSAVED_FOR
    this._heardAt = 0; // 收下它们的那个服务端最近一次有消息的时刻：断开、重启之后不再往前走
    this._unsaved = false; // 服务端说有白板存不进去，留着的就一直留
    this.merges = true;
    this.run = null; // 现在这个服务端进程的编号
    this._link = 0; // 第几条连接
    this.opCounter = 0;
    this.status = "offline";
    this.attempt = 0;
    this.refused = null; // 服务端拒绝了握手的原因；之后不再重连
    // 页面和服务端不是同一个版本，又不能重新载入成一样的（iPad App 自己带着页面，pad.js 的 checkVersion）：说
    // 不合法的也许只是另一个版本还不认得，留着，等两边一样了再送
    this.keepInvalid = false;
    this._joined = false;
    this._admitted = !!this.target.readonly; // 服务端上现在是不是只读的，见 _answered
    this._asks = 0; // 要了几次白板，还没回答
    this._loading = false; // 要了白板，还没给
    this._askedAt = 0; // 什么时候要的
    this._given = null; // 上次收到的整块或差量：哪块白板、它的 epoch、白板信息和笔画
    this._handling = false; // 手写板正在换上收到的白板
    this.astray = false; // 有一条消息没处理成，见 _deliver
    this._timer = 0;
    this._connectTimer = 0;
    this._watchTimer = 0;
    this._watchedAt = 0;
    this._pingAt = 0;
    this._silentSince = 0; // 最近一次收到消息的时刻
    this._restarted = false; // 服务端重启过，收下的还没核对，见 _bringBack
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
   * 那时新的连接早就好了，不能再被它标成断开。``lost``：不是不要它了，是对方没了。
   */
  _drop(lost = false) {
    clearTimeout(this._connectTimer);
    clearInterval(this._watchTimer);
    const ws = this.ws;
    this.ws = null;
    this._joined = false;
    if (!ws) return;
    ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
    try {
      if (lost && ws.lost) ws.lost(); // iPad App 代连的（app-host.js 的 AppSocket）：App 也要知道
      else ws.close();
    } catch (err) {
      /* 忽略：本来就是要丢掉这条连接 */
    }
  }

  /** 这条连接没用了（对方关了，或者没有回音）：标成断开，过一会儿再连。 */
  _lost() {
    this._drop(true);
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
    this._link += 1;
    this._asks = 1;
    this._loading = true;
    this._askedAt = Date.now();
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
    if (this.astray) {
      msg.since = 0;
      msg.epoch = null;
    }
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
    if (target.readonly) msg.readonly = true; // 不发待发队列，见 _ready
    msg.pending = this._pending();
    // 发过、回执丢了的文字框：服务端可能收了却没照做（删的时候别人正好改过，框留下），那样没有操作可以补，
    // 只补操作的话这台上框就一直没有。取整块
    if (this.outbox.some((item) => item.run && item.base && item.board === msg.board)) {
      msg.since = 0;
      msg.epoch = null;
    }
    return msg;
  }

  connect(force = false) {
    if (this._closed || this.refused) return;
    if (this.online && !force) return;
    if (!force && this.ws && this.ws.readyState === WebSocket.CONNECTING) return;
    clearTimeout(this._timer);
    this._drop();

    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const Socket = this.Socket || WebSocket;
    const ws = new Socket(this.url || `${protocol}//${location.host}/ws`);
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
    // 内容还没到的时候不算：可能已经是重启过的那个，它没有收过这几项
    if (this._joined && !this._restarted) this._heardAt = Date.now();
    if (kind === "pong") {
      // 应答是按顺序来的：要白板之后才发的 ping 都有回音了，白板还没来，就是不会来了（服务端读那块白板时出错）。
      // 不重连的话会一直显示连着，写的都不发
      if (this._loading && msg.ts >= this._askedAt) this._lost();
      return;
    }
    if (kind === "ack") {
      this._ack(msg);
      return;
    }
    if (kind === "error" && !this._joined) {
      // 握手被拒：服务端会关掉连接，不再重连（重连只会得到同样的回答）
      this.refused = msg.reason || "error";
    }
    const snapshot = kind === "init" || kind === "sync" || kind === "switch";
    if (snapshot || (kind === "unsaved" && this._joined)) this._unsaved = !!(kind === "unsaved" ? msg.reason : msg.unsaved);
    if (snapshot) {
      this.beforeSnapshot(msg);
      this._joined = true;
      this._loading = false;
      this.attempt = 0;
      if (msg.server) {
        if (this.run && msg.server.run !== this.run) this._restarted = true;
        this.run = msg.server.run || null;
        this.merges = !!this.run;
      }
      if (msg.board && msg.board.id) this.boardId = msg.board.id;
      if (msg.epoch) this.epoch = msg.epoch;
      if (kind !== "switch") this._answered(msg);
      this._given = { board: this.boardId, epoch: this.epoch, meta: msg.board, strokes: msg.strokes };
      this._settlePending(msg);
      if (msg.strokes) this.astray = false; // 整块到了，不只是要过
      if (typeof msg.seq === "number") this.lastSeq = msg.seq;
      this._setStatus("online");
    } else if (kind === "op" && msg.op && typeof msg.op.seq === "number") {
      if (!msg.board || msg.board === this.boardId) this.lastSeq = msg.op.seq;
    }
    if (kind === "error") {
      this._loading = false; // 没换成，还在原来那块
      this._answered(msg);
    }
    this._handling = snapshot;
    this._deliver(msg);
    this._handling = false;
    if (snapshot || kind === "error") this._flush();
  }

  /**
   * 交给手写板。它或者界面处理时出错，这里照常往下走：不然后面攒着的一直不发，却显示连着，看不出来。
   * 出错的那一条可能没有显示出来，下次连上时取整块对齐。
   */
  _deliver(msg) {
    try {
      this.onMessage(msg);
    } catch (err) {
      console.error(`net._deliver 处理 ${msg.t} 出错`, err);
      reportError("net._deliver 处理消息出错", {
        t: msg.t, message: String((err && err.message) || err), stack: String((err && err.stack) || "").slice(0, 400),
      });
      this.astray = true;
    }
  }

  /**
   * 要的白板有回答了（给了，或者不给）。不给的话，服务端上这条连接还是原来那样，只读不只读也跟着回去，不然没送到的
   * 一直不发。后面又要过一次的不动：等那一次的回答。那样的失败标上 ``superseded``，手写板不当成后一次的。
   */
  _answered(msg) {
    this._asks = Math.max(0, this._asks - 1);
    if (msg.t !== "error") this._admitted = msg.readonly === undefined ? !!this.target.readonly : !!msg.readonly;
    else if (this._asks) msg.superseded = true;
    else this.target = { ...this.target, readonly: this._admitted };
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
    msg.pending = this._pending();
    this._loading = true;
    this._askedAt = Date.now();
    if (this.refused) {
      this.retry();
      return;
    }
    if (this.send(msg)) this._asks += 1;
    else this.connect(true);
  }

  /** 实时笔迹：掉线时直接丢弃，笔画结束时的正式操作会补上。 */
  sendLive(msg) {
    this.send(msg);
  }

  /** 正式操作：进待发队列，收到回执才移除，断线重连后重发。 */
  sendOp(op, { board = this.boardId, epoch = this._epochOf(board), transient = false, base = null } = {}) {
    // 用自增计数器而不是队列长度，避免回执之后再发时撞上同一个 cid。
    const cid = `${this.clientId}-${Date.now().toString(36)}-${(this.opCounter++).toString(36)}`;
    // 带着时间：两个标签页各写各的，存在一起时也按先后排
    this._order = Math.max(this._order + 1, Date.now() * 1000);
    const item = { cid, n: this._order, board, op };
    if (epoch) item.epoch = epoch;
    if (transient) item.transient = true;
    if (base) item.base = base;
    this.outbox.push(item);
    if (this._ready()) this._sendItem(item);
    this.onOutboxChange(item);
    return cid;
  }

  /** 正要重新取整块时 ``epoch`` 是空的，这时写的还是照着上次给的那份写的。 */
  _epochOf(board) {
    return this.epoch || (this._given && this._given.board === board ? this._given.epoch : null);
  }

  /**
   * 白板的内容到了才发：攒着的要先发，这时新写的抢在前面，先后就乱了；而且内容到了之后整个队列会发一遍，
   * 服务端同一个操作只做第一次，留下的就是乱的那次。
   *
   * 只读打开的不发：服务端一律不收。留在队列里，换成能写的再发。正在换上白板时写的（收尾的擦除、正在打的字）
   * 也等一等，同样是排在攒着的后面。
   */
  _ready() {
    return this.joined && !this._loading && !this._handling && !this.target.readonly;
  }

  /**
   * 没收到回执的操作编号，留着的也算：问服务端哪些其实已经收过了，其余的说好由这条连接来发，
   * 之前的连接上晚到的那一份服务端就不收了。并进来的几步也要说：可能是上次打开页面时写的，编号不是这次的。
   */
  _pending() {
    if (this.target.readonly) return []; // 不由这条连接发：说了的话，别的页面反而发不成
    this._forgetSaved();
    return [...this._recent.map(({ item }) => item), ...this.outbox].flatMap((item) => [item.cid, ...(item.covers || [])]);
  }

  /** 收下了的一项：先留着，等服务端存了盘。 */
  _keepRecent(item) {
    if (item.transient || !INK_OPS.has(item.op.op)) return;
    this._recent.push({ item, at: Date.now() });
    this._forgetSaved();
  }

  /** 收下很久的不用再留。按那个服务端最后一次有消息的时刻算：断开以后它可能已经不在了，等多久都不算存过。 */
  _forgetSaved() {
    if (!this._unsaved && !this._restarted) this._recent = this._recent.filter(({ at }) => this._heardAt - at < UNSAVED_FOR);
    if (this._recent.length > RECENT_LIMIT) this._recent = this._recent.slice(-RECENT_LIMIT);
  }

  /**
   * 服务端重启过：它收下了、没来得及存盘就没了的几项，放回待发队列。存过的在 ``applied`` 里，不再发；
   * 写在别的白板上的它现在说不清，照样发，它按编号认得出收过的。
   */
  _bringBack(applied) {
    if (this.target.readonly) return; // 没问过，留着，换成能写的再说
    const done = new Set(applied || []);
    const lost = this._recent.map(({ item }) => item).filter((item) => !done.has(item.cid));
    this._recent = [];
    this._restarted = false;
    if (!lost.length) return;
    console.warn(`net._bringBack 服务端重启过，${lost.length} 步收下了没存盘，再发一次`);
    this.outbox = [...lost.map((item) => ({ ...item, link: 0, resent: true })), ...this.outbox].sort((a, b) => (a.n || 0) - (b.n || 0));
    this.onOutboxChange();
  }

  /** 写在另一块白板上的：那块已经删掉，同一个 id 又新建了一块。不写进新的这块，留着。 */
  _keepFromNamesake() {
    const strays = this.outbox.filter((item) => (
      item.held !== "deleted" && !item.transient && item.board === this.boardId && !sameBoard(item.epoch, this.epoch)
    ));
    if (!strays.length) return;
    const kept = strays.filter((item) => CONTENT_OPS.has(item.op.op) && !item.resent);
    this.outbox = this.outbox.filter((item) => !strays.includes(item) || kept.includes(item));
    for (const item of kept) {
      const again = !!item.held;
      item.held = "deleted";
      item.since = Date.now();
      this._deliver({ t: "rejected", board: item.board, op: item.op, reason: "deleted", held: true, again });
    }
  }

  /**
   * 快照到了，重发之前先理一遍。``applied``：服务端答复我们问的那些里，哪些已经收过、只是回执没到，不再发。
   * 剩下的确实没收过，对同一个文字框连着改的几步并成一步，这样和别人的改动只合一次。发给上一次运行的
   * 服务端、它重启后说不清收没收过的不并，照原样一步步重发；已经从这条连接上发出去的也不并。写在别的白板上的
   * 同样说不清：服务端重启后，那块还没读进来，它不知道上面收过什么；收过的第一步并进去，字就写了两遍。
   */
  _settlePending(msg) {
    const { applied } = msg;
    if (this._restarted) this._bringBack(applied);
    this._carryPending(msg);
    if (this.target.readonly) return;
    this._keepFromNamesake();
    // 白板删除时没收下的：同一块白板又打开了，再试一次
    for (const item of this.outbox) {
      if (item.held === "deleted" && item.board === this.boardId && sameBoard(item.epoch, this.epoch)) item.held = "again";
    }
    if (!Array.isArray(applied) || !this.outbox.length) return;
    const done = new Set(applied);
    const left = this.outbox.filter((item) => !done.has(item.cid));
    const ready = ({ board, held, run, link }) => (
      board === this.boardId && held !== "deleted" && link !== this._link && (!run || run === this.run)
    );
    this.outbox = mergeOutbox(left, ready);
    this.onOutboxChange();
  }

  /**
   * 写的时候之后，这块白板的内容整块挪过（文档板插入、删除了一页）：没回执的几步换到现在的版面上，马上显示在对的页。
   * 已经在路上的那几条服务端照它们带着的 epoch 一样地挪。
   */
  _carryPending({ board, strokes }) {
    if (!board || !board.moves) return;
    let shown = null; // 编号 → 现在的样子，算上前面几步；只有遮罩要看
    const strokeOf = (id) => {
      if (!shown) shown = new Map((strokes || []).map((stroke) => [stroke.id, stroke]));
      return shown.get(id);
    };
    let carried = false;
    this.outbox = this.outbox.map((item) => {
      if (item.board !== this.boardId || !sameBoard(item.epoch, this.epoch) || !item.epoch) return item;
      const moves = movesSince(board, layoutIn(item.epoch));
      if (!moves.length) return item;
      carried = true;
      const { op, base } = carry(item.op, item.base, moves, strokeOf);
      for (const stroke of op.strokes || []) {
        strokeOf(stroke.id);
        shown.set(stroke.id, stroke);
      }
      const out = { ...item, op, epoch: this.epoch };
      if (base) out.base = base;
      return out;
    });
    if (carried) this.onOutboxChange();
  }

  /** 发一项，带上写它的时候收到的 epoch：证明这台设备打开过那块白板，也说明是哪一块（删掉重建的不是同一块）。 */
  _sendItem(item) {
    const board = item.board || this.boardId;
    const msg = { t: "op", cid: item.cid, board, op: fitted(item.op) };
    if (item.epoch) msg.epoch = item.epoch;
    if (item.base) msg.base = item.base;
    if (item.covers) msg.covers = item.covers;
    if (this.send(msg)) Object.assign(item, { run: this.run || "?", link: this._link });
  }

  restoreOutbox(items) {
    if (!Array.isArray(items) || !items.length) return;
    const known = new Set(this.outbox.map((item) => item.cid));
    for (const item of items) {
      if (item && item.cid && item.op && !known.has(item.cid)) this.outbox.push({ ...item, link: 0 });
      this._order = Math.max(this._order, (item && item.n) || 0);
    }
    this.outbox.sort((a, b) => (a.n || 0) - (b.n || 0)); // 读出来之前可能已经写了几笔，那几笔排在后面
    if (this.epoch) this._keepFromNamesake();
    // 白板的内容先到了、这几项才读出来
    if (this._given && this._given.board === this.boardId && this.epoch) {
      this._carryPending({ board: this._given.meta, strokes: this._given.strokes });
    }
    this._flush();
  }

  _ack(msg) {
    const item = this.outbox.find((one) => one.cid === msg.cid) || null;
    if (item && msg.rejected === "stale") {
      // 服务端以为它归别的连接发（同一个浏览器的另一个标签页也存着这一项）。重连一次，说好由这里发
      console.warn(`net._ack 操作 ${item.cid} 归了别的连接，重连后再发`);
      this._lost();
      return;
    }
    if (item && item.resent && msg.rejected === "deleted") {
      // 补发的早就收到过回执，多半也存过；白板是后来有人删掉的，不是没送到，不用告诉用户
      console.warn(`net._ack 补发的 ${item.cid} 所在的白板已经删掉，不再发`);
      this.outbox.splice(this.outbox.indexOf(item), 1);
      this.onOutboxChange();
      this._settle();
      return;
    }
    if (item && !msg.rejected) this._forgetHeld(item);
    if (item && msg.rejected === "invalid" && this._sendApart(item)) return;
    const again = !!(item && item.held);
    const held = !!item && !!msg.rejected && this._hold(item, msg.rejected);
    if (item) {
      if (!held) this.outbox.splice(this.outbox.indexOf(item), 1);
      if (!msg.rejected) this._keepRecent(item);
      this.onOutboxChange();
    }
    const board = msg.board || (item && item.board) || this.boardId;
    if (typeof msg.seq === "number" && board === this.boardId) this.lastSeq = Math.max(this.lastSeq, msg.seq);
    if (msg.rejected && item) {
      this._deliver({ t: "rejected", board, op: item.op, reason: msg.rejected, held, again });
    } else if (msg.op || msg.boxes) {
      this._deliver({ t: "op", op: msg.op || null, src: this.clientId, mine: true, board, boxes: msg.boxes || null });
    }
    this._settle();
  }

  /**
   * 服务端整条不收，因为其中有几笔不合法：拆成一笔一条再发，好的那些不跟着丢；不好的那一笔单独被拒，
   * 从这台上去掉。只有一笔时返回 false。
   */
  _sendApart(item) {
    const ops = eachStroke(item.op);
    if (ops.length < 2) return false;
    console.warn(`net._sendApart 操作 ${item.cid}（${item.op.op} ${ops.length} 笔）有不合法的，拆开再发`);
    const { covers, base, ...rest } = item;
    const parts = ops.map((op, i) => {
      const id = (op.strokes || op.masks || op.tags)[0].id;
      const part = { ...rest, cid: `${item.cid}.${i}`, n: item.n + i / ops.length, op };
      if (base && base[id]) part.base = { [id]: base[id] };
      return part;
    });
    this.outbox.splice(this.outbox.indexOf(item), 1, ...parts);
    this.onOutboxChange();
    if (this._ready()) for (const part of parts) this._sendItem(part);
    return true;
  }

  /**
   * 删除、清空收下了：之前改过这些笔画、服务端没收、还留着的那几步不用再发，不然删掉的又会回来。
   */
  _forgetHeld(done) {
    const { op } = done;
    if (op.op !== "remove" && op.op !== "clear") return;
    // 清空不补发，它之前写的也就不能补
    if (op.op === "clear") this._recent = this._recent.filter(({ item }) => item.n > done.n || !sameItemBoard(item, done));
    const gone = op.op === "clear" ? null : new Set(op.ids);
    const at = this.outbox.indexOf(done);
    this.outbox = this.outbox.filter((item, i) => {
      if (i >= at || !item.held || !sameItemBoard(item, done)) return true;
      const left = withoutStrokes(item.op, gone);
      if (left) item.op = left;
      return !!left;
    });
  }

  /**
   * 服务端不收这一项：要不要留在队列里。留下的（``held`` 记着原因）下次收到快照时再发一次：
   * 回到那块白板、解除只读、Mac 换了新版本之后就收了。白板已经删除的，等这块白板又打得开时再发。
   *
   * 不留的照旧丢掉：清空、改元数据；临时白板的；正显示着的白板不让写（宿主的规则，接口文档写明重新载入）；
   * 内容不合法的（再发也一样）。
   */
  _hold(item, reason) {
    if (item.op.op === "clear") {
      // 清空不留（隔了很久再清，会清掉别人后来写的），它之前写的、留着没送到的也不用送了
      const at = this.outbox.indexOf(item);
      this.outbox = this.outbox.filter((one, i) => i >= at || !one.held || !sameItemBoard(one, item));
    }
    const holdable = HOLD_REASONS.has(reason) || (reason === "invalid" && this.keepInvalid);
    if (!INK_OPS.has(item.op.op) || !holdable || item.transient) return false;
    if (reason === "denied" && item.board === this.boardId) return false;
    if (reason === "deleted" && !CONTENT_OPS.has(item.op.op)) return false;
    if (item.held !== reason) item.since = Date.now();
    item.held = reason;
    return true;
  }

  /** 白板解除了只读：留着的再发一次。 */
  retryHeld() {
    if (!this._ready()) return; // 内容到了会一起发
    for (const item of this.outbox) if (item.held && item.held !== "deleted") this._sendItem(item);
  }

  /** 把没发的都发出去。已经从这条连接上发过的不用再发：连接没断就一定按顺序送到。 */
  _flush() {
    if (!this._ready()) return;
    for (const item of this.outbox) {
      if (item.held ? item.held !== "deleted" : item.link !== this._link) this._sendItem(item);
    }
    this._settle();
  }

  /** 还有没收到回执的就是同步中；服务端不收、留着的不算。 */
  _settle() {
    this._setStatus(this.outbox.some((item) => !item.held) ? "syncing" : "online");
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
