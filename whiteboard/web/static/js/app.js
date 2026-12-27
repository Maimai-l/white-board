// 白板应用：在手写板（inksync 的 pad.js）上加白板选择界面、设置、导入导出、更新和快捷键。
//
// 书写、橡皮擦、撤销、同步和视口都在 InkPad 里；这里只把它的事件接到界面上，
// 再加上只有白板应用才有的功能。其他应用嵌入手写板时不需要这个文件。

import { InkPad, deviceClientId } from "/inksync/pad.js";
import { penAltitude } from "/inksync/input.js";
import { Renderer } from "/inksync/renderer.js";
import { Ruler } from "/inksync/ruler.js";
import { NO_FEEDBACK, NO_GROUPS, NO_LASSO, NO_PICTURES, NO_SCRUBBER, NO_TEXT, brokenParts, build, onBrokenPart, partsSettled } from "./parts.js";
import { TOOL_KEYS, UI, installParts } from "./ui.js";
import {
  strokePaths,
  strokeOutline,
  maskSize,
  pressureForFactor,
  simplifyMask,
  splitStroke,
  strokeBBox,
  strokeHit,
  strokeRadius,
} from "/inksync/stroke.js";
import { debounce, isTextField, uid } from "/inksync/util.js";
import {
  boardView,
  loadFingerDraw,
  loadShapeLines,
  saveFingerDraw,
  saveScrubber,
  saveShapeLines,
  prepareThumb,
  uploadThumb,
} from "./boards.js";
import { reportError, reportUncaughtErrors, setReportURL } from "/inksync/report.js";
import { openOverlay, overlayOpen } from "./overlays.js";
import { swallowLiftClick } from "./ui-common.js";
import { shellCommand } from "/inksync/shell.js";
import { pairState } from "./paired.js";
import { appHost, postFile } from "/inksync/app-host.js";
import { Away, rememberedPerms } from "./away.js";
import { EDIT_REPORT_MS, VIEW_REPORT_MS, deviceName, devicePlace, viewForRect } from "./devices.js";
import { contentBounds } from "/inksync/exporter.js";
import { MAX_SCALE, MIN_SCALE } from "/inksync/viewport.js";

export { reportError };

// iPad 上没有控制台：页面报错送到 Mac 的终端日志里
setReportURL("/api/debug");
reportUncaughtErrors();

function resolveRole() {
  const params = new URLSearchParams(location.search);
  const asked = params.get("role");
  if (asked === "mac" || asked === "ipad") return asked;
  const fromServer = document.documentElement.dataset.role;
  if (navigator.maxTouchPoints > 1) return "ipad";
  return fromServer === "ipad" ? "ipad" : "mac";
}

/** 服务端发下来的权限清单。真正的拦截在服务端，这里只决定画不画那个入口。 */
function resolvePerms() {
  // iPad App 自己带的页面里没有清单：先用上次的，连上 Mac 再问（away.js）
  const raw = appHost() ? rememberedPerms() : document.documentElement.dataset.perms || "";
  return new Set(raw.split(" ").filter(Boolean));
}

function nativeApi() {
  return (window.pywebview && window.pywebview.api) || null;
}


/**
 * 给页面的那一头现在有没有回音：取一个很小的文件，等不到就算没有。平时是 Mac；iPad App 自己带的页面，文件在 App 里，
 * 总是有的，Mac 不在时有一部分载入不了也不说成找不到 Mac。
 */
async function macAnswers() {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 3000);
  try {
    return (await fetch("/inksync/version.js", { cache: "no-store", signal: abort.signal })).ok;
  } catch (err) {
    console.warn("macAnswers Mac 没有回音", err);
    return false;
  } finally {
    clearTimeout(timer);
  }
}

// 断线多久还没连上才提示（毫秒）：切一下后台、Mac 上重开应用这类一两秒就好的不打扰
const LOST_NOTICE_MS = 3000;
// 部分内容无法同步的提示显示多久（毫秒），这期间不再说第二次
const NOT_SYNCED_MS = 10000;
// Mac 写不进磁盘的原因（unsaved 消息），用户能做的事
const NOT_SAVED = { full: "请清理 Mac 的磁盘空间", error: "请检查存储目录所在的磁盘" };
const NOT_SYNCED = {
  denied: "在 Mac 上打开原来的白板后将自动重试",
  locked: "白板解除只读后将自动重试",
  deleted: "原来的白板已永久删除",
};
// 文档板上手指按住一页多久弹出页面菜单（毫秒），和白板库里长按卡片一样
const PAGE_HOLD_MS = 500;
class App extends InkPad {
  constructor() {
    const role = resolveRole();
    document.documentElement.dataset.role = role;
    super({
      role,
      // 每次打开页面都不一样：服务端一个 id 只留最新的那条连接，同一个浏览器的两个标签页不能共用
      clientId: `${deviceClientId()}-${uid(6)}`,
      // 白板应用的页面跟随 Mac 上的当前白板
      target: { space: "", follow: true },
      fingerDraw: loadFingerDraw(),
      shapeLines: loadShapeLines(),
      pictures: "/api/pictures/",
      stage: document.getElementById("stage"),
      base: document.getElementById("base"),
      live: document.getElementById("live"),
    });
    this.notSynced = new Set(); // 刚说过哪几种没同步上（sayNotSynced）
    if (new URLSearchParams(location.search).get("debug") === "1") this.perf.toggle(true);

    this.ui = new UI({
      role: this.role,
      native: !!nativeApi(),
      perms: resolvePerms(),
      actions: this.actions(),
    });
    this.tool = this.ui.tools.forPad();
    this.away = appHost() ? new Away(this) : null;
    if (appHost()) {
      appHost().changed = () => this.ui.pairChanged();
      appHost().pairedNow = () => {
        this.ui.closePanel();
        this.ui.message(`已与 ${pairState().mac || "Mac"} 配对`, "check");
      };
    }
    this.bindPad();
    // 套索：选区、拖动、菜单都在 lasso.js；上次停在套索上的话，这里接上它的输入
    this.lasso = build("lasso", ({ Lasso }) => new Lasso(this)) || NO_LASSO;
    // 文字：对角拖出文字框、打字，见 text-tool.js
    this.text = build("text", ({ TextTool }) => new TextTool(this)) || NO_TEXT;
    this.text.setEnabled(this.ui.tools.textOn);
    // 图片：放进来、选中一张之后挪动、裁剪，见 picture-tool.js（this.pictures 是 inksync 收图片文件的）
    this.pictureTool = build("pictures", ({ PictureTool }) => new PictureTool(this)) || NO_PICTURES;
    // 分组和锁定，见 groups.js
    this.groups = build("groups", ({ Groups }) => new Groups(this)) || NO_GROUPS;
    this.ui.tools.onChange((changed) => this.followTools(changed));
    if (this.lasso.missing) this.ui.tools.setBroken("lasso", this.ui.touchDevice ? "套索" : "选择工具");
    if (this.text.missing) this.ui.tools.setBroken("text", "文字工具");
    // Mac：指针指着的东西描一圈边（画在套索那一层里）
    if (!this.ui.touchDevice && !this.lasso.missing) {
      this.hover = build("hover", ({ MacHover }) => new MacHover(this, this.lasso, this.text));
    }
    this.followTools({ tool: true });
    this.input.setClaim(this.toolClaim());
    // 提交反馈、拷贝日志（ui-feedback.js）
    this.feedback = build("feedback", ({ Feedback }) => new Feedback(this)) || NO_FEEDBACK;

    this.uploadThumbSoon = debounce(() => {
      if (this.role === "mac") uploadThumb(this.state, this.state.id);
    }, 5000);

    this.bindKeys();
    this.bindDeviceViews();
    this.watchZoom();
    this.watchNativeInfo();
    this.start();
    this.sayBrokenParts();
    this.offerPairing();
  }

  /**
   * 用系统相机扫了配对的二维码：码只有白板 App 能用，这里给一个打开它的按钮。码马上从地址里去掉，
   * 不留在历史记录和分享出去的链接里。
   */
  offerPairing() {
    const found = /^#pair=([\w-]+)$/.exec(location.hash);
    if (!found) return;
    history.replaceState(history.state, "", location.pathname + location.search);
    if (!this.ui.picker || appHost()) return;
    const port = location.port || 80;
    const link = `whiteboard-shell://connect?host=${encodeURIComponent(location.hostname)}&port=${port}&pair=${found[1]}`;
    const run = () => {
      location.href = link;
    };
    this.ui.message("配对 Mac", "connect", Infinity, { action: { label: "在白板 App 中打开", run } });
  }

  /**
   * 有附属模块坏了：记进日志，界面上说一次缺了什么（parts.js）。只有一条日志：上报有条数上限，
   * 别让它们占满。之后再有坏的（对话框是用到时才建的）当场记。
   */
  sayBrokenParts() {
    const { keys, names, details } = brokenParts(this.ui.touchDevice ? "touch" : "bar");
    if (keys.length) {
      reportError("app.sayBrokenParts 附属模块坏了", {
        parts: keys.join(" "),
        errors: details.map((one) => one.message).join("；"),
        stack: details[0].stack,
      });
    }
    if (names.length) this.ui.message([`无法载入${names.join(", ")}`, "书写和同步不受影响"], "close", 8000);
    onBrokenPart((detail) => reportError("app.sayBrokenParts 附属模块坏了", detail));
  }

  /** 把手写板的事件接到界面上。 */
  bindPad() {
    const root = document.documentElement;
    this.on("status", (status) => this.showStatus(status));
    this.on("history", ({ undo, redo }) => {
      this.ui.setUndoEnabled(undo);
      this.ui.setRedoEnabled(redo);
    });
    this.on("meta", (meta) => {
      this.ui.setMeta(boardView(meta));
      // 换了白板：导出对话框是给上一块开的，关掉
      const dialog = this.ui.exportDialog;
      if (dialog && dialog.boardId !== this.state.id) dialog.close();
      if (this.pendingExport && this.pendingExport === this.state.id) {
        this.pendingExport = null;
        this.openExport();
      }
    });
    this.on("info", (info) => this.ui.setInfo(info));
    this.on("shell", (shell) => {
      root.dataset.shell = shell.active ? "active" : "inactive";
    });
    // 服务端升级了（例如 Mac 上装了新版本）：等手上没有进行中的书写，再重新载入页面
    // （App 自己带的页面重新载入还是这一份，由 App 更新，见 docs/ipad-shell.md 第 13 节）
    this.on("outdated", ({ server }) => {
      if (!this.away) this.reloadWhenIdle(server);
    });
    this.on("strokestart", () => {
      root.dataset.drawing = "1";
      this.ui.strokeStarted();
    });
    this.on("strokeend", () => {
      delete root.dataset.drawing;
    });
    this.on("interrupted", () => {
      this.ui.showNotice(
        "scribble",
        ["笔迹被随手写打断", "在 iPad 设置的 Apple Pencil 中关闭随手写"]
      );
    });
    this.on("locked", ({ locked, unlock }) => {
      root.toggleAttribute("data-locked", !!locked);
      if (locked) this.ui.showLocked(locked, unlock);
      else this.ui.hideLocked();
    });
    this.on("change", () => this.uploadThumbSoon());
    this.on("rejected", (rejected) => this.sayNotSynced(rejected));
    this.on("unsaved", ({ reason }) => this.sayNotSaved(reason));
  }

  /**
   * Mac 收下了、却写不进磁盘：这时退出 Mac 上的白板，写的就没了。提示一直留着，存上了自己收起；用户点掉的，
   * 存上之前不再出来。
   */
  sayNotSaved(reason) {
    if (this.notSaved) this.notSaved();
    this.notSaved = reason ? this.ui.message(["无法保存白板", NOT_SAVED[reason] || NOT_SAVED.error], "close", Infinity) : null;
  }

  /**
   * Mac 不收的内容还留在这台设备上：说一声。一次断线写了很多笔只说一次，再试还是不收时不再说。
   * 清空没有做成单独说：它不会自动重试，和「将自动重试」是两回事。
   */
  sayNotSynced({ board, op, reason, held, again }) {
    if (again) return;
    reportError("app.sayNotSynced Mac 没有收下", { board, op: op && op.op, reason, held });
    // 内容本身不合规定，再试也不会收：写的那一笔已经从屏幕上去掉了，要说一声
    const refused = reason === "invalid" && ["add", "restore", "update"].includes(op && op.op);
    // 清空不留着再试（会清掉别人后来写的），所以要说清楚那块白板上的内容还在
    const cleared = op && op.op === "clear" && board !== this.state.id;
    const kind = cleared ? "clear" : refused ? "refused" : "ink";
    if (!(held || cleared || refused) || this.notSynced.has(kind)) return;
    this.notSynced.add(kind);
    setTimeout(() => this.notSynced.delete(kind), NOT_SYNCED_MS);
    if (refused) {
      this.ui.message("部分内容无法保存", "info", NOT_SYNCED_MS);
      return;
    }
    const detail = cleared ? "原来的白板没有清空" : NOT_SYNCED[reason] || "重新连接后将自动重试";
    this.ui.message(["部分内容无法同步", detail], "info", NOT_SYNCED_MS);
  }

  /**
   * 连接状态写到界面上。每写一笔都有一小会儿在等回执（syncing），那时连接是好的，照样算连着；
   * 正在重连的不算。断了一阵还没连上就说一声，每次断线只说一次。
   */
  showStatus(status) {
    const connected = status === "online" || (status === "syncing" && this.net.joined);
    const shown = connected ? "online" : "offline";
    const changed = shown !== this.ui.netStatus;
    this.ui.setStatus(shown);
    this.feedback.setOnline(connected);
    if (this.away) this.away.setOnline(connected);
    if (changed && this.ui.panel && this.ui.panel.kind === "status") this.ui.refreshPanel();
    if (connected) {
      clearTimeout(this.lostTimer);
      this.lostTimer = 0;
      if (this.lostMessage) this.lostMessage();
      this.lostMessage = null;
    } else if (!this.lostTimer) {
      this.lostTimer = setTimeout(() => this.sayMacIsLost(["找不到 Mac", "重新连接后将自动同步"]), LOST_NOTICE_MS);
    }
  }

  sayMacIsLost(text = "找不到 Mac") {
    if (this.lostMessage) this.lostMessage();
    this.lostMessage = this.ui.message(text, "connect", 5000);
  }

  /** 要 Mac 来做的事（换白板、新建、删除）发给它；没连着就说出来，不让点了没有反应。 */
  askMac(msg) {
    if (this.net.send(msg)) {
      if (this.away) this.away.asks(msg);
      return true;
    }
    this.sayMacIsLost();
    this.net.connect();
    return false;
  }

  /** 导入好了：同步切换白板时服务端让大家一起换过去，关着时自己打开。 */
  openMade(board) {
    if (board && this.ui.together === false && board.id !== this.state.id) this.askMac({ t: "sel", board: board.id });
  }

  /** iPad App 离线时换过白板：Mac 换过来之前停在正写着的这块（away.js）。 */
  staysHere(msg) {
    return !!this.away && this.away.stays(msg);
  }

  /** 白板应用的扩展消息：白板列表（也随快照一起来）和权限。 */
  onMessage(msg) {
    super.onMessage(msg);
    if (msg.t === "boards" && msg.board && msg.board.id === this.state.id) {
      this.state.meta = msg.board;
      this.emit("meta", msg.board);
    }
    if (Array.isArray(msg.boards)) {
      this.ui.setBoards(msg.boards.map(boardView), this.state.id, msg.folders);
      this.ui.setTogether(msg.together);
    }
    if (msg.t === "feedback" || msg.t === "feedback-login") this.feedback.onMessage(msg);
    if (msg.t === "pairing") this.ui.pairingMessage(msg);
    if (msg.t === "perms") this.ui.setPerms(new Set(msg.perms || []));
    if (this.away) this.away.onMessage(msg);
    // 打开着白板的设备（自己也在里面）：init / sync 里带着一份，之后有变化单独发 devices
    if (Array.isArray(msg.devices)) {
      this.devices = msg.devices;
      if (this.text) this.text.onDevices();
      if (this.lasso) this.lasso.onDevices();
      this.ui.setDevices(msg.devices.filter((device) => device.id !== this.net.clientId));
    }
  }

  /**
   * 手里的工具、颜色、橡皮变了（tools-state.js）：推给手写板；选着套索或文字时白板上的单指输入交给它
   * （导出时调整页框优先）。手写板的 tool 只在这里写。
   */
  followTools(changed) {
    const { tools } = this.ui;
    if (changed.textOn) {
      this.text.setEnabled(tools.textOn);
      if (tools.textOn && this.text.missing) this.ui.message("无法使用文字工具", "close");
    }
    this.setTool(tools.forPad());
    const lasso = tools.current === "lasso";
    const text = tools.current === "text";
    if (lasso === this.lasso.active && text === this.text.active) return;
    if (lasso !== this.lasso.active) this.lasso.setActive(lasso);
    // Mac：在选择和文字之间换，选中的那个文字框还选着；从选择换成笔、橡皮就收起来
    const desk = !this.ui.touchDevice;
    if (text !== this.text.active) this.text.setActive(text, lasso && desk);
    else if (desk && !lasso) {
      this.text.finish();
      this.text.select(null);
    }
    if (desk && !lasso) this.pictureTool.select(null);
    if (!this.exportAdjusting) this.input.setClaim(this.toolClaim());
  }

  /**
   * 当前工具要接管的单指输入：套索、文字，或者没有（笔和橡皮由 input.js 自己处理）。选中着图片时先问它：手指拿着什么
   * 工具都能挪选中的图片。
   */
  toolClaim() {
    return this.pictureTool.claimOver(this.lasso.claim() || this.text.claim());
  }

  reloadWhenIdle(build) {
    try {
      if (sessionStorage.getItem("inksync.reloaded") === build) return; // 同一个版本只重新载入一次
    } catch (err) {
      // 忽略：sessionStorage 用不了时记不住重新载入过没有，干脆不自动重新载入，免得反复刷新
      return;
    }
    const attempt = async () => {
      // 重新载入要从 Mac 取页面：这时 Mac 又没了的话，开着的白板就换成一页打不开，什么都写不了
      if (this.input.draw || this.input.erase || !(await macAnswers())) {
        setTimeout(attempt, 1000);
        return;
      }
      this.persist();
      try {
        sessionStorage.setItem("inksync.reloaded", build);
      } catch (err) {
        return; // 忽略：同上，记不住就不自动重新载入
      }
      setTimeout(() => location.reload(), 300);
    };
    attempt();
  }

  bindKeys() {
    addEventListener("keydown", (event) => {
      // 上面开着东西（overlays.js）时快捷键都不收，已经有人处理过的也不收
      if (event.defaultPrevented || overlayOpen()) return;
      // 在输入框里打字时这些键归输入框：⌘Z 撤销的是打的字，⌘+ ⌘- 也不该缩放白板
      if (isTextField(event.target)) return;
      // ⌘G 分组，⇧⌘G 取消分组
      if (this.groups.onKey(event)) return;
      // 选中图片时：⌘X ⌘C ⌘D ⌫ Esc；裁剪时回车是完成、Esc 是取消
      if (this.pictureTool.onKey(event)) return;
      // 套索的选区在：⌘X ⌘C ⌘D ⌫ Esc 归它；拷贝过东西时 ⌘V 也归它
      if (this.lasso && this.lasso.onKey(event)) return;
      // 选中文字框时：⌫ 删除、回车改字、⌘B、⌘+ ⌘− 归它
      if (this.text && this.text.onKey(event)) return;
      const meta = event.metaKey || event.ctrlKey;
      // 单个字母切工具：P 钢笔、M 马克笔、H 荧光笔、E 橡皮擦、L 套索、T 文字（工具按钮右下角标着）
      if (!meta && !event.altKey && !event.shiftKey && !event.repeat) {
        const key = event.key.toUpperCase();
        // V 也是选择（Mac 顶栏上第一件工具，现在由套索担当），L 照旧
        const tool = Object.keys(TOOL_KEYS).find((name) => TOOL_KEYS[name] === key) || (key === "V" ? "lasso" : null);
        if (tool) {
          event.preventDefault();
          this.ui.tools.select(tool);
          return;
        }
      }
      if (meta && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) this.redo();
        else this.undo();
      } else if (meta && event.key.toLowerCase() === "y") {
        event.preventDefault();
        this.redo();
      } else if (this.zoomKey(event)) {
        event.preventDefault();
      }
    });
    addEventListener("pagehide", () => {
      if (this.role === "mac") uploadThumb(this.state, this.state.id);
    });
    this.on("suspend", () => this.text.flush());
    // ⌘V：系统剪贴板里的图片。在输入框、文字框里粘贴归它们自己
    const pasting = (event) => !event.defaultPrevented && !overlayOpen() && !isTextField(event.target) && !this.text.session;
    document.addEventListener("paste", (event) => {
      if (pasting(event)) this.pictureTool.onPaste(event);
    });
    // Safari 在不能打字的地方要这样答一声，才会给上面那个事件
    document.addEventListener("beforepaste", (event) => {
      if (pasting(event)) event.preventDefault();
    });
    if (this.role === "mac") this.bindDrop();
    this.bindPageMenu();
    // 文档白板右边的页码滑条（多于一页时才有）
    this.scrubber =
      build("scrubber", ({ PageScrubber }) => {
        const scrubber = new PageScrubber(this);
        scrubber.setEnabled(this.ui.scrubberOn);
        return scrubber;
      }) || NO_SCRUBBER;
    this.on("meta", () => this.scrubber.setBoard());
    this.on("view", () => this.scrubber.onView());
    addEventListener("resize", () => this.scrubber.place(), { passive: true });
    this.scrubber.setBoard();
  }

  // ------------------------------------------------------------ 文档板的页

  /**
   * 文档板上 (clientX, clientY) 那一页：``{ index, blank }``，不是文档板或不在任何一页附近
   * 时返回 null。落在页间空隙里的算最近的一页（和服务端的 doc_pages 同一条规则）。
   */
  docPageAt(clientX, clientY) {
    return this.docPageNear(this.toWorld(clientX, clientY));
  }

  /** 屏幕正中那一页（更多菜单里的在这一页后面插入空白页）。 */
  currentDocPage() {
    return this.docPageNear(this.viewCenter());
  }

  docPageNear(point) {
    const doc = this.state.meta && this.state.meta.data && this.state.meta.data.doc;
    if (!doc || !point) return null;
    const y = point[1]; // viewport.toWorld 给的是 [x, y]
    const sheets = this.state.layers.filter((layer) => layer.sheet);
    let best = null;
    let bestDistance = Infinity;
    sheets.forEach((layer, index) => {
      const top = layer.y;
      const bottom = layer.y + (layer.height || layer.width);
      const distance = y < top ? top - y : y > bottom ? y - bottom : 0;
      if (distance < bestDistance) {
        best = { index, blank: !layer.src };
        bestDistance = distance;
      }
    });
    return best;
  }

  /** 插入或删除空白页（服务端整块换掉白板，所有设备马上看到）。 */
  async changePages(action, page) {
    const failed = action === "delete" ? "无法删除空白页" : "无法插入空白页";
    try {
      const response = await fetch(`/api/board/${encodeURIComponent(this.state.id)}/pages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, page }),
      });
      if (!response.ok) {
        reportError("app.changePages 服务端没做成", { action, page, status: response.status, message: (await response.text()).slice(0, 200) });
        this.ui.message(failed, "close", 4000);
      }
    } catch (err) {
      reportError("app.changePages 请求失败", { action, page, message: String(err) });
      this.ui.message(failed, "close", 4000);
    }
  }

  /**
   * 文档板上一页的菜单：Mac 上右键，触摸设备上手指按住不动。手指书写打开时手指是在写字，
   * 不认长按，用更多菜单里的那一项。
   */
  bindPageMenu() {
    // 菜单开在手指底下：有的浏览器长按松手后还会补一下 click，它会落在菜单项上，不吞掉就等于替用户选了一项
    const swallowAfterLift = (pointerId) => {
      const lifted = (event) => {
        if (event.pointerId !== pointerId) return;
        removeEventListener("pointerup", lifted, true);
        removeEventListener("pointercancel", lifted, true);
        swallowLiftClick();
      };
      addEventListener("pointerup", lifted, true);
      addEventListener("pointercancel", lifted, true);
    };
    const open = (clientX, clientY) => {
      const at = { x: clientX, y: clientY };
      // Mac 的选择工具：右键先选中指着的东西
      this.lasso.aim(clientX, clientY);
      // 套索：落在选区里是选区的菜单（剪切、拷贝、复制、删除）；拷贝过东西时别处多一项粘贴
      const lasso = this.lasso.contextItems(clientX, clientY);
      if (this.pictureTool.crop) return true; // 正在裁剪：没有菜单
      // 这里有锁定的东西：不管哪种菜单，最后都有解锁
      const unlock = this.groups.unlockItems(clientX, clientY);
      const also = unlock.length ? ["-", ...unlock] : [];
      if (lasso && this.lasso.hits(clientX, clientY, "mouse")) {
        this.ui.contextMenu([...lasso, ...also], at, "套索");
        return true;
      }
      const group = this.groups.contextItems(clientX, clientY);
      if (group) {
        this.ui.contextMenu([...group, ...also], at, "组");
        return true;
      }
      // 文字框：编辑、剪切、拷贝、复制、删除。Mac 上右键，触摸设备上长按；文档板上排在页面菜单前面
      const text = this.text ? this.text.contextItems(clientX, clientY) : null;
      if (text) {
        this.ui.contextMenu([...text, ...also], at, "文字");
        return true;
      }
      // 触摸设备上没有 ⌘V、不能拖文件：菜单里有粘贴、插入图片…，它的粘贴也贴页面里拷的
      const touch = this.ui.touchDevice;
      const place = touch ? this.pictureTool.placeItems(clientX, clientY) : [];
      const paste = place.length ? place : lasso || [];
      const picture = this.pictureTool.contextItems(clientX, clientY);
      if (picture) {
        this.ui.contextMenu([...picture, ...also, ...(paste.length ? ["-", ...paste] : [])], at, "图片");
        return true;
      }
      const both = unlock.length && paste.length ? [...unlock, "-", ...paste] : [...unlock, ...paste];
      const extra = both.length ? both : null;
      const page = this.ui.may("manage") && !this.locked ? this.docPageAt(clientX, clientY) : null;
      if (page) {
        this.ui.pageMenu(page, at, (action) => this.changePages(action, page.index), extra);
        return true;
      }
      if (!extra) return false;
      this.ui.contextMenu(extra, at, touch ? "白板" : "套索");
      return true;
    };
    this.input.stage.addEventListener("contextmenu", (event) => {
      if (open(event.clientX, event.clientY)) event.preventDefault();
    });
    let hold = null;
    const cancel = () => {
      if (hold) clearTimeout(hold.timer);
      hold = null;
    };
    addEventListener(
      "pointerdown",
      (event) => {
        // 真手指落在 #stage 里面的画布上（#base、#live），不是 #stage 本身：以前只认 #stage，
        // 真机上长按从来不弹
        if (event.pointerType !== "touch" || this.input.fingerDraw || !this.input.stage.contains(event.target)) return;
        // 手指按在套索的选区里是要拖它，按住不动也不弹页面菜单
        if (this.lasso.hits(event.clientX, event.clientY, "touch")) return;
        // 选中的图片也一样；裁剪时到处都是在裁剪
        if (this.pictureTool.hits(event.clientX, event.clientY, "touch")) return;
        if (hold) {
          cancel(); // 第二根手指：是捏合缩放，不是长按
          return;
        }
        const { clientX, clientY, pointerId } = event;
        hold = { pointerId, x: clientX, y: clientY, timer: setTimeout(() => {
          hold = null;
          if (open(clientX, clientY)) swallowAfterLift(pointerId);
        }, PAGE_HOLD_MS) };
      },
      true
    );
    addEventListener(
      "pointermove",
      (event) => {
        if (hold && event.pointerId === hold.pointerId && Math.hypot(event.clientX - hold.x, event.clientY - hold.y) > 10) cancel();
      },
      true
    );
    for (const type of ["pointerup", "pointercancel"]) {
      addEventListener(type, (event) => {
        if (hold && event.pointerId === hold.pointerId) cancel();
      }, true);
    }
  }

  /**
   * 显示或收起尺子。第一次打开时才建：Mac 和别的设备没有尺子按钮，永远走不到这里。
   * 尺子只在本机，不同步，也不记住（重新载入页面就收起）。没能显示时说一句，返回 false。
   */
  showRuler(shown) {
    if (!this.ruler) {
      if (!shown) return true;
      const ruler = new Ruler();
      this.rulerView = build("ruler", ({ RulerView }) => new RulerView(this.input.stage, ruler));
      if (!this.rulerView) {
        this.ui.message("无法显示尺子", "close");
        return false;
      }
      this.ruler = ruler;
      this.input.setRuler(ruler);
    }
    this.ruler.show(shown);
    return true;
  }

  /**
   * 缩放按钮中间的百分比。视口在很多地方会变（滚轮、触控板捏合、手势、换白板、
   * 回到内容），没有统一的事件，所以在这些输入之后各量一次，比每帧轮询省。
   */
  watchZoom() {
    const later = () => requestAnimationFrame(() => this.syncZoom());
    for (const type of ["wheel", "pointerup", "gestureend", "resize"]) addEventListener(type, later, { passive: true });
    this.on("meta", later);
    this.on("view", later); // 跳到别的设备那里之类，不经过手势的缩放
    later();
  }

  // ------------------------------------------------------------ 别的设备在看哪里

  /** 停下平移、缩放之后、换了白板、重新连上、开关白板库时，把自己在看的地方报给 Mac。 */
  bindDeviceViews() {
    this.devices = [];
    this.deviceName = this.nameDevice();
    this.reportViewSoon = debounce(() => this.reportView(), VIEW_REPORT_MS);
    this.on("view", this.reportViewSoon);
    this.on("meta", this.reportViewSoon);
    this.on("meta", () => this.finishPendingJump());
    // 开始、结束编辑文字框马上报，别的设备尽快知道这个框有人在改
    // 编辑期间隔一会儿再报一次，让 Mac 知道这台设备还在；停了（断网、睡着了）Mac 就放开这个框
    this.on("textediting", ({ id }) => {
      clearInterval(this.editReport);
      if (id) {
        this.editReport = setInterval(() => {
          this.viewSent = null;
          this.reportView();
        }, EDIT_REPORT_MS);
      }
      this.reportView();
    });
    // iPad 外壳：只在编辑文字框时打开随手写，平时写字左下角不冒出随手写的「字」（用户 2026-12-17）
    this.on("textediting", ({ id }) => shellCommand(id ? "scribbleOn" : "scribbleOff"));
    shellCommand("scribbleOff");
    this.on("status", (status) => {
      if (status !== "online") return;
      this.viewSent = null; // 新的连接：Mac 那边还不知道这台设备在哪
      this.reportViewSoon();
    });
    // 从后台回来（浏览器切回这个标签页、iPad 回到前台）：再报一次，免得 Mac 那边的是旧的
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState !== "visible") return;
      this.viewSent = null;
      this.reportViewSoon();
    });
  }

  nameDevice() {
    return deviceName({ native: !!nativeApi(), role: this.role, ua: navigator.userAgent });
  }

  reportView() {
    if (!this.net) return;
    if (!this.renderer.viewW) {
      // 画布还没量出大小（窗口还没摆出来）：量好了再报，不然 Mac 那边一直显示「没有打开白板」
      if (!this.viewRetry) {
        this.viewRetry = true;
        addEventListener("resize", () => ((this.viewRetry = false), this.reportViewSoon()), { once: true });
        requestAnimationFrame(() => ((this.viewRetry = false), this.reportViewSoon()));
      }
      return;
    }
    const id = this.state.id;
    const rect = this.viewport.visibleRect(this.renderer.viewW, this.renderer.viewH);
    const view = this.ui.gallery || !id ? null : { board: id, ...rect };
    // 正在编辑的文字框：别的设备上这个框暂时不能改
    const editing = view && this.text ? this.text.editingId() : null;
    const key = JSON.stringify([view, editing]);
    if (key === this.viewSent) return;
    if (this.net.send({ t: "view", name: this.deviceName, view, editing })) this.viewSent = key;
    else setTimeout(this.reportViewSoon, 1000); // 没发出去（连接正在重连）：过一会儿再报
  }

  // ------------------------------------------------------------ 摆视野时让出顶栏

  /** Mac 的顶栏盖住画布顶上多高（屏幕像素）。触摸设备没有顶栏，是 0。 */
  barHeight() {
    const bar = document.getElementById("topbar");
    return bar ? bar.offsetHeight : 0;
  }

  /**
   * 打开一块白板时视野摆在哪。inksync 只知道画布有多大，不知道顶上盖着顶栏，所以摆好之后在这里让出来
   * （docs/backlog/033-silent-data-loss.md 的 C10）。这台设备上看过的回到上次的地方，不动。
   */
  restoreView(boardId) {
    super.restoreView(boardId);
    if (this.views.get(boardId)) return;
    if (this.state.limits || this.state.layers.length) this.viewport.y += this.barHeight(); // 停在页首
    else if (this.role !== "ipad") this.fitBelowBar(contentBounds(this.state));
  }

  /** 回到内容。 */
  fit(options = {}) {
    super.fit(options);
    const limits = this.state.limits;
    if (!limits) this.fitBelowBar(contentBounds(this.state));
    else if (limits.y1 !== undefined) this.fitBelowBar(limits); // 整份文档放进来
    else {
      this.viewport.y += this.barHeight(); // 停在页首
      this.clampView();
    }
  }

  /** 把一块地方整个放进顶栏下面那一截画布里。 */
  fitBelowBar(bounds) {
    const bar = this.barHeight();
    if (!bar || !bounds) return;
    this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH - bar);
    this.viewport.y += bar;
  }

  /**
   * 跳到另一台设备正在看的地方：它看到的整块都放进自己的屏幕（Mac 上是顶栏下面那一截），居中。它在看别的白板时先打开那块，
   * 到了再跳；开着白板库（例如在设置里点的）时先关掉白板库。用户 2026-12-17：在设置里点「前往」没反应、
   * 浏览器在看别的白板时只显示「没有在看」，跳不过去。
   */
  jumpToDevice(id) {
    const device = this.devices.find((one) => one.id === id);
    const view = device && device.view;
    if (!view) return false;
    if (view.board !== this.state.id) {
      this.pendingJump = id;
      this.ui.openBoard(view.board);
      return true;
    }
    const go = () => {
      this.jumpQueued = false;
      const latest = (this.devices.find((one) => one.id === id) || device).view || view;
      if (latest.board !== this.state.id) return;
      const bar = this.barHeight();
      const target = viewForRect(latest, this.renderer.viewW, this.renderer.viewH - bar, MIN_SCALE, MAX_SCALE);
      this.animateView({ ...target, y: target.y + bar });
    };
    if (!this.ui.gallery && !this.justArrived) {
      go();
      return true;
    }
    // 白板库刚关上、白板刚打开时画布可能还没量好大小：等下一帧再算
    if (this.ui.gallery) this.ui.closeGallery();
    this.justArrived = false;
    this.jumpQueued = true;
    requestAnimationFrame(go);
    return true;
  }

  /** 为「前往」打开的白板到了：接着跳到那台设备在看的地方。 */
  finishPendingJump() {
    const id = this.pendingJump;
    if (!id) return;
    const device = this.devices.find((one) => one.id === id);
    if (!device || !device.view || device.view.board !== this.state.id) return;
    this.pendingJump = null;
    this.justArrived = true;
    this.jumpToDevice(id);
  }

  actualSize() {
    this.zoom(1 / (this.viewport.scale || 1));
    this.syncZoom();
  }

  syncZoom() {
    if (this.viewport) this.ui.setZoom(this.viewport.scale || 1);
  }

  /** 版本号这类只有本地进程知道的信息，取回来给设置界面用。 */
  async refreshNativeInfo() {
    const api = nativeApi();
    if (!api || !api.info) return;
    this.joinWindow();
    try {
      const native = await api.info();
      this.ui.setInfo({ ...(this.ui.info || {}), ...native });
      this.ui.refreshSettings();
    } catch (err) {
      // 取不到就不显示版本号
      reportError("app.refreshNativeInfo 取不到本地信息", { message: String(err) });
    }
  }

  /**
   * 原来是 Mac 应用的窗口。pywebview 给接口的时候界面可能已经建好了，建的时候只能当成
   * 电脑上的浏览器：接口到了再认一次，不然顶栏没有「连接其他设备」，设置里没有权限和存储位置。
   */
  joinWindow() {
    if (this.ui.native) return;
    this.ui.setNative();
    this.deviceName = this.nameDevice();
    this.viewSent = null;
    this.reportViewSoon();
  }

  /** 版本号等本地信息：pywebview 的接口注入得比页面脚本晚，到了再取一次。 */
  watchNativeInfo() {
    addEventListener("pywebviewready", () => this.refreshNativeInfo());
    setTimeout(() => this.refreshNativeInfo(), 1200);
  }

  /**
   * 把文件拖进窗口：图片拖到白板上就放在那一页上（picture-tool.js）；PDF，和拖到白板库里的，每个文件新建一块
   * 文档板。拖着经过时界面上盖一层提示（ui-boards.js 的 showDrop），白板库开着时可以直接放到边栏的文件夹上。
   */
  bindDrop() {
    const accept = (event) => {
      const items = event.dataTransfer && event.dataTransfer.types;
      return items && [...items].includes("Files");
    };
    addEventListener("dragover", (event) => {
      if (!accept(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = "copy";
      const dragged = [...(event.dataTransfer.items || [])];
      // 没有类型的：这时还看不到文件名。PDF 总有类型，没有的是 HEIC，和放下时一样算图片
      const images = dragged.length > 0 && dragged.every((item) => !item.type || item.type.startsWith("image/"));
      this.ui.showDrop(event, images && this.takesPictures());
    });
    addEventListener("dragleave", (event) => {
      if (event.relatedTarget === null) this.ui.showDrop(null);
    });
    addEventListener("drop", (event) => {
      if (!accept(event)) return;
      event.preventDefault();
      this.ui.showDrop(null);
      const files = [...((event.dataTransfer && event.dataTransfer.files) || [])];
      const placed = this.takesPictures() ? files.filter(this.pictureTool.accepts) : [];
      const rest = files.filter((file) => !placed.includes(file));
      if (placed.length) this.pictureTool.place(placed, this.toWorld(event.clientX, event.clientY));
      if (rest.length) this.importDocs(rest, this.ui.dropFolder(this.state.id, event));
    });
  }

  /** 拖进来的图片是放到这一页上，还是新建白板：上面开着白板库、面板、对话框，白板不能写的时候是新建。 */
  takesPictures() {
    return !this.ui.gallery && !overlayOpen() && !this.pictureTool.missing && this.pictureTool.canEdit();
  }

  /** 一个一个上传；服务端每建好一块就广播切换，最后停在最后那一块上。 */
  async importDocs(files, folder = "") {
    if (this.importing) return;
    this.importing = true;
    try {
      await uploadThumb(this.state, this.state.id);
      for (const file of files) {
        const pdf = /\.pdf$/i.test(file.name) || file.type === "application/pdf";
        await (pdf ? this.importPdf(file, folder) : this.importDoc(file, folder));
      }
    } finally {
      this.importing = false;
    }
  }

  /**
   * 导入一份 PDF：先暂存，多于一页就弹出导入对话框选页（ui-import.js），选好了再建板。
   * 只有一页的 PDF 直接建板。图片和旧的路子一样直接上传（importDoc）。
   */
  async importPdf(file, folder = "") {
    const notice = this.ui.message(`正在导入 ${file.name}…`, "doc", 60000);
    let staged = null;
    try {
      const response = await postFile(`/api/doc/stage?name=${encodeURIComponent(file.name)}`, file);
      if (!response.ok) {
        const text = (await response.text()) || `${response.status}`;
        reportError("app.importPdf 暂存不了", { name: file.name, status: response.status, message: text.slice(0, 200) });
      } else {
        staged = await response.json();
      }
    } catch (err) {
      reportError("app.importPdf 上传失败", { name: file.name, size: file.size, message: String(err) });
    }
    if (!staged) {
      notice.update(`无法打开 ${file.name}`, "close", 6000);
      return;
    }
    await this.importStaged(staged, folder, notice);
  }

  /**
   * 暂存好的原件：多于一页弹出导入对话框，选好了建板；取消就删掉暂存。Mac 上从访达用
   * 打开方式交过来的 PDF 也走这里（app.py 的 FileOpener 在服务端暂存后调用）。
   */
  async importStaged(staged, folder = "", notice = () => {}) {
    const name = staged.name;
    let choice = { pages: [0], blanks: false };
    if (staged.pages.length > 1) {
      notice();
      const dialog = build("import", ({ ImportDialog }) => new ImportDialog(this.ui, staged));
      if (!dialog) this.ui.message(`无法打开 ${name}`, "close", 6000);
      choice = dialog && (await dialog.open());
      if (!choice) {
        fetch(`/api/doc/stage/${encodeURIComponent(staged.stage)}`, { method: "DELETE" }).catch((err) =>
          reportError("app.importStaged 取消时没能删掉暂存", { message: String(err) })
        );
        return;
      }
    }
    try {
      const response = await fetch(`/api/doc/stage/${encodeURIComponent(staged.stage)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...choice, folder }),
      });
      if (!response.ok) {
        reportError("app.importStaged 建板没做成", { name, status: response.status, message: (await response.text()).slice(0, 200) });
        this.ui.message(`无法打开 ${name}`, "close", 6000);
        return;
      }
      this.openMade((await response.json()).board);
    } catch (err) {
      reportError("app.importStaged 建板请求失败", { name, message: String(err) });
      this.ui.message(`无法打开 ${name}`, "close", 6000);
      return;
    }
    notice();
    if (staged.total > staged.pages.length) {
      this.ui.message([`只能选择前 ${staged.pages.length} 页`, "将 PDF 拆分后分别导入"], "info", 10000);
    }
  }

  /** 上传一份 PDF / 图片，由服务端建板。 */
  async importDoc(file, folder = "") {
    // 一个文件只有一条消息：进行中的那条，出错时原地换成打不开，成功就收起
    const done = this.ui.message(`正在导入 ${file.name}…`, "doc", 60000);
    let failed = false;
    let partial = 0;
    try {
      const query = `name=${encodeURIComponent(file.name)}&folder=${encodeURIComponent(folder)}`;
      const response = await postFile(`/api/doc?${query}`, file);
      if (response.ok) {
        // 超过页数上限的 PDF 只导入前面的页：回复里 total 是原件一共的页数
        const body = await response.json();
        const imported = body.board?.data?.doc?.pages?.length || 0;
        if (body.total > imported) partial = imported;
        this.openMade(body.board);
      } else {
        const text = (await response.text()) || `${response.status}`;
        reportError("app.importDoc 打不开文件", { name: file.name, status: response.status, message: text.slice(0, 200) });
        failed = true;
      }
    } catch (err) {
      reportError("app.importDoc 上传文件失败", { name: file.name, size: file.size, message: String(err) });
      failed = true;
    }
    if (failed) done.update(`无法打开 ${file.name}`, "close", 6000);
    else if (partial) done.update([`只导入了前 ${partial} 页`, "将 PDF 拆分后分别导入"], "info", 10000);
    else done();
  }

  /** 导出：打开导出对话框（分页、选页、格式都在里面，见 ui-export.js）。 */
  openExport() {
    if (!this.state.id) return;
    this.pictureTool.finishCrop(); // 导出的是服务端存的：屏幕上裁成什么样就是什么样
    if (this.ui.exportDialog) this.ui.exportDialog.close();
    const dialog = build("export", ({ ExportDialog }) => new ExportDialog(this));
    if (!dialog) {
      this.ui.message("无法导出", "close");
      return;
    }
    this.ui.exportDialog = dialog;
    dialog.open();
  }

  // 导出对话框要用的几样东西：本地接口、视口中心、屏幕坐标换白板坐标

  native() {
    return nativeApi();
  }

  /** 提交反馈的窗口。「帮助」菜单（whiteboard/app.py）、白板库的设置和触摸设备的「更多」都从这里打开。 */
  openFeedback() {
    if (this.feedback.missing) this.ui.message("无法提交反馈", "close");
    else this.feedback.open();
  }

  copyLog() {
    if (this.feedback.missing) this.ui.message("无法拷贝日志", "close");
    else this.feedback.copyLog();
  }

  /** 「帮助」菜单里的那一项由应用自己拷贝，也到这里来说。 */
  sayCopied(copied) {
    if (copied) this.ui.message("已拷贝最近的日志", "tabler-check", 4000);
    else this.ui.message("无法拷贝日志", "close");
  }

  viewSize() {
    return [this.renderer.viewW, this.renderer.viewH];
  }

  viewCenter() {
    return this.viewport.toWorld(this.renderer.viewW / 2, this.renderer.viewH / 2);
  }

  toWorld(clientX, clientY) {
    const rect = this.input.stage.getBoundingClientRect();
    return this.viewport.toWorld(clientX - rect.left, clientY - rect.top);
  }

  /** 调整页框：先把全部页框放进视口（上面留出按钮条），返回原来的视口，结束时 restoreExportView。 */
  showExportArea(bounds) {
    const saved = { scale: this.viewport.scale, x: this.viewport.x, y: this.viewport.y };
    // 上面有按钮条（Mac 上还有顶栏），四周多留一些，页框不会钻到它们底下
    this.viewport.fit(bounds, this.renderer.viewW, this.renderer.viewH, 80 + this.barHeight());
    this.clampView();
    this.renderer.requestFull();
    return saved;
  }

  restoreExportView(saved) {
    Object.assign(this.viewport, saved);
    this.clampView();
    this.renderer.requestFull();
  }

  /**
   * 调整页框时不落笔（input.js 对只读的处理）。``claim`` 是调整视图接管单指拖动的
   * 处理器（InputController.setClaim）：在白板上单指拖动拖出页框，两指和滚轮照旧平移缩放。
   */
  setExportAdjusting(on, claim = null) {
    this.exportAdjusting = !!on;
    this.ui.root.toggleAttribute("data-adjusting", this.exportAdjusting);
    if (this.exportAdjusting) {
      this.lasso.cancelDrag();
      this.lasso.clear();
      this.pictureTool.select(null);
      this.text.cancelDrag();
      this.text.finish();
      this.text.select(null);
    }
    this.input.setClaim(this.exportAdjusting ? claim : this.toolClaim());
    this.updateReadOnly();
  }

  updateReadOnly() {
    super.updateReadOnly();
    if (this.exportAdjusting) this.input.readOnly = true;
  }


  /** ⌘+ ⌘− ⌘0：是就缩放，返回 true。调整页框时也用（ui-export.js）。 */
  zoomKey(event) {
    if (!event.metaKey && !event.ctrlKey) return false;
    if (event.key === "0" || event.key === ")") {
      this.actualSize(); // 和缩放菜单里「实际大小 ⌘0」一样
      return true;
    }
    const factor = { "=": 1.25, "+": 1.25, "-": 0.8 }[event.key];
    if (!factor) return false;
    this.zoom(factor);
    this.syncZoom();
    return true;
  }

  /** 只读查看某个应用空间里的一块白板：浮层里放一块只读的手写板，关掉就断开。 */
  async viewAppBoard(space, board) {
    this.ui.closeGallery();
    let createInkPad;
    try {
      ({ createInkPad } = await import("/inksync/inkpad.js"));
    } catch (err) {
      reportError("app.viewAppBoard 取不到只读手写板", { message: String(err) });
      this.ui.message("无法打开这块白板", "close");
      return;
    }
    const close = () => {
      this.appViewer = null;
      pad.destroy();
      uncover();
      overlay.remove();
    };
    const title = document.createElement("span");
    title.className = "app-viewer-title";
    title.textContent = `${space} · ${board.name || board.id} · 只读`;
    const shut = document.createElement("button");
    shut.className = "icon-btn";
    shut.title = "关闭";
    shut.textContent = "×";
    shut.addEventListener("click", () => close());
    const head = document.createElement("div");
    head.className = "app-viewer-head";
    head.append(title, shut);
    const body = document.createElement("div");
    body.className = "app-viewer-body";
    const overlay = document.createElement("div");
    overlay.className = "app-viewer";
    overlay.append(head, body);
    document.body.append(overlay);
    const uncover = openOverlay({
      kind: "viewer",
      node: overlay,
      onEscape: close,
      through: (event) => event.code === "Space", // 按住空格拖动里面那块板
    });
    const pad = createInkPad(body, { space, board: board.id, readonly: true, role: this.role });
    pad.on("error", ({ reason }) => {
      reportError("app.viewAppBoard 打不开应用的白板", { space, board: board.id, reason: String(reason) });
      title.textContent = "无法打开这块白板";
    });
    this.appViewer = { pad, close };
  }

  actionsOpenUrl(url) {
    const api = nativeApi();
    if (api && api.open_external) api.open_external(url);
    else window.open(url, "_blank");
  }

  // ------------------------------------------------------------ 界面动作

  actions() {
    return {
      isNative: () => !!nativeApi(),
      devicePlace: (device) =>
        devicePlace(
          device,
          this.state.id,
          (point) => this.docPageNear(point),
          (id) => ((this.ui.boards || []).find((board) => board.id === id) || {}).name || ""
        ),
      onJumpToDevice: (id) => this.jumpToDevice(id),
      onLibraryChange: () => this.reportViewSoon && this.reportViewSoon(),
      onToggleDebug: () => {
        this.perf.toggle();
        // 录制和卡顿诊断同一个开关：iPad 是 Web Clip 打开的，没有地址栏
        this.recorderPanel?.toggle(this.perf.enabled);
      },
      onFingerDraw: (enabled) => {
        this.input.setFingerDraw(enabled);
        if (enabled) this.pictureTool.select(null); // 手指归写字了，选着也挪不了
        saveFingerDraw(enabled);
      },
      onScrubber: (enabled) => {
        saveScrubber(enabled);
        this.scrubber.setEnabled(enabled);
        if (enabled && this.scrubber.missing) this.ui.message("无法显示页码滑条", "close");
      },
      onShapeLines: (enabled) => {
        this.input.setShapeLines(enabled);
        saveShapeLines(enabled);
      },
      onRuler: (shown) => this.showRuler(shown),
      // 正在裁剪时撤销是不裁了
      onUndo: () => this.pictureTool.cancelCrop() || this.undo(),
      // Mac 选项条上「已选几项」旁边的复制、删除
      onDuplicate: () => this.lasso.run("duplicate"),
      onRemove: () => this.lasso.run("delete"),
      onPicture: (action) => this.pictureTool.act(action),
      onGroup: (action) => this.groups.act(action),
      onRedo: () => this.redo(),
      onClear: () => {
        this.pictureTool.finishCrop();
        this.clearBoard();
      },
      onZoom: (factor) => {
        this.zoom(factor);
        this.syncZoom();
      },
      onReconnect: () => this.net.connect(true),
      shellVersion: () => (this.shell && this.shell.version) || "",
      onZoomReset: () => this.actualSize(),
      onFit: () => {
        this.fit();
        this.syncZoom();
      },
      onInsertBlankHere: () => {
        const page = this.currentDocPage();
        if (page) this.changePages("insert-after", page.index);
      },
      // App 里 Mac 不在时不用等封面传不出去才打开白板库
      onBoardsOpen: () => (this.away && !this.net.joined ? null : uploadThumb(this.state, this.state.id)),
      onSelectBoard: async (boardId) => {
        if (boardId === this.state.id) return;
        if (!this.net.online) {
          if (!(this.away && (await this.away.open(boardId)))) this.askMac({ t: "sel", board: boardId });
          return;
        }
        // 图趁现在画（白板一换就画不了这块了），传等 sel 发出去之后再传，不拦着切换
        const sendThumb = await prepareThumb(this.state, this.state.id);
        this.askMac({ t: "sel", board: boardId });
        if (sendThumb) sendThumb();
      },
      onTogether: (on) => this.askMac({ t: "together", on }),
      onNewBoard: async (kind, folder = "") => {
        if (this.net.online) await uploadThumb(this.state, this.state.id);
        this.askMac({ t: "newboard", kind, folder });
      },
      // 删除是移进回收站；回收站里的再删才是永久删除（purge）
      onDeleteBoard: (boardId) => this.askMac({ t: "delboard", board: boardId }),
      onRestoreBoard: (boardId) => this.askMac({ t: "restore", board: boardId }),
      onPurgeBoard: (boardId) => this.askMac({ t: "purge", board: boardId }),
      onEmptyTrash: () => this.askMac({ t: "emptytrash" }),
      onDuplicateBoard: (boardId) => this.askMac({ t: "duplicate", board: boardId }),
      onExportBoard: async (boardId) => {
        if (boardId === this.state.id) {
          this.openExport();
          return;
        }
        // 导出别的白板：先切过去，切换到了再开导出（见 bindPad 里的 meta）
        if (this.net.online) await uploadThumb(this.state, this.state.id);
        this.pendingExport = boardId;
        if (!this.askMac({ t: "sel", board: boardId })) this.pendingExport = null;
      },
      onRenameBoard: (boardId, name) => this.askMac({ t: "rename", board: boardId, name }),
      onMoveBoard: (boardId, folder) => this.askMac({ t: "folder", board: boardId, folder }),
      onReorderBoards: (ids) => this.askMac({ t: "order", ids }),
      onNewFolder: (name) => this.askMac({ t: "newfolder", name }),
      onDeleteFolder: (name) => this.askMac({ t: "delfolder", name }),
      onRenameFolder: (name, to) => this.askMac({ t: "renamefolder", name, to }),
      onRemotePermission: async (name, enabled) => {
        const api = nativeApi();
        if (!api || !api.set_remote_permission) return null;
        const granted = await api.set_remote_permission(name, enabled);
        await this.refreshNativeInfo();
        return granted;
      },
      onMeta: (patch) => {
        // 设置面板给的是背景样式的名字；元数据里的背景是 {pattern, paper}
        if (typeof patch.background === "string") {
          const current = (this.state.meta && this.state.meta.background) || {};
          patch = { ...patch, background: { ...(typeof current === "object" ? current : {}), pattern: patch.background } };
        }
        this.setMeta(patch);
      },
      onNewDoc: (files, folder) => this.importDocs([].concat(files), folder),
      onViewAppBoard: (space, board) => this.viewAppBoard(space, board),
      onExport: () => this.openExport(),
      onFeedback: () => this.openFeedback(),
      onCopyLog: () => this.copyLog(),
      // 拷贝日志的按钮跟着连接变灰、变回来
      followCopy: (button) => this.feedback.followCopy(button),
      // 白板库设置里「反馈」一组的内容，模块没载入时是 null
      feedbackRows: () => (this.feedback.missing ? null : this.feedback.settingsRows()),
      onProfile: async () => {
        const api = nativeApi();
        if (api && api.save_profile) {
          const path = await api.save_profile();
          if (path) this.ui.toast("check");
        } else {
          location.href = "/profile.mobileconfig";
        }
      },
      onChooseDir: async () => {
        const api = nativeApi();
        if (!api || !api.choose_data_dir) return null;
        return api.choose_data_dir();
      },
      onIpadHome: async (name) => {
        const api = nativeApi();
        if (!api || !api.set_ipad_home) return null;
        return api.set_ipad_home(name);
      },
      onZoomWindow: () => {
        const api = nativeApi();
        if (api && api.zoom_window) api.zoom_window();
      },
      onOpenDir: () => {
        const api = nativeApi();
        if (api && api.open_data_dir) api.open_data_dir();
      },
      onOpenUrl: (url) => {
        const api = nativeApi();
        if (api && api.open_external) api.open_external(url);
        else window.open(url, "_blank");
      },
    };
  }
}

// 附属模块有取不到的就重新载入一次页面，还是这样再缺着它打开：Wi-Fi 抖一下丢了一个文件，重来就好了
const RELOADED_KEY = "whiteboard.parts.reloaded";

/** 重新载入过没有；没有就记下来并重新载入，返回 true。 */
function reloadOnce() {
  try {
    if (sessionStorage.getItem(RELOADED_KEY)) return false;
    sessionStorage.setItem(RELOADED_KEY, "1");
  } catch (err) {
    console.warn("app.reloadOnce 用不了 sessionStorage，不重新载入", err);
    return false;
  }
  location.reload();
  return true;
}

function forgetReload() {
  try {
    sessionStorage.removeItem(RELOADED_KEY);
  } catch (err) {
    // 忽略：sessionStorage 用不了时本来就没有记
  }
}

/** 附属模块都有了结果再建界面。index.html 里看着载入的那段把这段时间也算在内。 */
async function start() {
  const boot = window.whiteboardBoot;
  boot.waiting = true;
  if (!(await partsSettled)) forgetReload();
  else if (!(await macAnswers())) {
    // 不是模块坏了，是 Mac 在这中间没了：和核心的文件取不到一样处理
    boot.failed();
    return;
  } else if (reloadOnce()) return;
  boot.waiting = false;

  installParts();
  const app = new App();
  window.whiteboard = app;
  // 输入录制：平时只是挂着不花钱，诊断面板打开时（连点状态圆点三下，或者地址后面
  // 加 ?debug=1）才画出那个开始 / 停止的小面板。
  // 真笔才触发得了的问题（压感、倾角、同一个位置投两遍）靠它带回开发机。
  build("recorder", ({ Recorder, mountRecorderPanel }) => {
    app.recorder = new Recorder(app);
    app.recorder.attach(app.input.stage);
    app.recorderPanel = mountRecorderPanel(app.recorder);
    app.recorderPanel.toggle(app.perf.enabled);
  });
  // 切笔画的几何是纯函数，挂出来给端到端测试直接调
  Object.assign(app, {
    splitStroke,
    strokePaths,
    maskSize,
    simplifyMask,
    Renderer,
    strokeHit,
    strokeBBox,
    strokeRadius,
    strokeOutline,
    pressureForFactor,
    penAltitude,
  });
}

start();
