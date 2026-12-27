// 手写板的核心：书写、橡皮擦、撤销、同步、离线缓存和视口，不含任何界面。
//
// 对外的接口是 inkpad.js 的 createInkPad（docs/design/inksync-interface.zh-CN.md）；
// 白板应用（app.js）直接继承这个类，在上面加白板选择界面、设置、导入导出和更新。
// 和界面有关的事情一律以事件通知出去：
//
//   status    连接状态："online" / "syncing" / "offline" / "local"
//   history   {undo, redo}：撤销、重做是否可用
//   meta      白板元数据变了（换白板、改背景、改名）
//   leave     {board}：马上要换到另一块白板，现在做的改动还算原来那块的
//   info      服务端 info 钩子提供的信息
//   caps      {write, clear, meta, unlock}：这条连接在这块白板上能做什么
//   locked    {board, locked, unlock}：白板以只读方式打开，或者解除了只读
//   strokestart / strokeend    开始、结束一笔
//   interrupted {count}        笔迹连续被系统打断
//   change    {board}：白板内容变了（本机或其他设备）
//   synced    {board}：（重新）连上之后，内容已经和服务端对齐，没发出去的也贴回来了
//   op        {board, op}：本机发出一个操作
//   rebased   {id, from, to}：这台改过、还没回执的文字框，别的设备把它从 from 改成了 to
//   merged    {ids}：这台改的文字框和别人的改动合并了，内容和这台发的不一样
//   deleted   {board}：当前白板被删除
//   rejected  {board, op, reason, held, again}：本机的操作被服务端拒绝。held：内容还留在待发队列里，
//             之后会再试；again：这一项以前已经被拒绝过
//   error     {reason, detail}：服务端拒绝了连接或切换
//   outdated  {sdk, server}：服务端已经升级，页面还是旧的
//   suspend   页面切到后台或者要关掉了：还没变成操作的（正在打的字）现在就发
//   shell     {active, version, bridge}：iPad 外壳握手完成
//   picture   {src, state: "refused", reason}：放上去的图片服务端不收，reason 能给用户看
//   message   服务端发来的扩展消息

import { BoardState } from "./boardstate.js";
import { AppSocket, Keeper, appHost } from "./app-host.js";
import { Cache, Journal, Views } from "./cache.js";
import { InputController } from "./input.js";
import { LocalTransport, Net, sameBoard } from "./net.js";
import { layoutIn } from "./moves.js";
import { patchMeta, replaySteps, splitOp } from "./ops.js";
import { PerfMonitor } from "./perf.js";
import { pictureFiles } from "./picture-files.js";
import { PictureUploads } from "./picture-upload.js";
import { isPicture, resizedPicture } from "./pictures.js";
import { connectShell, disconnectShell } from "./shell.js";
import { Renderer } from "./renderer.js";
import { Viewport } from "./viewport.js";
import { clearStrokeCache, splitLongStroke, strokeHit } from "./stroke.js";
import { isText } from "./text.js";
import { COMMON, kindOf, marksOf, sameExtras, sameMarks, setMarks } from "./kinds.js";
import { applyStep, mergeBox, sameBox } from "./textmerge.js";
import { debounce, plainStroke, uid } from "./util.js";
import { contentBounds } from "./exporter.js";
import { installEraser } from "./eraser.js";
import { reportError } from "./report.js";
import { BUILD, VERSION } from "./version.js";

const UNDO_LIMIT = 200;
// 写 IndexedDB 会卡主线程（iOS 上首次写事务尤其慢），离最后一次落笔足够远才写。
const SAVE_DEBOUNCE = 4000;
const SAVE_IDLE = 1500;
// 笔记：缩放到接近「刚好一页宽」时自动吸附到屏幕两边。
const SNAP_RATIO = 0.08;
const SNAP_MS = 180;
const REMOTE_LIVE_TTL = 5000;
const REMOTE_LIVE_QUIET = 10000; // 别的设备正在写的一笔，这么久没有动静就先收起来
// 笔还按着时别的设备换了白板：等这一笔写完再换。这么久没有新的采样就当抬笔的信号丢了，见 receive
const LIFT_LOST = 3000;

/** 对象橡皮碰没碰到。锁定的像印在页上，擦不掉。 */
const erasable = (stroke, x, y, radius) => !stroke.lock && strokeHit(stroke, x, y, radius);

/** 一笔画到板上用的一份：和待发队列、和别的消息不共用遮罩（橡皮会原地改它）。 */
function shownStroke(stroke) {
  const out = { ...stroke };
  if (kindOf(out).unknown) return out; // 它的 m 是什么意思不知道，原样留着
  if (out.m && out.m.length) out.m = out.m.map((chain) => chain.slice());
  else delete out.m;
  return out;
}

const sameList = (a, b) => a === b || (!!a && !!b && a.length === b.length && a.every((value, i) => value === b[i]));

/** 两份画出来是不是一样（不看层叠序号）。 */
function sameStroke(a, b) {
  if (["tool", "color", "w"].some((key) => a[key] !== b[key])) return false;
  return sameList(a.p, b.p) && sameExtras(a, b);
}

/** 撤销记录里的几笔（原地改）：分组和锁定照刚拿走的 ``removed``，放回来时不会带着更早的。 */
function keepMarks(strokes, removed) {
  const gone = new Map(removed.map((stroke) => [stroke.id, stroke]));
  for (const stroke of strokes || []) if (gone.has(stroke.id)) setMarks(stroke, marksOf(gone.get(stroke.id)));
}

/** 画布和各层（文档的每一页）摆得一样。 */
function sameLayout(a, b) {
  const layout = (meta) => JSON.stringify([meta && meta.canvas, meta && meta.layers]);
  return layout(a) === layout(b);
}

/** 本机的客户端 id，按存储前缀存在 localStorage 里。 */
export function deviceClientId(storage = "inksync:") {
  try {
    const key = `${storage}client`;
    // 1.0.x 存在 whiteboard.client：默认空间沿用它，服务端日志里还是同一台设备
    let id = localStorage.getItem(key) || (storage === "inksync:" ? localStorage.getItem("whiteboard.client") : null);
    if (!id) id = uid(12);
    localStorage.setItem(key, id);
    return id;
  } catch (err) {
    // 忽略：localStorage 用不了时每次打开算一台新设备，只影响服务端日志里的设备名
    return uid(12);
  }
}

const DEFAULT_CAPS = { write: true, clear: true, meta: true, unlock: false };
// 只读打开、服务端还没回答时：写了也送不出去
const READONLY_CAPS = { write: false, clear: false, meta: false, unlock: false };

/** 默认工具。白板应用用界面上选中的工具替换它。 */
export function defaultTool() {
  return { tool: "pen", color: "#1b1b1f", width: 3, eraserMode: "object" };
}

export class InkPad {
  /**
   * @param {object} options
   * @param {HTMLElement} options.stage   接收指针事件的元素，两块画布叠在它里面
   * @param {HTMLCanvasElement} options.base  已提交笔画的画布
   * @param {HTMLCanvasElement} options.live  正在书写的笔画的画布
   * @param {"mac"|"ipad"} [options.role]   决定初始视图和默认输入方式
   * @param {string} [options.clientId]     连接的客户端 id
   * @param {object} [options.target]       {space, board, create, readonly, follow}：打开哪块白板；
   *     ``follow`` 为 true 时由服务端决定（白板应用跟随当前白板）
   * @param {string} [options.storage]      本地存储前缀，默认 ``inksync:<space>``
   * @param {object} [options.tool]         初始工具
   * @param {boolean} [options.fingerDraw]  手指是否书写
   * @param {boolean} [options.shapeLines]  形状识别：一笔写完停住半秒变成规整的图形
   * @param {number} [options.undoLimit]    撤销步数
   * @param {boolean} [options.shell]       接收 iPad 外壳的 Pencil 采样（默认接收）
   * @param {boolean} [options.embedded]    嵌在别的页面里：只拦截自己区域里的触摸和捏合
   * @param {string|object|Function} [options.transport]  同步方式：
   *     省略 —— 连本页所在服务的 /ws；"local" —— 不同步；{url} —— 连指定的 WebSocket 地址；
   *     函数 —— 自定义传输，参数与 Net 的构造参数相同，返回实现同一组成员的对象
   * @param {string} [options.pictures]     图片的地址，以 / 结尾：上传到这里，也从这里取。不给就不能放图片，
   *     板上有的画成灰框。整个页面共用一个
   * @param {{meta?: object, strokes?: object[]}} [options.initial]  不同步时的初始内容
   */
  constructor(options) {
    this.role = options.role || "mac";
    this.target = { space: "", follow: false, ...(options.target || {}) };
    this.storage = options.storage || `inksync:${this.target.space || ""}`;
    this.clientId = options.clientId || deviceClientId(this.storage);
    this.undoLimit = options.undoLimit > 0 ? options.undoLimit : UNDO_LIMIT;
    this.listeners = new Map();
    this.state = new BoardState();
    this.viewport = new Viewport();
    this.renderer = new Renderer(options.base, options.live, this.state, this.viewport);
    this.cache = new Cache(this.storage);
    this.views = new Views(this.storage);
    // 服务端最近一次给的权限，能写的时候和只读的时候各记各的：断线时来回换，或者没换成，都要用回原来的
    this.granted = { writable: DEFAULT_CAPS, readonly: READONLY_CAPS };
    this.admitted = !!this.target.readonly; // 最近一次打开成功的是不是只读
    this.caps = { ...DEFAULT_CAPS };
    this.info = {};
    this.unsaved = null; // 服务端写不进磁盘的原因，见 setUnsaved
    this.shell = { active: false, version: "", bridge: 0 };
    this.version = VERSION;
    this.outdatedFor = null;
    this.opening = null;
    this.undoStack = [];
    this.redoStack = [];
    this.remoteLive = new Map();
    this.eraseBatch = [];
    // 像素橡皮擦一笔下去是「删掉原来那条、补上切剩的几段」，整个拖动过程攒在一起
    // 才是一次撤销
    this.pixelBatch = { removed: [], added: [], bites: new Map() };
    // 擦除产生的操作先攒在这里，每帧发一次，见 queueErase
    this.eraseQueue = { remove: new Map(), add: new Map(), mask: new Map() };
    this.eraseFlush = 0;
    this.viewAnim = 0;
    this.pendingRestored = false;
    this.served = new Map(); // 有没回执的改动的文字框 → {cid: 其中第一步, box: 服务端上的样子}
    this.waiting = null; // 等这一笔写完再处理的消息，见 receive
    this.boardEpoch = null; // 正显示的这块白板的 epoch（net.epoch 可能已经是下一块的）
    this.tool = options.tool || defaultTool();

    this.perf = new PerfMonitor();
    this.perf.role = this.role;

    this.initial = options.initial || null;
    this.net = createTransport(options.transport, {
      clientId: this.clientId,
      device: this.role,
      target: this.target,
      onMessage: (msg) => this.receive(msg),
      onStatus: (status) => this.onStatus(status),
    });
    // 贴到白板上的图片：pad.pictures.add(blob)
    if (options.pictures) pictureFiles.base = options.pictures;
    this.pictures = new PictureUploads({
      cache: this.cache,
      clientId: this.clientId,
      online: () => this.net.online,
      local: !!this.net.local,
      tell: (detail) => this.emit("picture", detail),
      resized: () => this.correctPictures(),
    });
    // 刚写的一项马上记下，页面接着就没了也不丢；别的（收到回执等）和白板内容一起等空闲再写
    // iPad App 自己带着页面：默认空间没送到的操作在 App 的文件里再存一份（应用的空间不走这条路）
    const keeper = appHost() && this.storage === "inksync:" && !this.target.readonly
      ? new Keeper((message) => reportError("pad App 存的没送到的操作有问题", { message }))
      : null;
    this.journal = new Journal(this.cache, () => {
      reportError("pad 没送到的操作记不进这台设备，页面关掉就没了", { board: this.state.id });
    }, keeper);
    this.net.onOutboxChange = (added) => {
      if (added && !added.transient) this.journal.add(added);
      this.saveCache();
    };
    // 攒着没发的擦除是照现在的内容擦的：换上新内容之前先进待发队列
    this.net.beforeSnapshot = (msg) => {
      if (this.eraseFlush) this.flushErase();
      // iPad App：离开的这块 Mac 不在时也要打得开，内容现在就存，不等空闲（那时已经是下一块了）。笔还没抬的
      // 先不换（receive），换的时候再存（release）
      const next = msg.board && msg.board.id;
      if (appHost() && this.uncached && next && next !== this.state.id && !this.input.busy()) this.persist();
    };

    this.input = new InputController({
      stage: options.stage,
      viewport: this.viewport,
      renderer: this.renderer,
      device: this.role,
      embedded: !!options.embedded,
      fingerDraw: !!options.fingerDraw,
      shapeLines: !!options.shapeLines,
      // 会话段必不可少：光用客户端 id + 计数器的话，重开页面后计数器从头数，
      // 新笔画的 id 会和上次的撞车，被当成重复项丢掉（表现为抬笔即消失）。
      strokePrefix: `${this.clientId}-${uid(4)}`,
      getTool: () => this.tool,
      getLimits: () => this.state.limits,
      getSheets: () => this.state.layers.filter((layer) => layer.sheet),
      getStroke: (id) => this.state.byId.get(id),
      hooks: this.inputHooks(),
    });
    this.caps = this.currentCaps();
    this.updateReadOnly();
    this.perf.setInput(this.input.stats);
    this.perf.setDraws(this.renderer.stats, this.renderer.images);
    // iPad 外壳：在外壳里时 Pencil 的采样由外壳提供，见 shell.js
    if (options.shell !== false) connectShell(this);

    this.passing = false; // 服务端给的是另一块，这里还停在原来那块上，见 staysHere
    this.uncached = false; // 内容变了、还没存进缓存
    const saveSoon = debounce(() => this.persistWhenIdle(), SAVE_DEBOUNCE);
    this.saveCache = () => {
      this.uncached = true;
      saveSoon();
    };
    this.saveView = debounce(() => this.persistView(), 400);
  }

  /** 停止工作：断开同步、停止渲染、不再接收外壳采样。先把内容写进本地缓存。 */
  destroy() {
    if (this.destroyed) return;
    this.persist();
    this.destroyed = true;
    if (this.waiting) clearInterval(this.waiting.timer);
    if (this.unbindWindow) this.unbindWindow();
    this.net.close();
    this.pictures.close();
    this.renderer.close();
    disconnectShell(this);
    this.stopViewAnimation();
    this.listeners.clear();
  }

  /** 开始工作：画出缓存、连上服务端、启动渲染循环。子类先接好事件再调用。 */
  start() {
    this.bindWindow();
    this.bootstrap();
    this.loop();
    return this;
  }

  // ------------------------------------------------------------ 事件

  on(name, listener) {
    if (!this.listeners.has(name)) this.listeners.set(name, new Set());
    this.listeners.get(name).add(listener);
    return () => this.listeners.get(name).delete(listener);
  }

  emit(name, detail) {
    const listeners = this.listeners.get(name);
    if (!listeners) return;
    for (const listener of listeners) {
      try {
        listener(detail);
      } catch (err) {
        // iPad 上看不到控制台：送进 Mac 的日志（2026-12-13 之前只打在控制台里，等于吞掉）
        console.error(`手写板事件 ${name} 的处理出错`, err);
        reportError("事件处理出错", {
          event: name,
          message: String(err && err.message ? err.message : err),
          stack: err && err.stack ? String(err.stack).slice(0, 400) : "",
        });
      }
    }
  }

  /**
   * 不同步时的初始内容：优先用宿主给的 ``initial``，其次是本机缓存，都没有就是一块空白板。
   */
  loadLocal() {
    if (this.initial) {
      this.load(this.initial);
      return;
    }
    if (this.state.meta) return; // 缓存里已经有了
    this.load({});
  }

  /** 换上一份内容（不同步时由宿主调用）：``{meta, strokes}``，撤销记录清空。 */
  load(board = {}) {
    const create = this.target.create || {};
    const meta = {
      id: this.target.board || "local",
      name: create.name || "",
      canvas: create.canvas || { mode: "infinite" },
      background: create.background || { pattern: "grid" },
      layers: create.layers || [],
      data: create.data || {},
      ...(board.meta || {}),
    };
    this.undoStack = [];
    this.redoStack = [];
    this.syncHistory();
    this.applyBoard(meta, board.strokes || [], 0);
  }

  /** 当前内容：``{meta, strokes}``，可以直接存起来，之后交给 ``load`` 或 ``initial``。 */
  snapshot() {
    return {
      meta: this.state.meta ? { ...this.state.meta } : null,
      strokes: this.state.strokes.map(plainStroke),
    };
  }

  /**
   * 发一个正式操作：先通知宿主（``op`` 事件），再交给传输。笔数很多时分成几条（见 ops.js）。
   * ``before``：换掉、删掉之前的笔画。其中的文字框跟着一起发，服务端用它合并别人的改动（textmerge.js）。
   */
  sendOp(whole, before = []) {
    const board = this.state.id;
    const texts = new Map(before.filter((stroke) => stroke && isText(stroke)).map((stroke) => [stroke.id, stroke]));
    for (const op of splitOp(whole, texts)) {
      this.emit("op", { board, op });
      const ids = !texts.size ? [] : op.ids || (op.strokes || []).map((stroke) => stroke.id);
      const base = Object.fromEntries(ids.filter((id) => texts.has(id)).map((id) => [id, plainStroke(texts.get(id))]));
      this.net.sendOp(op, {
        board, epoch: this.boardEpoch, transient: !!this.transient, base: Object.keys(base).length ? base : null,
      });
    }
  }

  /** 实时笔迹。已经被带到下一块白板了就不发：服务端会把它转给看着那一块的设备。 */
  sendLive(msg) {
    if (!this.waiting && !this.passing) this.net.sendLive(msg);
  }

  /** 内容变了：写、擦、撤销、清空之后调用。 */
  pushThumb() {
    this.emit("change", { board: this.state.id });
  }

  // ------------------------------------------------------------ 启动

  async bootstrap() {
    // 先用本地缓存把上次的内容画出来，网络就绪后再对齐服务端。
    const lastId = this.target.follow ? await this.cache.getLast() : this.target.board;
    if (lastId) {
      let cached = await this.cache.loadBoard(lastId);
      // 刚换到一块、内容还没存下 App 就没了，Mac 又不在：打开再前面看过的，不留一片空白、什么都写不了
      if (!(cached && cached.meta) && appHost() && this.target.follow) cached = await this.cache.loadRecent();
      if (cached && cached.meta) {
        this.applyBoard(cached.meta, cached.strokes || [], 0, { fromCache: true });
        this.net.boardId = cached.meta.id;
        this.resumeFrom(cached);
      }
    }
    const pending = this.target.readonly ? [] : await this.restoreUnsent();
    this.pictures.restore().catch((err) => reportError("pad 没传完的图片接不上", { message: String(err) }));
    if (pending.length) {
      if (pending.some((item) => item.board === this.net.boardId)) {
        // 贴上来的可能其实送到过、后来又被别的设备删了：取整块对齐，不按序号补
        this.net.epoch = null;
        this.net.lastSeq = 0;
      }
      this.applyPending("raw");
    }
    this.pendingRestored = true;
    if (this.net.local) this.loadLocal();
    // 预热：IndexedDB 的第一次写事务最慢，趁还没开始书写先把它跑掉。
    this.cache.set("warmup", Date.now());
    this.net.connect();
  }

  /**
   * 从缓存接着：epoch 对得上才能按序号续传；服务端重启过就会对不上，届时补整块白板。别的版本的页面存的也取
   * 整块：它不认识的字段没有存下来，照着补差量就一直少着。
   */
  resumeFrom(cached) {
    const epoch = (cached.build === BUILD && cached.epoch) || null;
    this.net.epoch = epoch;
    this.net.lastSeq = epoch ? cached.seq || 0 : 0;
    this.boardEpoch = cached.opened || cached.epoch || null;
  }

  /**
   * 把上次没送到的放回待发队列，只做一次，返回那几项。只读打开时不做：那条连接上服务端一律不收，记着的要留给
   * 能写的页面去送；之后换成能写的（open）再做。
   */
  restoreUnsent() {
    if (!this.unsent) {
      this.unsent = this.journal.load().then((pending) => {
        this.net.restoreOutbox(pending);
        if (pending.length) this.journal.sync(this.net.outbox);
        return pending;
      });
    }
    return this.unsent;
  }

  bindWindow() {
    const onResize = () => {
      if (this.destroyed) return;
      this.renderer.resize();
      this.clampView();
      this.renderer.requestFull();
    };
    // 窗口的 resize 不一定靠得住：iPad 上的 Safari 在台前调度、分屏里拖窗口时，它可能不发，
    // 也可能在排版定下来之前就发了，画布的像素大小停在旧窗口上，整幅画被拉伸，笔迹落不到笔尖
    // 底下（用户 2026-12-09 反馈）。ResizeObserver 在排版之后才报，书写区域真变了就一定知道。
    // 窗口事件已经处理过的话两边大小一致，什么也不做；对不上说明窗口事件漏了，记一行。
    const observer = typeof ResizeObserver === "function"
      ? new ResizeObserver(() => {
        if (this.destroyed) return;
        const stale = this.renderer.sizeMismatch();
        this.input.invalidateRect();
        if (!stale) return;
        reportError("pad 窗口变了大小却没收到 resize", stale);
        onResize();
      })
      : null;
    if (observer) observer.observe(this.renderer.base);
    const onHidden = () => {
      if (!document.hidden || this.destroyed) return;
      this.emit("suspend");
      this.persist();
      this.journal.part(this.lasting());
    };
    const onPageHide = () => {
      if (this.destroyed) return;
      this.input.settle(); // 页面要没了，写到哪算到哪
      this.flushErase();
      this.emit("suspend");
      this.persist();
      this.journal.part(this.lasting());
    };
    addEventListener("resize", onResize);
    addEventListener("orientationchange", onResize);
    if (window.visualViewport) visualViewport.addEventListener("resize", onResize);
    document.addEventListener("visibilitychange", onHidden);
    addEventListener("pagehide", onPageHide);
    this.unbindWindow = () => {
      removeEventListener("resize", onResize);
      removeEventListener("orientationchange", onResize);
      if (window.visualViewport) visualViewport.removeEventListener("resize", onResize);
      if (observer) observer.disconnect();
      document.removeEventListener("visibilitychange", onHidden);
      removeEventListener("pagehide", onPageHide);
    };
  }

  /**
   * 视野（平移、缩放）这一帧变了就发 ``view``：手势、惯性、动画、外部直接改 viewport 都算，
   * 所以放在每帧的末尾比，而不是挂在某一种改法上。只比三个数，不变的时候什么都不做。
   */
  noticeView() {
    const { x, y, scale } = this.viewport;
    const last = this.lastView;
    if (last && last.x === x && last.y === y && last.scale === scale) return;
    this.lastView = { x, y, scale };
    if (last) this.emit("view", { x, y, scale });
  }

  loop() {
    let previous = performance.now();
    const frame = () => {
      const started = performance.now();
      // 这一帧里出什么岔子都不能让渲染循环停下来，所以下一帧放在 finally 里排。
      try {
        this.input.flushLive();
        this.renderer.tick();
        this.noticeView();
        if (this.waiting) this.release();
        if (this.perf.enabled) {
          this.perf.countSamples(this.input.takeSampleCount());
          this.perf.frame(started, started - previous, performance.now() - started);
        }
      } catch (err) {
        this.frameErrors = (this.frameErrors || 0) + 1;
        if (this.frameErrors <= 3) {
          console.error("渲染帧出错", err);
          reportError("渲染帧出错", {
            message: String(err && err.message ? err.message : err),
            stack: err && err.stack ? String(err.stack).slice(0, 400) : "",
          });
        }
      } finally {
        previous = started;
        if (!this.destroyed) requestAnimationFrame(frame);
      }
    };
    requestAnimationFrame(frame);
  }

  // ------------------------------------------------------- 输入回调

  inputHooks() {
    return {
      // 落笔时发现画布的像素大小没跟上书写区域（见 bindWindow 的说明）：先改好再画这一笔
      onStaleCanvas: (stale) => {
        reportError("pad 落笔时画布大小不对", stale);
        this.renderer.resize();
        this.clampView();
        this.renderer.requestFull();
      },
      onStrokeStart: (stroke) => {
        this.emit("strokestart", stroke);
        this.sendLive({
          t: "live",
          id: stroke.id,
          phase: "b",
          tool: stroke.tool,
          color: stroke.color,
          w: stroke.w,
        });
      },
      onLivePoints: (stroke, points) => {
        this.sendLive({ t: "live", id: stroke.id, phase: "m", p: points });
      },
      // 书写途中整条换掉（形状识别把这一笔变规整了）：同一个 id 再发一次 b，带上全部的点。
      // 收到的一方（包括旧版本的页面）在 b 上总是新建这一笔，原来那条就被替换掉了。
      onLiveRestart: (stroke) => {
        this.sendLive({
          t: "live",
          id: stroke.id,
          phase: "b",
          tool: stroke.tool,
          color: stroke.color,
          w: stroke.w,
          p: stroke.p,
        });
      },
      onStrokeEnd: (stroke, hand, eaten) => {
        this.emit("strokeend", stroke); // 应用可以在这里给它分组
        if (hand) setMarks(hand, marksOf(stroke));
        this.sendLive({ t: "live", id: stroke.id, phase: "e" });
        this.commitStroke(stroke, hand, eaten);
      },
      onStrokeCancel: (stroke) => {
        this.emit("strokeend", stroke);
        this.sendLive({ t: "live", id: stroke.id, phase: "x" });
      },
      onErase: (x, y, radius, from) => {
        if (this.tool.eraserMode === "pixel") return this.erasePixels(x, y, radius, from);
        let ids = this.state.hitTest(x, y, radius, erasable);
        if (!ids.length) return [];
        // 碰到被像素橡皮啃断过的笔画，先按缺口切成独立的几条，再只删碰到的那一条
        if (this.splitBitten(ids)) {
          ids = this.state.hitTest(x, y, radius, erasable);
          if (!ids.length) return [];
        }
        const removed = this.state.remove(ids);
        this.noteObjectErase(removed);
        // 只重画被删掉的那几笔占的地方，整屏重绘在笔多的板上每帧要十几毫秒
        this.dirtyFor(removed);
        this.queueErase(removed, []);
        return ids;
      },
      onEraseEnd: () => {
        this.flushErase();
        const cut = this.pixelBatch;
        // 对象橡皮碰到啃过的笔画时也会走切分，所以这一批可能两种都有，得并成一条
        const plain = this.eraseBatch.map(plainStroke);
        if (cut.removed.length || cut.added.length || cut.bites.size) {
          const bites = [...cut.bites.entries()].map(([id, before]) => ({
            id,
            before,
            after: (this.state.byId.get(id) || {}).m || null,
          }));
          this.pushUndo({
            type: "split",
            removed: [...cut.removed, ...plain],
            added: cut.added,
            bites: bites.filter((b) => b.after || b.before),
          });
          this.pixelBatch = { removed: [], added: [], bites: new Map() };
        } else if (plain.length) {
          this.pushUndo({ type: "removed", strokes: plain });
        } else {
          return;
        }
        this.eraseBatch = [];
        this.viewAnim = 0;
        this.saveCache();
        this.pushThumb();
      },
      onInteractionStart: () => this.stopViewAnimation(),
      onGestureEnd: () => this.snapToPageWidth(),
      onPenInterrupted: (count) => {
        // 页面这侧已经把能拦的都拦了，连续被打断只可能是系统级的随手写。
        if (count !== 3) return;
        this.emit("interrupted", { count });
        reportError("笔迹被系统打断", { count });
      },
      onViewChange: () => {
        this.clampView();
        this.renderer.requestView();
        this.saveView();
      },
    };
  }

  /**
   * 提交一笔。``hand`` 是形状识别变规整之前手写的那一笔（没变时为 null）：板上和
   * 对端只有图形，手写的那一笔只进撤销历史——撤销一次换回手写的，再撤销一次才没了。
   * ``eaten``：合成箭头用掉的那几笔的 id，换成这一笔；已经不在板上的（别的设备刚擦掉）不管。
   */
  commitStroke(stroke, hand = null, eaten = []) {
    // 兜底：id 撞上已有笔画就换一个，绝不允许一笔画完之后凭空消失。
    for (let guard = 0; this.state.byId.has(stroke.id) && guard < 50; guard += 1) {
      stroke.id = this.input.newStrokeId();
    }
    // 画得特别久的一笔在这里切成几段：服务端对超长点列是整条丢掉，不切的话
    // 这一笔本机看得见，对端和存档里没有。接缝共用一个点，看不出来。
    const pieces = splitLongStroke(stroke, () => this.input.newStrokeId());
    const { added } = this.state.add(pieces);
    if (added.length === pieces.length) {
      for (const piece of pieces) this.renderer.drawCommitted(piece);
    } else {
      reportError("笔画提交失败", { id: stroke.id, points: stroke.p.length / 3 });
      this.renderer.requestFull();
    }
    const plain = pieces.map(plainStroke);
    let replaced = [];
    // 重做要把这一笔原样放回去，所以连内容一起记下来。切开的几段算一步撤销：
    // 用户画的是一笔，撤销就该一次全没。
    if (hand) {
      // 历史里记成「先画了手写的那一笔，再把它换成图形」两步，撤销、重做都走现成的
      // 路子（remove / restore），对端和旧版本的页面不需要认识新的操作。手写的那一笔
      // 沿用图形的层叠序号，换回来时还在原来那一层。
      for (let guard = 0; (this.state.byId.has(hand.id) || hand.id === stroke.id) && guard < 50; guard += 1) {
        hand.id = this.input.newStrokeId();
      }
      hand.n = pieces[0].n;
      const handPlain = splitLongStroke(hand, () => this.input.newStrokeId()).map(plainStroke);
      this.pushUndo({ type: "added", ids: handPlain.map((s) => s.id), strokes: handPlain });
      replaced = this.state.remove(eaten).map(plainStroke);
      this.pushUndo({ type: "split", removed: [...replaced, ...handPlain], added: plain, bites: [] });
    } else {
      this.pushUndo({ type: "added", ids: plain.map((s) => s.id), strokes: plain });
    }
    // 先加后删：中间断了线，对端多一条线，不会少一笔
    this.sendOp({ op: "add", strokes: plain });
    if (replaced.length) {
      this.sendOp({ op: "remove", ids: replaced.map((s) => s.id) });
      this.renderer.requestFull();
    }
    this.saveCache();
    this.pushThumb();
  }

  // ------------------------------------------------------- 撤销与重做

  /**
   * 一条历史记录长这样：``{type, ids, strokes}``。
   *
   * type 记的是「当初干了什么」：added 是画上去，removed 是擦掉 / 清屏。
   * 撤销就是反着来，重做就是再来一遍，所以两边都要有完整的笔画内容——
   * 只记 id 的话，撤销掉一笔之后就没东西可以放回去了。
   */
  pushUndo(action) {
    this.undoStack.push(action);
    if (this.undoStack.length > this.undoLimit) this.undoStack.shift();
    // 新动作一出现，原来那条重做的分支就作废了
    this.redoStack.length = 0;
    this.syncHistory();
  }

  syncHistory() {
    this.emit("history", { undo: this.undoStack.length > 0, redo: this.redoStack.length > 0 });
  }

  /**
   * 换掉已有的笔画（套索移动、缩放）：本地先生效，再发 update；记一步撤销。
   * ``strokes`` 是换上去的完整笔画（id 不变）。
   */
  updateStrokes(strokes) {
    if (this.locked || !this.caps.write) return;
    const before = [];
    const after = [];
    for (const stroke of strokes) {
      const old = this.state.byId.get(stroke.id);
      if (!old) continue;
      before.push(plainStroke(old));
      after.push(setMarks(plainStroke({ ...stroke, n: old.n }), marksOf(old)));
    }
    if (!after.length) return;
    this.state.update(after.map((s) => ({ ...s })));
    this.pushUndo({ type: "updated", before, after });
    this.sendOp({ op: "update", strokes: after }, before);
    this.afterLocalChange();
  }

  /**
   * 边改边同步、不记撤销：文字框编辑中每次改字都走这里（没有的加上、有的换掉），
   * 编辑结束时调用方用 pushHistory 记一整步。
   */
  previewStrokes(strokes) {
    if (this.locked || !this.caps.write || !strokes.length) return;
    const added = [];
    const changed = [];
    const before = [];
    for (const stroke of strokes) {
      const old = this.state.byId.get(stroke.id);
      if (old) before.push(old);
      if (old) changed.push(setMarks(plainStroke({ ...stroke, n: old.n }), marksOf(old)));
      else added.push(plainStroke({ ...stroke, n: undefined }));
    }
    if (added.length) {
      this.state.add(added.map((s) => ({ ...s })));
      this.sendOp({ op: "add", strokes: added });
    }
    if (changed.length) {
      this.state.update(changed.map((s) => ({ ...s })));
      this.sendOp({ op: "update", strokes: changed }, before);
    }
    this.afterLocalChange();
  }

  /** 删掉笔画、不记撤销（编辑结束时清掉空的文字框）。 */
  dropStrokes(ids) {
    if (this.locked || !this.caps.write) return;
    const removed = this.state.remove(ids);
    if (!removed.length) return;
    this.sendOp({ op: "remove", ids: removed.map((s) => s.id) }, removed);
    this.afterLocalChange();
  }

  /** 记一步撤销（动作的格式同 applyHistory：added、removed、updated）。 */
  pushHistory(action) {
    this.pushUndo(action);
  }

  /** 加入新笔画（套索的复制、粘贴）：新 id 由调用方给；记一步撤销。 */
  insertStrokes(strokes) {
    if (this.locked || !this.caps.write || !strokes.length) return;
    const plain = strokes.map((s) => plainStroke({ ...s, n: undefined }));
    this.state.add(plain.map((s) => ({ ...s })));
    this.pushUndo({ type: "added", ids: plain.map((s) => s.id), strokes: plain });
    this.sendOp({ op: "add", strokes: plain });
    this.afterLocalChange();
  }

  /** 删掉这些笔画（套索的删除）；记一步撤销。 */
  deleteStrokes(ids) {
    if (this.locked || !this.caps.write) return;
    const removed = this.state.remove(ids).map(plainStroke);
    if (!removed.length) return;
    this.pushUndo({ type: "removed", strokes: removed });
    this.sendOp({ op: "remove", ids: removed.map((s) => s.id) }, removed);
    this.afterLocalChange();
  }

  /**
   * 改分组和锁定：``tags`` 是 ``[{id, grp?, lock?}]``，没给的不动，null 是去掉。只发改了的那几项，和别的设备同时挪它
   * 不冲突。``quiet``：不记撤销（写完一笔自动进组，撤销的是那一笔）。
   */
  tagStrokes(tags, { quiet = false } = {}) {
    if (this.locked || !this.caps.write) return;
    const before = [];
    const after = [];
    for (const tag of tags) {
      const stroke = this.state.byId.get(tag.id);
      if (!stroke) continue;
      const changed = COMMON.filter((key) => key in tag && (stroke[key] || null) !== (tag[key] || null));
      if (!changed.length) continue;
      const pick = (from) => Object.fromEntries([["id", tag.id], ...changed.map((key) => [key, from[key] || null])]);
      before.push(pick(stroke));
      after.push(pick(tag));
    }
    if (!after.length) return;
    this.state.mark(after);
    if (!quiet) this.pushUndo({ type: "tagged", before, after });
    this.sendOp({ op: "tag", tags: after });
    this.saveCache();
    this.pushThumb(); // 画出来的没变，不用重画
  }

  /** 放上去时量错了大小的图片（picture-upload.js 的 sizes）改过来，不记撤销。 */
  correctPictures() {
    const { sizes } = this.pictures;
    if (!sizes.size) return;
    const wrong = this.state.strokes.filter((s) => isPicture(s) && sizes.has(s.src) && String(s.size) !== String(sizes.get(s.src)));
    if (wrong.length) this.previewStrokes(wrong.map((s) => resizedPicture(s, sizes.get(s.src))));
  }

  afterLocalChange() {
    this.correctPictures();
    this.renderer.requestFull();
    this.saveCache();
    this.pushThumb();
    this.emit("change", { board: this.state.id });
  }

  applyHistory(action, undoing) {
    if (action.type === "tagged") {
      const tags = (undoing ? action.before : action.after).filter(({ id }) => this.state.byId.has(id));
      if (!tags.length) return;
      this.state.mark(tags);
      this.sendOp({ op: "tag", tags });
      this.saveCache();
      this.pushThumb();
      return;
    }
    if (action.type === "updated") {
      const from = undoing ? action.after : action.before;
      const before = from.map((s) => this.state.byId.get(s.id));
      // 文字框：只退回这一步改的，别人后来在里面写的留着
      const strokes = (undoing ? action.before : action.after).map((s, i) => (
        isText(s) && before[i] && !sameBox(before[i], from[i]) ? plainStroke(mergeBox(from[i], before[i], s)) : s
      ));
      this.state.update(strokes.map((s) => ({ ...s })));
      this.sendOp({ op: "update", strokes }, before);
      this.renderer.requestFull();
      this.saveCache();
      this.pushThumb();
      return;
    }
    if (action.type === "split") {
      // 撤销就是把切出来的段换回原来那几条，重做反过来
      const gone = undoing ? action.added : action.removed;
      const back = undoing ? action.removed : action.added;

      const ids = gone.map((s) => s.id);
      if (ids.length) {
        keepMarks(gone, this.state.remove(ids));
        this.sendOp({ op: "remove", ids });
      }
      if (back.length) {
        this.state.add(back.map((s) => ({ ...s })));
        this.sendOp({ op: "restore", strokes: back });
      }
      // 遮罩要在笔画换回来之后再设，不然会落到已经被删掉的 id 上
      const masks = [];
      for (const bite of action.bites || []) {
        const stroke = this.state.byId.get(bite.id);
        if (!stroke) continue;
        const m = undoing ? bite.before : bite.after;
        if (m && m.length) stroke.m = m.map((c) => c.slice());
        else delete stroke.m;
        masks.push({ id: bite.id, m: stroke.m || [] });
      }
      if (masks.length) this.sendOp({ op: "mask", masks });
      this.renderer.requestFull();
      this.saveCache();
      this.pushThumb();
      return;
    }
    const removing = undoing ? action.type === "added" : action.type === "removed";
    const ids = action.ids || action.strokes.map((s) => s.id);
    if (removing) {
      const removed = this.state.remove(ids);
      keepMarks(action.strokes, removed);
      this.sendOp({ op: "remove", ids }, removed);
    } else {
      this.state.add(action.strokes.map((s) => ({ ...s })));
      this.sendOp({ op: "restore", strokes: action.strokes });
    }
    this.renderer.requestFull();
    this.saveCache();
    this.pushThumb();
  }

  undo() {
    const action = this.undoStack.pop();
    if (!action) {
      this.syncHistory();
      return;
    }
    this.applyHistory(action, true);
    this.correctPictures(); // 记下这一步的时候大小可能还没改正，别把错的带回来
    this.input.afterHistory();
    this.redoStack.push(action);
    this.syncHistory();
  }

  redo() {
    const action = this.redoStack.pop();
    if (!action) {
      this.syncHistory();
      return;
    }
    this.applyHistory(action, false);
    this.correctPictures();
    this.input.afterHistory();
    this.undoStack.push(action);
    this.syncHistory();
  }

  clearBoard() {
    if (this.locked || !this.caps.clear) return;
    const all = this.state.clear();
    if (!all.length) return;
    this.pushUndo({ type: "removed", strokes: all.map(plainStroke) });
    this.sendOp({ op: "clear" });
    this.renderer.requestFull();
    this.saveCache();
    this.pushThumb();
  }

  /**
   * 改元数据：``name``、``background``、``layers``、``data``（``data`` 按键合并，值为 null
   * 的键删除）。本地先生效，再发给服务端。
   */
  setMeta(patch) {
    if (this.locked || !this.caps.meta || !patch) return;
    this.showMeta(patchMeta(this.state.meta, patch));
    this.sendOp({ op: "meta", meta: patch });
  }

  showMeta(meta) {
    this.state.meta = meta;
    this.emit("meta", meta);
    this.renderer.requestFull();
  }

  setTool(tool) {
    this.tool = tool;
  }

  // ------------------------------------------------------------ 网络

  onStatus(status) {
    if (status === "offline") {
      this.wasOffline = true;
    } else if (status === "online" && this.wasOffline) {
      // 断线时翻到的页没有图，连上之后补取
      this.wasOffline = false;
      this.renderer.images.retry();
      pictureFiles.retry();
    }
    this.pictures.link(status !== "offline" && this.net.online);
    this.emit("status", status);
  }

  /**
   * 传输收到的每条消息。别的设备换了白板，而这台的笔还按着（写、擦、拖选区）：先记下，这一笔写完
   * 再按顺序处理，不然半笔会带到新白板上。
   */
  receive(msg) {
    const snapshot = msg.t === "switch" || msg.t === "init" || msg.t === "sync";
    const next = snapshot && msg.board ? msg.board.id : null;
    const other = !this.waiting && next && this.state.id && next !== this.state.id;
    if (other && this.staysHere(msg)) {
      this.passing = msg.passed = true;
    } else if (other && this.input.busy()) {
      this.waiting = { queue: [], timer: setInterval(() => this.release(), 500) };
    }
    if (this.waiting) this.waiting.queue.push(msg);
    else this.onMessage(msg);
  }

  /**
   * 服务端给了另一块白板（``msg``），这里要不要还停在正显示的这块上。宿主覆盖它：离线时换过白板的，先请服务端
   * 也换过来（whiteboard 的 away.js）。返回 true 时那一块不画、不存，写的照样送到正显示的这块；宿主要保证
   * 之后有结果：要么这块的内容来了，要么 ``resync``。
   */
  staysHere() {
    return false;
  }

  /** 停在原来那块上：那条消息里只取和白板无关的。下次握手照正显示的这块问，取整块。 */
  passOver(msg) {
    this.takeServer(msg);
    this.net.boardId = this.state.id;
    this.net.epoch = null;
    this.net.lastSeq = 0;
  }

  /** 笔抬起来了就处理记下的消息。每帧看一次；页面不画帧时由计时器看。 */
  release() {
    const { input, waiting } = this;
    if (input.busy()) {
      if (performance.now() - input.lastInputAt < LIFT_LOST) return;
      reportError("pad.release 等不到抬笔，写到哪算到哪", { board: this.state.id });
      input.settle();
    }
    clearInterval(waiting.timer);
    if (appHost() && this.uncached) this.persist(); // 见 beforeSnapshot
    this.waiting = null;
    for (const msg of waiting.queue) {
      try {
        this.onMessage(msg);
      } catch (err) {
        reportError("pad.release 处理消息出错", { t: msg.t, message: String(err) });
        this.net.astray = true; // 序号已经过了这一条，下次连上取整块，和 net._deliver 一样
      }
    }
  }

  /** 要离开正显示的白板了：没发的擦除、没收尾的编辑（宿主听 ``leave``）先算进这一块。 */
  leaveBoard() {
    if (!this.state.id) return;
    this.input.forget();
    this.flushErase();
    this.emit("leave", { board: this.state.id });
  }

  onMessage(msg) {
    switch (msg.t) {
      case "init":
      case "switch":
      case "sync":
        if (msg.passed) this.passOver(msg);
        else {
          this.passing = false;
          if (msg.t === "sync") this.onSync(msg);
          else this.onSnapshot(msg);
        }
        this.setUnsaved(msg.unsaved);
        break;
      case "unsaved":
        this.setUnsaved(msg.reason);
        break;
      case "op":
        if (msg.board && msg.board !== this.state.id) break; // 切走之前那块白板的回执
        if (msg.mine) {
          this.onAck(msg);
          break;
        }
        this.applyOp(msg.op, { own: msg.src === this.net.clientId });
        this.emit("change", { board: this.state.id });
        break;
      case "live":
        if (!this.passing) this.onRemoteLive(msg); // 那是写在另一块上的
        break;
      case "picture":
        pictureFiles.arrived(msg.src);
        break;
      case "caps":
        this.setCaps(msg.caps);
        break;
      case "locked":
        if (msg.board !== this.state.id) break;
        this.setLocked(msg.board, msg.locked);
        if (!msg.locked && this.net.retryHeld) this.net.retryHeld(); // 只读期间没收下的再发一次
        break;
      case "deleted":
        this.emit("deleted", { board: msg.board });
        break;
      case "rejected":
        this.emit("rejected", {
          board: msg.board, op: msg.op, reason: msg.reason, held: !!msg.held, again: !!msg.again,
        });
        // 本机已经显示了这个操作，重新取一次服务端的内容，两边对齐。内容还留着的不用：它照样显示，之后再试
        if (msg.board === this.state.id && !msg.held) this.resync();
        break;
      case "error":
        this.emit("error", { reason: msg.reason, detail: msg.detail || null, board: msg.board || null });
        if (msg.superseded) break; // 前一次 open 的，后一次的回答还没到
        if (this.opening) {
          this.opening.reject(new Error(msg.reason || "error"));
          this.opening = null;
        }
        this.setReadonly(this.admitted); // 没换成，还在原来那块
        break;
      default:
        this.emit("message", msg);
        break;
    }
  }

  /** 重新取当前白板的完整内容（操作被拒之后，本地和服务端可能不一致）。 */
  resync() {
    if (this.net.local || !this.state.id) return;
    this.net.epoch = null;
    this.net.lastSeq = 0;
    if (this.target.follow) this.net.connect(true);
    else this.net.open(this.state.id, { readonly: this.target.readonly });
  }

  /**
   * 服务端给的权限。``readonly``：给的时候那条连接是不是只读的，没说就是现在要的这样。和现在要的不一样（前一次
   * open 的回答晚到）时只记下。
   */
  setCaps(caps, readonly = !!this.target.readonly) {
    const given = { ...DEFAULT_CAPS, ...(caps || {}) };
    if (readonly) this.granted.readonly = { ...READONLY_CAPS, unlock: given.unlock };
    else this.granted.writable = given;
    this.applyCaps();
  }

  /** 换成只读的或者能写的。服务端还没回答时，权限先用上一次这样打开时的。 */
  setReadonly(readonly) {
    if (!!this.target.readonly === !!readonly) return;
    this.target = { ...this.target, readonly: !!readonly };
    this.applyCaps();
  }

  currentCaps() {
    return { ...this.granted[this.target.readonly && !this.net.local ? "readonly" : "writable"] };
  }

  applyCaps() {
    this.caps = this.currentCaps();
    this.updateReadOnly();
    this.emit("caps", { ...this.caps });
  }

  /** 服务端有没有写不进磁盘的内容：原因，都存上了是 null。变了才发事件。 */
  setUnsaved(reason) {
    if ((reason || null) === this.unsaved) return;
    this.unsaved = reason || null;
    this.emit("unsaved", { reason: this.unsaved });
  }

  updateReadOnly() {
    this.input.readOnly = !!this.locked || !this.caps.write;
  }

  /** 外壳握手完成（shell.js 调用）。 */
  setShellInfo(shell) {
    this.shell = { ...shell };
    this.emit("shell", { ...this.shell });
  }

  /** 服务端的构建号和前端的不同：页面是旧的。每个构建号只报一次。 */
  checkVersion(server) {
    if (!server || !server.build || !BUILD) return;
    this.net.keepInvalid = !!appHost() && server.build !== BUILD;
    if (server.build === BUILD) return;
    if (this.outdatedFor === server.build) return;
    this.outdatedFor = server.build;
    this.emit("outdated", { sdk: BUILD, server: server.build });
  }

  takeServer(msg) {
    if (msg.info) {
      this.info = msg.info;
      this.emit("info", msg.info);
    }
    this.checkVersion(msg.server);
  }

  onSnapshot(msg) {
    const switched = this.state.id !== msg.board.id;
    if (switched) this.leaveBoard();
    this.takeServer(msg);
    if (msg.readonly !== undefined) this.admitted = !!msg.readonly;
    else this.admitted = !!this.target.readonly;
    if (msg.caps) this.setCaps(msg.caps, this.admitted);
    // 临时白板（服务端只在内存中保存）：本地也不缓存它的内容、视图和待发操作
    this.transient = msg.transient === true;
    this.setLocked(msg.board.id, msg.locked);
    // 同一块白板整块换过内容（文档板插入、删除空白页，笔迹挪了位置），或者删掉重建过：本地的撤销记录对不上了，
    // 清掉。只看 epoch 变没变不行：服务端重启、白板开了一天以上也会换，内容却没有动
    const replaced = !switched && msg.epoch !== this.boardEpoch
      && (!sameLayout(msg.board, this.state.meta) || !sameBoard(msg.epoch, this.boardEpoch)
        || layoutIn(msg.epoch) !== layoutIn(this.boardEpoch));
    this.net.boardId = msg.board.id;
    this.net.lastSeq = msg.seq || 0;
    if (msg.epoch) this.net.epoch = msg.epoch;
    this.boardEpoch = msg.epoch || null;
    this.remoteLive.clear();
    this.renderer.clearLive();
    if (switched || replaced) {
      this.undoStack = [];
      this.redoStack = [];
      this.syncHistory();
    }
    this.applyBoard(msg.board, msg.strokes || [], msg.seq || 0, { keepView: !switched });
    this.reapplyPending("merge");
    this.correctPictures();
    this.emit("synced", { board: this.state.id });
    if (this.opening && this.opening.board === msg.board.id) {
      this.opening.resolve({ ...msg.board });
      this.opening = null;
    }
  }

  onSync(msg) {
    this.takeServer(msg);
    if (msg.epoch) this.boardEpoch = msg.epoch;
    if (msg.readonly !== undefined) this.admitted = !!msg.readonly;
    else this.admitted = !!this.target.readonly;
    if (msg.caps) this.setCaps(msg.caps, this.admitted);
    if (msg.board) this.setLocked(msg.board.id, msg.locked);
    const meta = msg.board && this.withPendingMeta(msg.board);
    if (meta) this.showMeta(meta);
    for (const op of msg.ops || []) this.applyOp(op);
    // 补发的操作里是当时的白板信息，不走操作改的（在白板库里改名）只在 msg.board 里
    if (meta && (msg.ops || []).some((op) => op.op === "meta")) this.showMeta(meta);
    this.renderer.requestFull();
    // 先贴回没发出去的再通知。文字框在应用上面那些操作时已经合过了（settleBoxes）
    this.reapplyPending("skip");
    this.emit("synced", { board: this.state.id });
    if ((msg.ops || []).length) this.emit("change", { board: this.state.id });
    this.saveCache();
    if (this.opening && msg.board && this.opening.board === msg.board.id) {
      this.opening.resolve({ ...msg.board });
      this.opening = null;
    }
  }

  /**
   * 服务端说这块白板的文件没能完整读出来（损坏、个别笔画解不开，或者是更新的
   * 版本写的），以只读方式打开。停止书写，并告诉用户为什么；有管理权限的设备
   * 可以选择仍然编辑——服务端会先备份原文件。同一块白板每次打开只提示一次。
   */
  setLocked(boardId, locked) {
    this.locked = locked || null;
    this.updateReadOnly();
    if (!this.locked) {
      // 别的设备上点了「仍然编辑」，这边还开着的提示也收起来
      this.lockNotified = null;
      this.emit("locked", { board: boardId, locked: null });
      return;
    }
    if (this.lockNotified === boardId) return;
    this.lockNotified = boardId;
    this.emit("locked", { board: boardId, locked: this.locked, unlock: () => this.net.send({ t: "unlock" }) });
  }

  /** 快照会覆盖本地内容，这里把还没发出去的操作重新贴回来。 */
  reapplyPending(boxes) {
    if (this.pendingRestored) this.applyPending(boxes);
  }

  /**
   * 没收到回执的操作按顺序贴到现在的内容上。``boxes`` 说文字框怎么贴：merge，现在的内容是服务端刚给的，
   * 照服务端的算法合并；raw，是本地缓存，里面多半已经有这些改动，直接盖上；skip，已经贴过了。
   */
  applyPending(boxes) {
    if (boxes === "skip") {
      // 合过的框照现在的样子留着，先一起贴回，再放回去：单看新建它的那一步，后面删掉的又会冒出来
      const settled = [...this.pendingBoxes()].map((id) => [id, this.state.byId.get(id) || null]);
      this.applyPending("raw");
      for (const [id, box] of settled) this.putBox(id, box);
      return;
    }
    for (const item of this.pendingHere()) {
      const ids = new Set(boxes === "raw" ? [] : Object.keys(item.base || {}));
      if (boxes === "merge") {
        for (const id of ids) if (this.firstStep(id) === item) this.rebaseHistory(id, this.state.byId.get(id));
        for (const id of ids) this.putBox(id, applyStep(this.state.byId.get(id) || null, item, id, this.net.merges));
      }
      const { op } = item;
      if (!ids.size) this.applyOp(op, { local: true });
      else if (op.ids) this.applyOp({ ...op, ids: op.ids.filter((id) => !ids.has(id)) }, { local: true });
      else this.applyOp({ ...op, strokes: op.strokes.filter(({ id }) => !ids.has(id)) }, { local: true });
    }
  }

  /**
   * 服务端上文字框 id 现在是 ``box``（没有就是 null）：把这台没收到回执的几步依次算上去，换成那个样子。
   * 算法和服务端的一样，所以这几步的回执到了之后画面通常不用再变。
   */
  settleBox(id, box, acked = false) {
    this.rebaseHistory(id, box, acked);
    let next = box;
    for (const item of this.pendingHere()) next = applyStep(next, item, id, this.net.merges);
    this.putBox(id, next);
  }

  /** 这台改过、还没回执的文字框的编号。 */
  pendingBoxes() {
    const ids = new Set();
    for (const { board, base } of this.net.outbox) {
      if (base && (!board || board === this.state.id)) for (const id of Object.keys(base)) ids.add(id);
    }
    return ids;
  }

  /** 待发队列里改文字框 id 的第一步。 */
  firstStep(id) {
    return this.net.outbox.find(({ held, board, base }) => (
      held !== "deleted" && base && base[id] && (!board || board === this.state.id)
    )) || null;
  }

  /**
   * 别的设备在这台没回执的几步之前改了文字框 id，服务端上现在是 ``box``：撤销记录里它的每一份都改成
   * 「在别人改过的上面」的样子，撤销时只退回这台写的，两边都删掉的字也不会回来。
   */
  rebaseHistory(id, box, acked = false) {
    const first = this.firstStep(id);
    if (!first || !box) {
      this.served.delete(id);
      return;
    }
    const seen = this.served.get(id);
    const from = seen && seen.cid === first.cid ? seen.box : first.base[id];
    this.served.set(id, { cid: first.cid, box: plainStroke(box) });
    if (acked || !this.net.merges || sameBox(from, box)) return;
    const move = (stroke) => (stroke.id === id ? plainStroke(mergeBox(from, box, stroke)) : stroke);
    for (const action of [...this.undoStack, ...this.redoStack]) {
      if (action.type !== "updated") continue;
      action.before = action.before.map(move);
      action.after = action.after.map(move);
    }
    this.emit("rebased", { id, from, to: box });
  }

  /**
   * 收到了别的设备的操作：它动到的文字框里，这台也有没回执的改动的，合起来。``own``：是这台发的，服务端
   * 拆成了几个，最后一个在回执里。
   */
  settleBoxes(op, own = false) {
    const mine = this.pendingBoxes();
    if (!mine.size) return;
    if (op.op === "clear") for (const id of mine) this.settleBox(id, null, own);
    if (op.op === "remove") for (const id of op.ids || []) if (mine.has(id)) this.settleBox(id, null, own);
    if (op.op === "add" || op.op === "update") {
      for (const stroke of op.strokes || []) if (mine.has(stroke.id)) this.settleBox(stroke.id, stroke, own);
    }
  }

  putBox(id, box) {
    const now = this.state.byId.get(id);
    if (!box) {
      if (!now) return;
      this.state.remove([id]);
    } else if (!now) {
      this.state.add([{ ...box }]);
    } else {
      this.state.mark([{ id, ...marksOf(box) }]);
      if (sameBox(now, box)) return;
      this.state.update([{ ...box }]);
    }
    this.renderer.requestFull();
  }

  /**
   * 这台发的一步有回执了。``boxes`` 是和别人的改动合并之后，和发出去的不一样的文字框（null：没有这个框）。
   * 后面还有没回执的几步时，在它上面接着算。
   */
  onAck({ op, boxes }) {
    this.applyOp(op, { mine: true });
    if (!boxes) return;
    for (const [id, box] of Object.entries(boxes)) this.settleBox(id, box, true);
    this.saveCache();
    this.emit("merged", { ids: Object.keys(boxes) });
    this.emit("change", { board: this.state.id });
  }

  applyBoard(meta, strokes, seq, options = {}) {
    this.state.reset(meta, strokes.map((s) => ({ ...s })));
    this.emit("meta", meta);
    if (!options.keepView) this.restoreView(meta.id);
    this.renderer.requestFull();
    if (!options.fromCache) this.saveCache();
    if (this.target.follow && !this.transient) this.cache.setLast(meta.id);
  }

  /**
   * 把一个操作算到显示的内容上。``context.local``：这台自己还没收到回执的，照样子贴上（applyPending）；
   * 否则是服务端做完的。``context.mine``：是这条连接发出去的那一步的回执；``context.own``：这台发的，但不是回执。
   *
   * 屏幕上的一直是「服务端上的，再算上这台没收到回执的几步」（见 settle）。
   */
  applyOp(op, context = {}) {
    if (!op) return;
    if (context.local) this.applyLocal(op);
    else this.applyServed(op, context);
  }

  applyLocal(op) {
    switch (op.op) {
      case "add":
      case "restore":
        this.state.add((op.strokes || []).map(shownStroke));
        break;
      case "remove":
        this.state.remove(op.ids || []);
        break;
      case "update":
        this.state.update((op.strokes || []).map(shownStroke));
        break;
      case "clear":
        this.state.clear();
        break;
      case "mask":
        for (const entry of op.masks || []) this.setMask(entry);
        break;
      case "tag":
        this.state.mark(op.tags || []);
        break;
      case "meta":
        // 待发的只有改了的那几项，不是整份信息：当成整份用，页面就认不出自己是哪块白板了
        this.showMeta(patchMeta(this.state.meta, op.meta));
        break;
      default:
        return;
    }
    this.renderer.requestFull();
  }

  setMask({ id, m }) {
    const stroke = this.state.byId.get(id);
    if (!stroke) return;
    if (m && m.length) stroke.m = m.map((chain) => chain.slice());
    else delete stroke.m;
  }

  applyServed(op, { mine = false, own = false } = {}) {
    // 攒着没发的擦除已经显示出来了，先放进待发队列，下面才算得上
    if (!mine && this.eraseFlush) this.flushErase();
    switch (op.op) {
      case "meta":
        this.showMeta(this.withPendingMeta(op.meta));
        break;
      case "add":
        for (const stroke of op.strokes) this.dropRemoteLive(stroke.id);
        if (mine) {
          this.renumber(op.strokes);
          this.remark(op.strokes);
        }
        else this.settle(op.strokes.map((stroke) => [stroke.id, stroke]));
        break;
      // 这台自己的回执不动画面：改动早就显示了，这一步从「没回执的」变成「服务端上的」，加起来不变。写完一笔、
      // 回执还没到时又改了它，有的改动还没进待发队列（这一帧擦掉的、套索正拖着的），从服务端的那份重算就没了。
      // 照着做反而会错：擦掉、撤销、再挪动，擦掉的回执一到，撤销回来又挪过的那一笔就没了。遮罩和挪动发的是
      // 全量，回执到时本地往往又擦、又拖了几下，盖回来就是拿旧的盖掉新的（擦痕一节一节，选区拽回半路）。
      // 服务端做出来和发去的不一样时：层叠序号见 renumber，文字框在 settleBoxes 和 onAck 里
      case "remove":
        if (!mine) this.settle((op.ids || []).map((id) => [id, null]));
        break;
      case "clear":
        if (!mine) this.settle([...this.state.byId.keys()].map((id) => [id, null]));
        break;
      case "update":
        if (!mine) this.settle((op.strokes || []).map((stroke) => [stroke.id, stroke]));
        break;
      case "mask":
        if (mine) break;
        this.settle((op.masks || []).map(({ id, m }) => {
          const shown = this.state.byId.get(id); // 遮罩里没有笔画本身，显示着的点是对的
          return [id, shown ? { ...shown, m } : null];
        }));
        break;
      case "tag":
        if (!mine) this.remark((op.tags || []).filter(({ id }) => this.state.byId.has(id)).map((tag) => (
          setMarks({ id: tag.id, ...marksOf(this.state.byId.get(tag.id)) }, tag)
        )));
        return this.saveCache();
      default:
        return;
    }
    // 自己的回执也要：删掉、撤销回来、再改字，前两步的回执到时要在撤销出来的那份上接着算
    this.settleBoxes(op, own || mine);
    this.saveCache();
  }

  /**
   * 服务端上这几笔的分组和锁定是 ``served``：再算上这台没收到回执的 tag，换成那个样子。撤销放回来的那几笔，服务端
   * 照删掉那一刻的放，可能和这台发的不一样。
   */
  remark(served) {
    const now = new Map(served.map((stroke) => [stroke.id, { id: stroke.id, ...marksOf(stroke) }]));
    replaySteps(now, this.pendingHere().map((item) => item.op).filter(({ op }) => op === "tag"));
    this.state.mark([...now].map(([id, stroke]) => ({ id, ...marksOf(stroke) })));
  }

  /** 这台写的几笔有了正式的层叠序号。已经不在板上的（写完又擦了）不管。 */
  renumber(strokes) {
    const { reordered } = this.state.add(strokes.filter(({ id }) => this.state.byId.has(id)));
    if (reordered) this.renderer.requestFull();
  }

  /**
   * 服务端上这几笔现在是 ``served``（``[编号, 整笔或 null]``）：再算上这台没收到回执的几步，换成算出来的样子。
   * 没回执的几步在服务端那边排在它后面，最后算数的就是这个结果。
   *
   * 有没回执的改动的文字框不在这里算（见 settleBoxes），只对一下层叠序号。
   */
  settle(served) {
    const boxes = this.pendingBoxes();
    const now = new Map();
    const numbered = [];
    for (const [id, stroke] of served) {
      if (!boxes.has(id)) now.set(id, stroke);
      else if (stroke && this.state.byId.has(id)) numbered.push({ ...this.state.byId.get(id), n: stroke.n });
    }
    replaySteps(now, this.pendingHere().map((item) => item.op));
    const added = [];
    const changed = [];
    const gone = [];
    for (const [id, stroke] of now) {
      const shown = this.state.byId.get(id);
      if (!stroke) {
        if (shown) gone.push(id);
      } else if (!shown) {
        added.push(shownStroke(stroke));
      } else {
        if (typeof stroke.n === "number" && stroke.n !== shown.n) numbered.push({ ...shown, n: stroke.n });
        if (!sameMarks(shown, stroke)) this.state.mark([{ id, ...marksOf(stroke) }]);
        if (!sameStroke(shown, stroke)) changed.push(shownStroke(stroke));
      }
    }
    if (gone.length) this.state.remove(gone);
    if (changed.length) this.state.update(changed);
    const { added: drawn, reordered } = this.state.add([...numbered, ...added]);
    if (gone.length || changed.length || reordered) this.renderer.requestFull();
    else for (const stroke of drawn) this.renderer.drawCommitted(stroke);
  }

  /** 这块白板上没收到回执的几项。白板已经删掉的不算。 */
  pendingHere() {
    return this.net.outbox.filter(({ held, board }) => held !== "deleted" && (!board || board === this.state.id));
  }

  /** ``meta``：服务端上的白板信息。算上这台没收到回执的改动。 */
  withPendingMeta(meta) {
    let out = meta;
    for (const { op } of this.net.outbox.filter(({ board }) => !board || board === meta.id)) {
      if (op.op === "meta") out = patchMeta(out, op.meta);
    }
    return out;
  }

  onRemoteLive(msg) {
    const key = `r:${msg.id}`;
    if (msg.phase === "b") {
      const stroke = {
        id: msg.id,
        tool: msg.tool,
        color: msg.color,
        w: msg.w,
        p: msg.p ? [...msg.p] : [],
      };
      this.remoteLive.set(msg.id, stroke);
      this.renderer.setLive(key, stroke);
      this.hideWhenQuiet(stroke);
      return;
    }
    const stroke = this.remoteLive.get(msg.id);
    if (!stroke) return;
    if (msg.phase === "m") {
      if (stroke.hidden) this.renderer.setLive(key, stroke); // 只是停了很久，又接着写了
      this.hideWhenQuiet(stroke);
    }
    if (msg.phase === "m" && msg.p) {
      stroke.p.push(...msg.p);
      clearStrokeCache(stroke);
    } else if (msg.phase === "e") {
      if (msg.p) stroke.p.push(...msg.p);
      clearStrokeCache(stroke);
      // 正式操作到达前先留着，避免笔迹闪一下消失。
      setTimeout(() => this.dropRemoteLive(msg.id), REMOTE_LIVE_TTL);
    } else if (msg.phase === "x") {
      this.dropRemoteLive(msg.id);
    }
  }

  /**
   * 别的设备写到一半就没了声音（断网、关了页面）：半截笔迹不会再有下文，收起来。它连回来时会把整笔送到。
   */
  hideWhenQuiet(stroke) {
    clearTimeout(stroke.quiet);
    stroke.hidden = false;
    stroke.quiet = setTimeout(() => {
      if (this.remoteLive.get(stroke.id) !== stroke) return;
      stroke.hidden = true;
      this.renderer.setLive(`r:${stroke.id}`, null);
    }, REMOTE_LIVE_QUIET);
  }

  dropRemoteLive(id) {
    if (!this.remoteLive.has(id)) return;
    clearTimeout(this.remoteLive.get(id).quiet);
    this.remoteLive.delete(id);
    this.renderer.setLive(`r:${id}`, null);
  }

  // ------------------------------------------------------------ 视图

  restoreView(boardId) {
    const saved = this.views.get(boardId);
    if (saved) {
      this.viewport.scale = saved.scale;
      this.viewport.x = saved.x;
      this.viewport.y = saved.y;
      this.clampView();
      return;
    }
    const limits = this.state.limits;
    if (limits) {
      // column、fixed：按画布宽度铺满、停在顶部
      this.viewport.fitWidth(limits, this.renderer.viewW, this.renderer.viewH);
      return;
    }
    const first = this.state.layers[0];
    if (first) {
      // 有图片层（例如题图）：按第一层的宽度铺满，停在它的顶部
      const x0 = first.x || 0;
      this.viewport.fitWidth({ x0, x1: x0 + first.width, y0: first.y || 0 }, this.renderer.viewW, this.renderer.viewH, 16);
      return;
    }
    const bounds = contentBounds(this.state);
    if (this.role === "ipad") {
      // iPad 以 1:1 显示，落笔位置和手感与本机屏幕一致；有内容就停在内容上。
      this.viewport.scale = 1;
      const cx = bounds ? (bounds.x0 + bounds.x1) / 2 : 0;
      const cy = bounds ? (bounds.y0 + bounds.y1) / 2 : 0;
      this.viewport.centerOn(cx, cy, this.renderer.viewW, this.renderer.viewH);
      return;
    }
    if (bounds) this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH);
    else {
      this.viewport.scale = 1;
      this.viewport.centerOn(0, 0, this.renderer.viewW, this.renderer.viewH);
    }
  }

  persistView() {
    if (!this.state.id || this.transient) return;
    this.views.set(this.state.id, this.viewport);
  }

  /**
   * 在同一连接上切换到另一块白板（``createInkPad`` 的 ``open``）。撤销记录清空；
   * 上一块白板还没送达的操作留在待发队列里，照常送达那一块。返回的 Promise 在新白板
   * 载入后完成，服务端拒绝时失败。
   */
  async open(board, { create, readonly } = {}) {
    if (!board) throw new Error("open: 需要白板 id");
    if (this.opening) {
      this.opening.reject(new Error("superseded"));
      this.opening = null;
    }
    // 手上这一笔、正在编辑的字算原来那块的
    this.input.settle();
    if (this.waiting) this.release();
    if (this.state.id === board) this.persist();
    const turn = (this.turn = (this.turn || 0) + 1);
    const cached = await this.cache.loadBoard(board);
    const unsent = readonly ? [] : await this.restoreUnsent();
    // 读缓存的时候屏幕上还是原来那块，照样能写：这期间落的笔、打的字也算它的，写完再换
    await this.lifted();
    if (turn !== this.turn) throw new Error("superseded"); // 等的时候又要换到别的白板
    if (this.state.id !== board) {
      this.leaveBoard();
      this.persist();
    }
    this.target = { ...this.target, board, create, follow: false };
    this.setReadonly(readonly);
    this.undoStack = [];
    this.redoStack = [];
    this.syncHistory();
    if (cached && cached.meta) {
      this.applyBoard(cached.meta, cached.strokes || [], 0, { fromCache: true });
      this.resumeFrom(cached);
    } else {
      this.net.epoch = this.boardEpoch = null;
      this.net.lastSeq = 0;
      if (this.net.local) this.load({});
    }
    const waiting = new Set(this.net.outbox.map((item) => item.cid));
    if (unsent.some((item) => item.board === board && waiting.has(item.cid))) {
      this.net.epoch = null; // 和 bootstrap 一样取整块
      this.net.lastSeq = 0;
    }
    this.reapplyPending("raw");
    if (this.net.local) {
      this.net.open(board);
      if (!cached) this.load({});
      return { ...this.state.meta };
    }
    const done = new Promise((resolve, reject) => {
      this.opening = { board, resolve, reject };
    });
    this.net.open(board, { create, readonly });
    return done;
  }

  /**
   * 连不上服务端时，跟随当前白板的页面换到本机存着的另一块（没跟随的用 open）。没存着、或者这期间连上了，
   * 不换，返回 false。没送到的照样各送各的白板；连上之后服务端给的是哪块，由宿主接着说（whiteboard 的 away.js）。
   */
  async openCached(board) {
    const turn = (this.turn = (this.turn || 0) + 1);
    this.input.settle();
    if (this.waiting) this.release();
    const cached = await this.cache.loadBoard(board);
    const unsent = await this.restoreUnsent();
    await this.lifted(); // 等的时候落的笔算原来那块的
    if (turn !== this.turn || this.net.joined || !cached || !cached.meta) return false;
    this.leaveBoard();
    this.persist();
    this.undoStack = [];
    this.redoStack = [];
    this.syncHistory();
    this.setLocked(board, null);
    this.transient = false;
    this.remoteLive.clear();
    this.renderer.clearLive();
    const waiting = new Set(this.net.outbox.map((item) => item.cid));
    const whole = !cached.epoch || unsent.some((item) => item.board === board && waiting.has(item.cid)); // 同 open
    this.net.boardId = board;
    this.net.epoch = whole ? null : cached.epoch;
    this.net.lastSeq = whole ? 0 : cached.seq || 0;
    this.boardEpoch = cached.opened || cached.epoch || null;
    this.applyBoard(cached.meta, cached.strokes || [], 0, { fromCache: true });
    this.reapplyPending("raw");
    // 正在握手：那边答的是照着原来那块问的，差量会贴到这一块上。重新问
    if (this.net.online) this.net.connect(true);
    return true;
  }

  /** 等手上这一笔写完；抬笔的信号丢了就写到哪算到哪。 */
  async lifted() {
    while (!this.destroyed && this.input.busy() && performance.now() - this.input.lastInputAt < LIFT_LOST) {
      await new Promise((resolve) => setTimeout(resolve, 30));
    }
    this.input.settle();
  }

  /** 写缓存要把整块白板序列化一遍，绝不能在落笔前后插进来。 */
  persistWhenIdle() {
    const input = this.input;
    const busy =
      input && (input.draw || input.erase || performance.now() - input.lastInputAt < SAVE_IDLE);
    if (busy) {
      this.saveCache();
      return;
    }
    const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 0));
    idle(() => this.persist(), { timeout: 2000 });
  }

  /** 待发队列里要存的：临时白板上的不存。 */
  lasting() {
    return this.net.outbox.filter((item) => !item.transient);
  }

  persist() {
    if (!this.state.meta) return;
    if (this.transient) {
      this.journal.sync(this.lasting());
      return;
    }
    this.uncached = false;
    const started = performance.now();
    // 几种时候这份缓存不带序号，回来时取整块：等这一笔写完再换白板时，net 记的已经是下一块的；改掉、删掉的
    // 文字框，还有清空，没有回执时，回执可能在换走之后才到，服务端上的不一定是这里的样子；有消息没处理成时，
    // 序号已经过了那一条，照着补差量会永远少它
    const unsure = (item) => item.board === this.state.id && (item.base || item.op.op === "clear");
    const behind = !!this.waiting || this.net.astray || this.net.outbox.some(unsure);
    const payload = {
      meta: this.state.meta,
      strokes: this.state.strokes.map(plainStroke),
      seq: behind ? 0 : this.net.lastSeq,
      epoch: behind ? null : this.net.epoch,
      build: BUILD, // 哪个版本的页面存的，见 resumeFrom
      opened: this.boardEpoch, // 打开过这块白板的凭据：离线接着写的，连上之后靠它送到
    };
    const built = performance.now();
    // 先于内容：收到过回执的留到后面才删的话，中间没了页面，已经被别的设备删掉的笔画会再贴出来
    this.journal.sync(this.lasting());
    this.cache.saveBoard(this.state.id, payload).then(() => {
      this.perf.mark("写盘", performance.now() - built);
    });
    this.perf.mark("序列化", built - started);
  }

  stopViewAnimation() {
    if (this.viewAnim) {
      cancelAnimationFrame(this.viewAnim);
      this.viewAnim = 0;
    }
  }

  /** 缓动到指定视角。 */
  animateView(target, ms = SNAP_MS) {
    this.stopViewAnimation();
    const from = { scale: this.viewport.scale, x: this.viewport.x, y: this.viewport.y };
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / ms);
      const eased = 1 - Math.pow(1 - t, 3);
      this.viewport.scale = from.scale + (target.scale - from.scale) * eased;
      this.viewport.x = from.x + (target.x - from.x) * eased;
      this.viewport.y = from.y + (target.y - from.y) * eased;
      this.clampView();
      this.renderer.requestView();
      if (t < 1) {
        this.viewAnim = requestAnimationFrame(step);
      } else {
        this.viewAnim = 0;
        this.saveView();
      }
    };
    this.viewAnim = requestAnimationFrame(step);
  }

  /**
   * 笔记：松手（或滚轮停下）时若已经接近「一页正好占满屏幕宽」，就吸附过去，
   * 纸的左右边贴住屏幕两侧。返回是否接管了这次收尾。
   */
  snapToPageWidth() {
    const limits = this.state.limits;
    if (!limits) return false;
    const pageWidth = limits.x1 - limits.x0;
    const target = this.renderer.viewW / pageWidth;
    const current = this.viewport.scale;
    const offset = Math.abs(current - target);
    if (offset > target * SNAP_RATIO) return false; // 离得还远，不打扰
    if (offset < target * 0.002) return false; // 已经贴住了

    // 缩放绕视口中心进行，纵向位置保持不动
    const [, centerWorldY] = this.viewport.toWorld(
      this.renderer.viewW / 2,
      this.renderer.viewH / 2
    );
    this.animateView({
      scale: target,
      x: -limits.x0 * target,
      y: this.renderer.viewH / 2 - centerWorldY * target,
    });
    return true;
  }

  /** 笔记模式不能划出纸外，大白板不受约束。 */
  clampView() {
    const limits = this.state.limits;
    if (limits) this.viewport.clampToPage(limits, this.renderer.viewW, this.renderer.viewH);
  }

  zoom(factor) {
    this.viewport.zoomAt(factor, this.renderer.viewW / 2, this.renderer.viewH / 2);
    this.clampView();
    this.renderer.requestFull();
    this.saveView();
  }

  /** 回到内容：大白板把笔迹全装进视口；笔记按页宽铺满并回到内容开头。 */
  /** ``maxScale``：放大不超过这个倍数（例如速写窗口里一笔短线不放大到占满窗口）。 */
  fit(options = {}) {
    const limits = this.state.limits;
    const bounds = contentBounds(this.state);
    if (limits && limits.y1 !== undefined) {
      this.viewport.fit(limits, this.renderer.viewW, this.renderer.viewH);
    } else if (limits) {
      this.viewport.fitWidth(limits, this.renderer.viewW, this.renderer.viewH);
      if (bounds) {
        this.viewport.y = 24 - bounds.y0 * this.viewport.scale;
        this.clampView();
      }
    } else if (bounds) {
      this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH);
      const max = Number(options.maxScale);
      if (max > 0 && this.viewport.scale > max) {
        this.viewport.scale = max;
        this.viewport.centerOn((bounds.x0 + bounds.x1) / 2, (bounds.y0 + bounds.y1) / 2, this.renderer.viewW, this.renderer.viewH);
      }
    } else {
      this.viewport.scale = 1;
      this.viewport.centerOn(0, 0, this.renderer.viewW, this.renderer.viewH);
    }
    this.renderer.requestFull();
    this.saveView();
  }
}

// 橡皮擦的那部分（切笔画、记遮罩、攒网络操作）单独放在 app-eraser.js，方法装回 InkPad 上。
installEraser(InkPad.prototype);

/** 按 ``transport`` 选项建传输，见构造函数的说明。 */
export function createTransport(transport, handlers) {
  if (transport === "local" || transport === null) return new LocalTransport(handlers);
  if (typeof transport === "function") return transport(handlers);
  if (transport && typeof transport === "object") return new Net({ ...handlers, url: transport.url });
  return new Net(appHost() ? { ...handlers, Socket: AppSocket } : handlers);
}
