// 浏览器用例在页面里用的小工具，挂在 window.__t 上：端到端测试里唯一碰应用内部对象的地方。
//
// support.prepare() 在页面加载之前注入（page.add_init_script），刷新之后还在；没注入过的页面由
// support.wait_online() 补上。
//
// 约定（docs/backlog/034-decoupling.md 第 8 条）：
// - 用例先看页面显示的东西和发出去的请求；看不到的才读内部状态，而且只走这里，不直接写 whiteboard.*。
//   直接写的地方按文件计数，只减不增（tools/page_internals.py，清单是 page_internals.json）。
// - 函数按用例想知道什么起名（现在拿着哪件工具、板上有几笔），不给内部字段套一层同名的壳，
//   也不把应用的对象交出去：返回的都是值（数字、字符串、抄出来的数组）。应用内部换了写法，只改这里。
// - 坐标分两种：「窗口坐标」和鼠标、触摸事件一样，从页面左上角算；「白板坐标」是笔画里存的。
(() => {
  const stage = () => document.getElementById("stage");
  const copy = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));

  // ---------------------------------------------------------------- 输入

  /**
   * 合成一个指针事件并派发出去。默认是笔、编号 1、按下状态；抬笔时 buttons 是 0。
   * ``init`` 里的字段覆盖默认值；``target`` 默认是画布。
   */
  function fire(type, x, y, init = {}, target = stage()) {
    const up = type === "pointerup";
    target.dispatchEvent(
      new PointerEvent(type, {
        clientX: x,
        clientY: y,
        pointerType: "pen",
        pointerId: 1,
        pressure: up ? 0 : 0.5,
        buttons: up ? 0 : 1,
        bubbles: true,
        cancelable: true,
        isPrimary: true,
        ...init,
      }),
    );
  }

  /** 一整笔：落笔、依次移动、在最后一个点抬笔。 */
  function stroke(points, init = {}) {
    fire("pointerdown", points[0][0], points[0][1], init);
    for (const [x, y] of points.slice(1)) fire("pointermove", x, y, init);
    const [x, y] = points[points.length - 1];
    fire("pointerup", x, y, { ...init, pressure: 0 });
  }

  /**
   * 按自己定的时间写一笔：``samples`` 是 ``[[x, y, 毫秒], …]``（窗口坐标），第一个落笔、最后一个抬笔，
   * 一次派发完，中间没有渲染帧。停多久由毫秒说了算，不用真的等。``stay`` 时最后一个不抬笔。
   * ``init`` 改事件的字段（比如 ``pointerType: "touch"`` 用手指写）。
   */
  function timedPen(samples, { stay = false, down = true, init = {} } = {}) {
    const t0 = performance.now();
    samples.forEach(([x, y, ms], i) => {
      const type = i === 0 && down ? "pointerdown" : i + 1 === samples.length && !stay ? "pointerup" : "pointermove";
      const up = type === "pointerup";
      const event = new PointerEvent(type, {
        clientX: x, clientY: y, pointerType: "pen", pointerId: 1, pressure: up ? 0 : 0.6,
        buttons: up ? 0 : 1, bubbles: true, cancelable: true, isPrimary: true, ...init,
      });
      // 构造函数不收 timeStamp，只能盖在这个事件对象上
      Object.defineProperty(event, "timeStamp", { value: t0 + ms });
      stage().dispatchEvent(event);
    });
  }

  /**
   * 不经过浏览器、直接交给输入层的采样（回放走的也是这条路）：浏览器造不出来的合并采样、自己定的
   * 时间戳用它。坐标相对画布左上角；getCoalescedEvents 默认只有它自己。
   */
  function sample(x, y, init = {}) {
    const rect = stage().getBoundingClientRect();
    return {
      clientX: rect.left + x,
      clientY: rect.top + y,
      pointerType: "pen",
      pointerId: 3,
      pressure: 0.5,
      buttons: 1,
      button: 0,
      isPrimary: true,
      preventDefault() {},
      getCoalescedEvents() {
        return [this];
      },
      ...init,
    };
  }

  /** 把一个采样交给输入层。``type`` 是 down / move / up。 */
  function feed(type, event) {
    const input = whiteboard.input;
    if (type === "down") input.onDown(event);
    else if (type === "move") input.onMove(event);
    else input.onUp({ ...event, buttons: 0 });
  }

  /** 用一串采样走完一次输入：第一个落笔、中间移动、最后一个抬笔。 */
  function drive(samples) {
    feed("down", samples[0]);
    for (const s of samples.slice(1, -1)) feed("move", s);
    feed("up", samples[samples.length - 1]);
  }

  /**
   * 拿笔沿着白板坐标里的这些点走一遍（按下、移动、抬起），笔身和屏幕的夹角一直是 ``tilt`` 度。
   * 橡皮多粗由这个角度决定：对着 input-erase.js 的 ERASER_CURVE 选。
   */
  function penAlong(points, tilt) {
    const pen = { pointerId: 8, altitudeAngle: (tilt * Math.PI) / 180, azimuthAngle: 0.8 };
    drive(points.map(([x, y]) => sample(...whiteboard.viewport.toScreen(x, y), pen)));
  }

  /** 有一笔正在写（落了笔、还没抬）。 */
  const writing = () => whiteboard.input.draw !== null;

  /** Pencil 正在写，或者刚抬起不久：这时手指算手掌，不平移。 */
  const palmGuarded = () => whiteboard.input.penActive();

  /** 正在写的这一笔：实时层画出来的点数、其中真的写下的点数（差的是预测）。 */
  const liveStroke = () => ({
    shown: whiteboard.renderer.liveStrokes.get("local").p.length / 3,
    written: whiteboard.input.draw.stroke.p.length / 3,
  });

  /** 屏幕上有几笔是别的设备正在写的。 */
  const othersWriting = () => [...whiteboard.renderer.liveStrokes.keys()].filter((key) => key !== "local").length;

  /** 打开手指书写。 */
  const writeWithFingers = () => whiteboard.input.setFingerDraw(true);

  /** 白板现在认得几根按着的手指。 */
  const fingersDown = () => whiteboard.input.pointers.size;

  /** 造出「浏览器把手指的指针捕获从白板拿走」：之后它在别处抬起，白板收不到。 */
  function dropCapture() {
    for (const id of whiteboard.input.pointers.keys()) stage().releasePointerCapture(id);
  }

  // ---------------------------------------------------------------- 连接

  /** 连着 Mac，而且写的都送到了。 */
  const online = () => !!window.whiteboard && whiteboard.net.status === "online";

  /** 写的、擦的都收到了回执。 */
  const allSent = () => whiteboard.net.outbox.length === 0;

  /** 页面知道自己断线了。 */
  const offline = () => !!window.whiteboard && whiteboard.net.status === "offline";

  /** 连上了，而且这块白板的内容已经到齐：可以照常收发。 */
  const joined = () => whiteboard.net.joined;

  /** 还没有回执的操作里，文字框写着的那些字（框一样的每一步各算一次）。 */
  const unsentTexts = () => whiteboard.net.outbox.flatMap((one) => (one.op.strokes || []).map((s) => s.x || ""));

  /** 浏览器缓存里存着几步没送到、留在这台设备上的操作：刷新之后靠它。 */
  const savedHeld = async () => ((await whiteboard.cache.loadPending()) || []).filter((one) => one.held).length;

  /** 浏览器缓存里存着的这块白板有几笔；还没存过时是 null。 */
  const savedStrokes = async () => {
    const saved = await whiteboard.cache.loadBoard(whiteboard.state.id);
    return saved ? saved.strokes.length : null;
  };

  /** 浏览器缓存里还记着几步没有回执的操作。 */
  const savedUnsent = async () => ((await whiteboard.cache.loadPending()) || []).length;

  /** 白板库里只读查看应用白板的那块手写板连上了没有。 */
  const viewerStatus = () => whiteboard.appViewer && whiteboard.appViewer.pad.status;

  /** 系统把浏览器的库关了，页面不知道。 */
  const closeStore = () => whiteboard.cache.db.close();

  /** 连接断掉。页面过一会儿才从 WebSocket 那里知道；``noticed`` 时马上就知道。 */
  function loseConnection({ noticed = false } = {}) {
    whiteboard.net.ws.close();
    if (noticed) whiteboard.net._lost();
  }

  /** 从现在起连不上 Mac，页面自己知道；``reconnect`` 或者刷新之后恢复。刷新时页面还是取得到的（断网时连页面都打不开）。 */
  function cutOff() {
    whiteboard.net.connect = () => {};
    whiteboard.net._lost();
  }

  /** 不等重试的间隔，马上换一条新连接；``cutOff`` 之后也用它连回来。 */
  function reconnect() {
    delete whiteboard.net.connect;
    whiteboard.net.connect(true);
  }

  /** 重新向服务端要一次这块白板。 */
  const askAgain = () => whiteboard.resync();

  /** 从现在起这条连接上什么都收不到（发得出去）：回执丢了。换一条连接就好了。 */
  function loseReceipts() {
    whiteboard.net.ws.onmessage = () => {};
  }

  let late = null;
  let heldAcks = () => 0;

  /** 收到的先攒着，``deliverHeld()`` 时再按顺序交给页面：回执来得慢。 */
  function holdReceipts() {
    const { ws } = whiteboard.net;
    const now = ws.onmessage;
    const messages = [];
    ws.onmessage = (event) => messages.push(event);
    heldAcks = () => messages.filter(({ data }) => JSON.parse(data).t === "ack").length;
    late = () => {
      ws.onmessage = now;
      messages.forEach((event) => now(event));
    };
  }

  const deliverHeld = () => late();

  /** 攒着几条回执。 */
  const receiptsHeld = () => heldAcks();

  let live = [];

  /** 从现在起记下收到了哪些白板上别人正在写的笔迹，用 ``liveBoards()`` 取。 */
  function watchLive() {
    const { net } = whiteboard;
    const { onMessage } = net;
    live = [];
    net.onMessage = (msg) => {
      if (msg.t === "live") live.push(net.boardId);
      onMessage(msg);
    };
  }

  const liveBoards = () => [...live];

  /** 页面处理下一条 ``kind`` 消息时出错：代替界面里谁也没料到的错。 */
  /** 写着字时攒下、抬笔才处理的消息里，让下一条这种的处理不成。 */
  function breakHeld(kind) {
    const { onMessage } = whiteboard;
    whiteboard.onMessage = (msg) => {
      if (msg.t !== kind || msg.mine) {
        onMessage.call(whiteboard, msg);
        return;
      }
      whiteboard.onMessage = onMessage;
      throw new Error("测试里故意让这条消息处理不成");
    };
  }

  const messagesHeld = () => (whiteboard.waiting ? whiteboard.waiting.queue.length : 0);

  function breakNext(kind) {
    const { net } = whiteboard;
    const { onMessage } = net;
    net.onMessage = (msg) => {
      if (msg.t !== kind) {
        onMessage(msg);
        return;
      }
      net.onMessage = onMessage;
      throw new Error("测试里故意让这条消息处理不成");
    };
  }

  /** 收到服务端的第几步操作了：两台设备的这个数一样，板上的东西就该一样。 */
  const received = () => whiteboard.net.lastSeq;

  /** 之后的改动只留在这台设备上，不发出去。 */
  function stayLocal() {
    whiteboard.net.send = () => {};
  }

  /** 回执晚 ``ms`` 毫秒才到，把局域网的往返放大出来；别的消息照旧。 */
  function delayAcks(ms) {
    const net = whiteboard.net;
    const arrive = net._ack.bind(net);
    net._ack = (msg) => setTimeout(() => arrive(msg), ms);
  }

  // ---------------------------------------------------------------- 白板

  /**
   * 正开着的这块白板：``id``、``kind``（note 笔记 / board 大白板 / doc 文档）、``background`` 背景样式，
   * ``width`` 是纸宽（四向无限的没有，是 null）。
   */
  function board() {
    const { id, kind, limits, meta } = whiteboard.state;
    const doc = meta && meta.data && meta.data.doc;
    return {
      id,
      kind: doc ? "doc" : kind,
      background: meta && meta.background ? meta.background.pattern : null,
      width: limits ? limits.x1 - limits.x0 : null,
    };
  }

  /** 换纸的颜色。我们的界面上没有这一项，嵌入白板的应用可以设。 */
  const setPaper = (paper) => whiteboard.setMeta({ background: { ...whiteboard.state.meta.background, paper } });

  /** 正开着的白板有几页。 */
  const pageCount = () => whiteboard.state.layers.filter((layer) => layer.sheet).length;

  /** 每一笔（按写的先后）在第几页上，从 1 数；不在任何一页上是 0。 */
  const inkPages = () => {
    const sheets = whiteboard.state.layers.filter((layer) => layer.sheet);
    return whiteboard.state.strokes.map(({ p }) => (
      sheets.findIndex((sheet) => p[1] >= sheet.y && p[1] <= sheet.y + sheet.height) + 1
    ));
  };

  /** 服务端让这台设备打开的是哪一块：笔还按着时，屏幕上可能还没换过去。 */
  const toldBoard = () => whiteboard.net.boardId;

  /** 页面自己打开一块白板（嵌入的手写板这样换题）。 */
  function openBoard(id) {
    whiteboard.open(id);
  }

  /** 服务端说这块白板现在只读，内容没有变。 */
  const lockBoard = () => whiteboard.receive({ t: "locked", board: whiteboard.state.id, locked: { reason: "corrupt" } });

  /** 不经过白板库，直接让所有设备换到这块白板。 */
  const chooseBoard = (id) => whiteboard.net.send({ t: "sel", board: id, id });

  /** 不经过白板库，直接把一块白板彻底删除。 */
  function purgeBoard(id) {
    for (const t of ["delboard", "purge"]) whiteboard.net.send({ t, board: id });
  }

  /** 这台设备收到的白板名单，按服务端给的顺序；``file`` 是文档板的原件名。 */
  const boards = () =>
    whiteboard.ui.boards.map(({ id, name, kind, folder, trashed, doc }) => ({
      id,
      name: name || "",
      kind,
      folder: folder || "",
      trashed: !!trashed,
      file: doc ? doc.name : null,
    }));

  /** 这台设备收到的文件夹名单。 */
  const folders = () => [...whiteboard.ui.folders];

  // ---------------------------------------------------------------- 笔画

  /** 板上的每一笔（字段见 docs/format.md），从下到上。 */
  const strokes = () =>
    whiteboard.state.strokes.map(({ id, tool, color, w, p, m, cut, x, fs, lh, b, br }) =>
      copy({ id, tool, color, w, p, m: m || [], cut: cut || 0, x, fs, lh, b, br }),
    );

  /** 编号是 ``id`` 的这一笔带着的全部字段，页面自己算的缓存（下划线开头）不算；没有这一笔是 null。 */
  function strokeFields(id) {
    const stroke = whiteboard.state.byId.get(id);
    return stroke ? copy(Object.fromEntries(Object.entries(stroke).filter(([key]) => !key.startsWith("_")))) : null;
  }

  /** 文档板每一页的位置：``{ x, y }``，从上到下。 */
  const sheets = () => whiteboard.state.layers.filter((layer) => layer.sheet).map(({ x, y }) => ({ x, y }));

  /** 第 ``number`` 页（从 1 数）在窗口上的 [左, 上, 右, 下]。 */
  function pageOnScreen(number) {
    const page = whiteboard.state.layers.filter((layer) => layer.sheet)[number - 1];
    return [...toWindow(page.x, page.y), ...toWindow(page.x + page.width, page.y + (page.height || page.width))];
  }

  /** 看得见的页，页面图都画上去了，也没有更清楚的正在取。只有纸、图还没到时，空白页看着一样，边上差半个像素。 */
  function pagesDrawn() {
    if (!window.whiteboard || !whiteboard.renderer) return true; // 白板还没起来，或者不是白板页
    const { painted, images } = whiteboard.renderer;
    if (!painted.size && whiteboard.state.layers.some((layer) => layer.src)) return false; // 一页都还没画过
    // 只算现在要的：放大时取的图，缩小之后就停在「下载完」，不会再画
    const wanted = (index) => images.plan.filter((item) => item.index === index && !item.later);
    const state = ({ index, width }) => images.entries.get(index)?.get(width)?.state;
    const busy = (index) => wanted(index).some((item) => /^(loading|loaded|decoding)$/.test(state(item)));
    return [...painted].every(([index, width]) => width > 0 && !busy(index));
  }

  /** 第 ``number`` 页和下一页中间的那一点（白板坐标）。 */
  function betweenPages(number) {
    const pages = whiteboard.state.layers.filter((layer) => layer.sheet);
    const [page, next] = [pages[number - 1], pages[number]];
    return [page.x + page.width / 2, (page.y + (page.height || page.width) + next.y) / 2];
  }

  const strokeCount = () => whiteboard.state.strokes.length;

  /** 板上的图片，按放上去的先后：编号和用的是哪个文件。 */
  const pictures = () => whiteboard.state.strokes.filter((s) => s.tool === "image").map(({ id, src }) => ({ id, src }));

  /** 每一笔的编号和起点，和上下顺序无关：两台设备逐个比。 */
  const strokePlaces = () =>
    whiteboard.state.strokes
      .map((s) => `${s.id}@${Math.round(s.p[0])},${Math.round(s.p[1])}`)
      .sort()
      .join(" ");

  /** 第 ``index`` 笔的起点在窗口上的位置。 */
  function strokeStart(index = 0) {
    const [x, y] = whiteboard.state.strokes[index].p;
    return toWindow(x, y);
  }

  /** 板上换成只有这几笔，之后的改动不发出去。 */
  function putStrokes(list) {
    stayLocal();
    whiteboard.state.reset(whiteboard.state.meta, list);
    whiteboard.renderer.requestFull();
  }

  /** 往板上加这几笔，照常发给别的设备：造出界面上写不出来的笔画（旧数据、别的程序写的）。 */
  const addStrokes = (list) => whiteboard.insertStrokes(copy(list));

  /** 改分组、锁定，和界面上的一样发出去。 */
  const tag = (tags) => whiteboard.tagStrokes(tags);

  /**
   * 放一张图片（``data`` 是文件的 base64），和界面上粘贴走同一条路：先收下文件，再放到白板上。中间在窗口坐标
   * (x, y)，宽最多 ``width`` 个屏幕像素。返回它的编号。
   */
  async function putPicture(data, x, y, width = Infinity) {
    return putPictureFile(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))]), x, y, width);
  }

  /** 同 ``putPicture``，图片是页面上的一个 Blob 或者用户选的 File。 */
  async function putPictureFile(blob, x, y, width = Infinity) {
    const { newPicture } = await import(new URL("/inksync/pictures.js", location.href).href);
    const file = await whiteboard.pictures.add(blob);
    const [cx, cy] = whiteboard.toWorld(x, y);
    const picture = newPicture(whiteboard.input.newStrokeId(), file, { cx, cy, maxWidth: width / whiteboard.viewport.scale });
    whiteboard.insertStrokes([picture]);
    return picture.id;
  }

  /** 传图片时多少毫秒没有动静就放下，平时是两分钟。 */
  function giveUpUploadsAfter(ms) {
    whiteboard.pictures.stalled = ms;
  }

  /** 改一张图片：``how`` 是 pictures.js 里的函数（dragEdge、turnPicture……），后面是它的参数。 */
  async function editPicture(id, how, ...args) {
    const actions = await import(new URL("/inksync/pictures.js", location.href).href);
    whiteboard.updateStrokes([actions[how](whiteboard.state.byId.get(id), ...args)]);
  }

  /** 按编号删掉几笔。 */
  const removeStrokes = (ids) => whiteboard.deleteStrokes(ids);

  /** 整板的笔迹挪开这么多（白板坐标），和拿选择工具拖一样发给别的设备。 */
  const shiftStrokes = (dx, dy) =>
    whiteboard.updateStrokes(
      whiteboard.state.strokes.map((s) => ({ ...s, p: s.p.map((v, i) => (i % 3 === 0 ? v + dx : i % 3 === 1 ? v + dy : v)) })),
    );

  /** 整板的笔迹换成这个颜色，和选中以后在面板里改颜色一样发给别的设备。 */
  const recolor = (color) => whiteboard.updateStrokes(whiteboard.state.strokes.map((s) => ({ ...s, color })));

  const undo = () => whiteboard.undo();
  const redo = () => whiteboard.redo();

  /** 菜单里的「清空」。 */
  const clearBoard = () => whiteboard.actions().onClear();

  /**
   * 橡皮用例的起点：板上只剩一条很宽的横向笔画 ``band``，工具切到像素橡皮，
   * 改动不发出去（这些用例只看本地状态）。
   */
  function band({ width = 96, count = 200, from = -400, step = 4, y = -10 } = {}) {
    const p = [];
    for (let i = 0; i < count; i++) p.push(from + i * step, y, 1);
    putStrokes([{ id: "band", tool: "pen", color: "#000", w: width, p, n: 1 }]);
    whiteboard.ui.tools.select("eraser");
    whiteboard.ui.tools.setEraserMode("pixel");
  }

  /** 这条笔画被像素橡皮擦出来的痕迹：每次拖动一条链 ``[半径, x, y, x, y, …]``，没擦过是空数组。 */
  const mask = (id = "band") => copy((whiteboard.state.byId.get(id) || {}).m || []);

  /** 这条笔画上有几条擦痕；板上没有这一笔时是 null。 */
  const maskChains = (id) => (whiteboard.state.byId.has(id) ? mask(id).length : null);

  /** 每一笔上的擦痕一共几段（擦得越碎段数越多，画起来越慢）。 */
  const maskSizes = () => whiteboard.state.strokes.map((s) => whiteboard.maskSize(s));

  /**
   * 把一个 Path2D 按 nonzero 填进一块画布，返回每个像素是否有墨。
   * ``box`` 是世界坐标里的范围 [x0, y0, x1, y1]，``scale`` 是每个世界单位几个像素。
   */
  function raster(path, box, scale = 2) {
    const [x0, y0, x1, y1] = box;
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil((x1 - x0) * scale);
    canvas.height = Math.ceil((y1 - y0) * scale);
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.setTransform(scale, 0, 0, scale, -x0 * scale, -y0 * scale);
    ctx.fillStyle = "#000";
    ctx.fill(path, "nonzero");
    const data = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
    const ink = new Uint8Array(canvas.width * canvas.height);
    for (let i = 0; i < ink.length; i++) ink[i] = data[i * 4 + 3] > 127 ? 1 : 0;
    return { ink, width: canvas.width, height: canvas.height };
  }

  /**
   * 把整块白板渲染到一块画布上（不带背景），给出画布和它对应的世界范围。``inkAt`` 收白板坐标，
   * 说那一点有没有墨，画布外面是 null。
   */
  function render() {
    const bounds = whiteboard.state.contentBounds();
    const canvas = whiteboard.Renderer.renderToCanvas(whiteboard.state, {
      scale: 1,
      background: false,
      bounds,
    });
    const data = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
    const inkAt = (wx, wy) => {
      const x = Math.round(wx - bounds.x0);
      const y = Math.round(wy - bounds.y0);
      if (x < 0 || y < 0 || x >= canvas.width || y >= canvas.height) return null;
      return data[(y * canvas.width + x) * 4 + 3] > 127;
    };
    return { canvas, bounds, data, inkAt };
  }

  // ---------------------------------------------------------------- 文字框

  const firstText = () => whiteboard.state.strokes.find((s) => s.tool === "text");

  /** 板上的每个文字框：``x`` 字、``p`` 框的两角、``fs`` 字号、``color``、``b`` 粗体、``br`` 自动换行、``lh`` 行距（没有是 null）。 */
  const texts = () =>
    strokes()
      .filter((s) => s.tool === "text")
      .map(({ x, p, fs, color, b, br, lh }) => ({ x, p, fs, color, b: b || null, br: br || null, lh: lh || null }));

  /** 每个文字框的编号、字和画出来的范围（白板坐标），按编号排。 */
  const textBoxes = () =>
    whiteboard.state.strokes
      .filter((s) => s.tool === "text")
      .map((s) => {
        const b = whiteboard.strokeBBox(s);
        return { id: s.id, x: s.x, box: [b.x0, b.y0, b.x1, b.y1] };
      })
      .sort((a, b) => (a.id < b.id ? -1 : 1));

  /** 改几个文字框：``[{ id, 要改的字段 }]``，别的照旧；写 undefined 是去掉那个字段。算一步。 */
  const changeTexts = (list) =>
    whiteboard.updateStrokes(list.map(({ id, ...changes }) => ({ ...whiteboard.state.byId.get(id), ...changes })));

  /** 编辑器里打的字先不同步出去：造出「还没到同步的时候」。 */
  function holdTyping() {
    whiteboard.text.sync = () => {};
  }

  let arrived = [];

  /** 从现在起记下每次和服务端对齐的那一刻，板上有哪些字；用 ``textsOnSync()`` 取。 */
  function watchSync() {
    arrived = [];
    whiteboard.on("synced", () => arrived.push(texts().map((t) => t.x)));
  }

  const textsOnSync = () => copy(arrived);

  /**
   * 第一个文字框画成哪几行：每行的字 ``text``，和这一行里粗的那几段 ``bold``。画布、编辑器都照这个分。
   */
  async function textRows() {
    // 写全地址：这个文件是注入的，WebKit 不知道它自己的地址，认不出相对的
    const { textLines, runsOf } = await import(new URL("/inksync/text.js", location.href).href);
    const text = firstText();
    return textLines(text).map(({ start, end }) => ({
      text: text.x.slice(start, end),
      bold: runsOf(text, start, end)
        .filter((run) => run.bold)
        .map((run) => text.x.slice(run.start, run.end)),
    }));
  }

  /** 第一个文字框（连同字多了往下长出来的部分）在窗口上的 [x0, y0, x1, y1]；没有文字框时是 null。 */
  function textOnScreen() {
    const text = firstText();
    if (!text) return null;
    const box = whiteboard.strokeBBox(text);
    return [...toWindow(box.x0, box.y0), ...toWindow(box.x1, box.y1)];
  }

  let seen = [];

  /** 从现在起记下板上出现过的每一版字，用 ``textsSeen()`` 取：中途一闪而过的也算。 */
  function watchTexts() {
    seen = [];
    whiteboard.on("change", () => seen.push(...texts().map((t) => t.x)));
  }

  const textsSeen = () => [...seen];

  /** 文档板每一页正文的字号读回来了：之后新建的文字框才会照着它。 */
  const bodySizesKnown = () => {
    const known = whiteboard.text.docSizes;
    return !!(known && known.sizes);
  };

  /** 画面正中那一页上，字和横线在哪里也读回来了：之后点一下打的字照着旁边的字、坐在线上。 */
  const nearbyTextKnown = () => !!whiteboard.text.marksOn(whiteboard.currentDocPage());

  /** 造出「文字框在数据里、屏幕上没画出来」。 */
  function hideTexts() {
    whiteboard.renderer.setHidden(whiteboard.state.strokes.filter((s) => s.tool === "text").map((s) => s.id));
    whiteboard.renderer.requestFull();
  }

  /** 让应用自己查一遍有几个文字框没画出来（白板载入之后它会自己查一次）。 */
  const missingTexts = () => whiteboard.text.auditDrawn().length;

  // ---------------------------------------------------------------- 工具

  /** 白板现在认的是哪件工具：pen / marker / highlighter / eraser / lasso / text。 */
  const tool = () => whiteboard.tool.tool;

  /** 手里这支的颜色和写出来的粗细。 */
  const ink = () => ({ color: whiteboard.tool.color, width: whiteboard.tool.width });

  /** 哪一种橡皮：object 整笔删 / pixel 擦掉碰到的。 */
  const eraserMode = () => whiteboard.tool.eraserMode;

  /** 屏幕上橡皮那个圈的半径（白板坐标）；没有圈时是 null。 */
  const eraserCircle = () => (whiteboard.renderer.cursor ? whiteboard.renderer.cursor.r : null);

  /** 笔具盘的样子：``state`` 是 docked 长条 / moving 拖着 / minimized 圆，``dock`` 是停在哪一边。 */
  const picker = () => ({ state: whiteboard.ui.pk.state, dock: whiteboard.ui.pk.dock });

  /** 把笔具盘收成圆，停在 ``corner``（tl / tr / bl / br）。 */
  const minimizePicker = (corner) => whiteboard.ui.pk.minimize(corner);

  /** 笔具盘停到哪一边（bottom / top / left / right），不走拖动和落位的动画。 */
  function dockPicker(side) {
    const pk = whiteboard.ui.pk;
    pk.dock = side;
    pk.minCorner = null;
    pk._layoutBar();
    pk._setState("docked");
    pk._apply(pk._geom());
  }

  /** 界面知道自己是 Mac 上的那个窗口了（版本号这些从本地接口取回来了）。 */
  const nativeReady = () => !!(whiteboard.ui.info && whiteboard.ui.info.native === true);

  /** 服务端把地址、存储目录告诉界面了没有；界面还没建好是 null。 */
  const toldByServer = () => (window.whiteboard ? !!whiteboard.ui.info : null);

  /** 界面上冒出一条消息，和应用自己说话走同一条路；数组是几句各占一行。 */
  const say = (text, icon = "info") => void saying(text, icon);
  /** 同上，返回应用给的那个对象：可以接着 update 成结果。 */
  const saying = (text, icon = "info") => whiteboard.ui.message(text, icon, 600000);

  /** 提示这台设备上的一份反馈到了哪一步（sending、sent、mac、network、login），每次算新的一份。 */
  const feedbackSays = (state) => whiteboard.feedback.say(`shown-${performance.now()}`, state);

  /** 用户在 GitHub 的网页上点了同意（或者没有成），Mac 告诉页面。 */
  const feedbackLogin = (ok) => whiteboard.feedback.onMessage({ t: "feedback-login", ok });

  /** 一下子新建几个文件夹：「第 1 章」「第 2 章」……。 */
  function newFolders(count) {
    for (let n = 1; n <= count; n += 1) whiteboard.net.send({ t: "newfolder", name: `第 ${n} 章` });
  }

  /** 收起所有消息。 */
  const hush = () => {
    // 点掉一条，等着的下一条才出来
    for (let node; (node = document.querySelector(".notice:not(.leaving)")); ) node.click();
  };

  /** Mac 发来一份打开着白板的设备名单（不含自己）：``[{ label, role, page }]``，``page`` 是在看第几页，不给就是没打开白板。 */
  function devicesSeen(list) {
    const devices = list.map(({ label, role = "ipad", page, board }, index) => {
      const sheet = page && whiteboard.state.layers.filter((layer) => layer.sheet)[page - 1];
      const at = sheet ? [sheet.x, sheet.y, sheet.x + sheet.width, sheet.y + sheet.height] : [0, 0, 800, 600];
      const view = page || board ? { board: board || whiteboard.state.id, x0: at[0], y0: at[1], x1: at[2], y1: at[3] } : null;
      return { id: `seen-${index}`, label, role, view };
    });
    // 服务端随时会再发一份真的名单（这台设备报了一次视口就发），发来的不再理会，不然刚放上的就没了
    const app = Object.getPrototypeOf(whiteboard);
    whiteboard.onMessage = (message) => message.t !== "devices" && app.onMessage.call(whiteboard, message);
    app.onMessage.call(whiteboard, { t: "devices", devices });
  }

  // ---------------------------------------------------------------- 视口和画面

  /** 视口的平移量。 */
  const view = () => [whiteboard.viewport.x, whiteboard.viewport.y];

  const scale = () => whiteboard.viewport.scale;

  /** 没有正在走的缓动（吸附到页宽、跳到别处），松手之后的惯性也停了。 */
  const viewStill = () => whiteboard.viewAnim === 0 && !whiteboard.input.momentum;

  /** 窗口坐标 → 白板坐标。 */
  const toBoard = (x, y) => whiteboard.toWorld(x, y);

  /** 白板坐标 → 窗口坐标。 */
  function toWindow(x, y) {
    const rect = stage().getBoundingClientRect();
    const [sx, sy] = whiteboard.viewport.toScreen(x, y);
    return [sx + rect.left, sy + rect.top];
  }

  /** 把白板坐标 (x, y) 移到画面正中，给了 ``zoom`` 就换成这个缩放；笔记照样不能移出纸外。 */
  function lookAt(x, y, zoom = scale()) {
    const { width, height } = stage().getBoundingClientRect();
    whiteboard.viewport.scale = zoom;
    whiteboard.viewport.centerOn(x, y, width, height);
    whiteboard.clampView();
    whiteboard.renderer.requestFull();
    whiteboard.emit("view");
  }

  /** 缩到全部内容都看得见。 */
  const fitAll = () => whiteboard.fit();

  /** 缩放换成 ``zoom``，画面正中不动。 */
  const zoomTo = (zoom) => whiteboard.zoom(zoom / scale());

  /** 把文档板第 ``number`` 页（从 1 起）的中间移到画面正中，返回那一点的窗口坐标。 */
  function lookAtPage(number) {
    const page = whiteboard.state.layers.filter((layer) => layer.sheet)[number - 1];
    const middle = [page.x + page.width / 2, page.y + (page.height || page.width) / 2];
    lookAt(...middle);
    return toWindow(...middle);
  }

  /** 笔记的纸左右两边在窗口上的位置。 */
  function paperEdges() {
    const { x0, x1 } = whiteboard.state.limits;
    return [toWindow(x0, 0)[0], toWindow(x1, 0)[0]];
  }

  /** 把尺子转到 ``degrees`` 度，和两指转它一样。 */
  function turnRuler(degrees) {
    whiteboard.input.ruler.angle = (degrees * Math.PI) / 180;
    whiteboard.renderer.requestFull();
  }

  /** 该画的都画上去了，没有等着重画的。 */
  const drawn = () => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty;

  /** 整屏重画过几次。 */
  const fullRedraws = () => whiteboard.renderer.stats.full;

  /** 元素外框的中心点（屏幕坐标）。 */
  function center(selector) {
    const r = document.querySelector(selector).getBoundingClientRect();
    return [r.left + r.width / 2, r.top + r.height / 2];
  }

  // ---------------------------------------------------------------- iPad 外壳和录像

  /** Pencil 的笔迹从哪来：shell 外壳送的采样 / browser 浏览器的指针事件。 */
  const penSource = () => whiteboard.input.stats.source;

  /** 外壳送采样的情况，和诊断面板上显示的是同一份。 */
  function shellReport() {
    const s = whiteboard.input.stats;
    return {
      version: s.shellVersion,
      perSecond: s.shellHz, // 每秒多少个采样
      movesPerSecond: s.shellMoveHz, // 其中多少个是新位置
      offset: s.shellDev, // 和 Safari 报的位置平均差几个像素
      offsetFrom: s.shellDevN, // 比了几个点
      forceFixed: s.shellUpd, // 补上了几次力度
      forceTooLate: s.shellUpdLate, // 几次力度来晚了，丢掉的
      closedByPage: s.shellOrphan, // 几笔没等到抬笔，网页替它收的尾
      fromSafari: s.shellFallback, // 断流时用 Safari 事件补了几个点
    };
  }

  const record = (name) => whiteboard.recorder.start(name);
  const stopRecording = () => copy(whiteboard.recorder.stop());

  /** 把录像从头放一遍（不按原来的时间等），返回放完之后板上的笔画。 */
  const replay = (data) => whiteboard.recorder.replay(data, { wait: false });

  window.__t = {
    ...{ fire, stroke, timedPen, sample, feed, drive, penAlong, writing, palmGuarded, liveStroke, othersWriting, writeWithFingers, fingersDown, dropCapture },
    ...{ online, offline, joined, allSent, unsentTexts, savedHeld, savedUnsent, savedStrokes, closeStore, viewerStatus, received, stayLocal, delayAcks },
    ...{ loseConnection, cutOff, reconnect, askAgain, loseReceipts, holdReceipts, deliverHeld, receiptsHeld, watchLive, liveBoards, breakNext, breakHeld, messagesHeld },
    ...{ board, setPaper, pageCount, inkPages, toldBoard, openBoard, lockBoard, chooseBoard, purgeBoard, boards, folders },
    ...{ strokes, strokeFields, sheets, pageOnScreen, pagesDrawn, betweenPages, strokeCount, pictures, strokePlaces, strokeStart, putStrokes, addStrokes, putPicture, putPictureFile, tag, giveUpUploadsAfter, editPicture, removeStrokes, shiftStrokes, recolor, undo, redo, clearBoard },
    ...{ band, mask, maskChains, maskSizes, raster, render },
    ...{ textBoxes, changeTexts, holdTyping, watchSync, textsOnSync },
    ...{ texts, textRows, textOnScreen, watchTexts, textsSeen, bodySizesKnown, nearbyTextKnown, hideTexts, missingTexts },
    ...{ tool, ink, eraserMode, eraserCircle, picker, minimizePicker, dockPicker, nativeReady, toldByServer, say, saying, feedbackSays, feedbackLogin, hush, newFolders, devicesSeen },
    ...{ view, scale, viewStill, toBoard, toWindow, lookAt, fitAll, zoomTo, lookAtPage, paperEdges, turnRuler, drawn, fullRedraws, center },
    ...{ penSource, shellReport, record, stopRecording, replay },
  };
})();
