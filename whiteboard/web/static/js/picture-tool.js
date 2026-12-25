// 图片（docs/backlog/035-paste-image.md）：放进来，选中一张之后挪动、缩放、裁剪、旋转。
//
// 放进来：Mac 上 ⌘V 贴在指针所在的页，或者把文件拖到页上；触摸设备上长按页面，菜单里有粘贴和插入图片…。放好就选中。
//
// 这里只管单独选中的一张图片。和笔迹、文字一起选中好几样时归 lasso.js；它只选中一张图片时交到这里来
// （和只选中一个文字框时交给 text-tool.js 一样），所以拖边裁剪、旋转、双击裁剪都在这里。
//
// 输入：
//   * Mac 的选择工具：lasso.js 的 deskDown 问 press()，这一下归图片就由它转交 onMove、onEnd；
//   * 手指：拿着什么工具都能点选（watchTaps）；选中以后按在图片上才是挪它，别处照常翻页。白板上单指输入的接管
//     套了一层（claimOver）：先问选中的图片要不要，不要再给套索、文字；
//   * Pencil 照常写字。裁剪的时候都归这里。
//
// 拖动中只改本机的（每帧一次，只重画挪过的那一块），松手时发一次 update，撤销一步回去。
//
// 选中的也可以是图片和写在上面的笔迹一整组（groups.js 的 lead）：框还是图片的边，笔迹各描一圈，挪动、缩放、旋转时
// 笔迹跟着图片一起变；拖边和裁剪只动图片。
//
// 图片露在外面的部分（伸出页边的、裁掉的）平时不画；拖动和裁剪时用一层淡影显示，看得出原图有多大（picture-look.js）。

import { PictureError } from "/inksync/picture-upload.js";
import {
  cropPicture,
  dragCorner,
  dragEdge,
  isPicture,
  newPicture,
  pictureBox,
  slidePicture,
  turnPicture,
  wholePicture,
} from "/inksync/pictures.js";
import { reportError } from "/inksync/report.js";
import { selectionBounds, transformStroke, turnStroke } from "/inksync/selection.js";
import { isText } from "/inksync/text.js";
import { el, plainStroke } from "/inksync/util.js";
import { LocalPreview, sameStroke } from "./local-preview.js";
import {
  barsOf,
  draggedCrop,
  freeSpot,
  handleAt,
  keptOnPage,
  landing,
  overlap,
  pageAt,
  pageBox,
  pagesOf,
  shifted,
  snapped,
  stepAt,
  viewSpot,
  visibleBox,
} from "./picture-place.js";
import { PictureLook } from "./picture-look.js";
import { SelectionBar } from "./selection-bar.js";
import { SelectionFrame, cornersOf } from "./selection-frame.js";

// 移动不到这么多屏幕像素算点了一下
const TAP_PX = 6;
// 点两下：隔多久、离多远以内（和文字框一样）
const DOUBLE_TAP_MS = 400;
const DOUBLE_TAP_PX = 24;
// 手指按下再抬起，超过这么久不算点
const TAP_MS = 500;
// 图片要这么久还没放好，就说一声正在添加
const SLOW_MS = 400;
// 按了 ⌘V 以后等浏览器的 paste 事件，最多这么久
const PASTE_WAIT_MS = 300;
// 等不到就先贴了页面里拷的；那个事件随后才来，隔这么久以内的不再贴一次
const PASTE_LATE_MS = 2000;
const CURSORS = { corner: ["nwse-resize", "nesw-resize", "nwse-resize", "nesw-resize"], side: ["ew-resize", "ns-resize", "ew-resize", "ns-resize"] };
const NAMED = /\.(jpe?g|png|gif|webp|bmp|tiff?|heic|heif|avif)$/i;

/** 是不是图片文件。HEIC 在有的系统上没有类型，看名字。 */
const isImageFile = (file) => file.type.startsWith("image/") || (!file.type && NAMED.test(file.name || ""));

const signature = (files) => files.map(({ size, type }) => `${type} ${size}`).join("；");

export class PictureTool {
  constructor(app) {
    this.app = app;
    this.input = app.input;
    this.ui = app.ui;
    this.desk = !app.ui.touchDevice;
    this.selected = null;
    this.whole = false; // 连着和它一组的笔迹
    this.mates = []; // 它们的编号
    this.outlined = false; // 笔迹描过边了
    this.drag = null;
    this.crop = null; // 裁剪中：{now}，now 是裁成了什么样
    this.held = new LocalPreview(app); // 挪着、裁着的原来的样子
    this.lastTap = null;
    this.frame = 0;
    this.adding = 0; // 正在放的有几张
    // 剪贴板：页面里拷的（lasso.clipboard）和系统的哪个是新的，见 systemIsNewer
    this.leftAt = 0;
    this.pasted = "";
    this.gaveUpAt = -Infinity; // 什么时候没等到 paste 事件，先贴了页面里拷的
    this.accepts = isImageFile;
    this.build();
    this.watchTaps();
    app.on("view", () => this.render());
    app.on("change", () => this.refresh());
    app.on("synced", () => this.refresh()); // 整块换过内容时只有这个，没有 change
    app.on("locked", () => this.refresh());
    app.on("caps", () => this.refresh());
    app.on("suspend", () => this.finishCrop());
    app.on("leave", () => this.finishCrop()); // 换到别的白板之前，裁的先算进这一块
    app.on("meta", () => {
      if (this.boardId !== app.state.id) this.forget();
      this.boardId = app.state.id;
    });
    app.on("picture", (told) => this.onFile(told));
    addEventListener("resize", () => this.render(), { passive: true });
    // 离开过这个页面，系统的剪贴板才可能变过
    addEventListener("blur", () => (this.leftAt = performance.now()));
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") this.leftAt = performance.now();
    });
  }

  build() {
    // 选中图片时才放进页面
    this.layer = el("div", { class: "lasso-layer picture-layer" });
    this.look = new PictureLook(this.layer, this.desk);
    this.box = new SelectionFrame(this.layer, this.desk);
    this.bar = new SelectionBar(this.layer, this.ui.root);
    this.actions = [
      { icon: "crop", label: "裁剪", onPress: () => this.run("startCrop") },
      { icon: "turn", label: "旋转", onPress: () => this.run("turn") },
      { icon: "lock", label: "锁定", onPress: () => this.act("lock") },
      { icon: "trash", label: "删除", onPress: () => this.run("remove") },
      { icon: "more", label: "更多", onPress: (event) => this.moreMenu(event.currentTarget) },
    ];
    this.cropActions = [
      { icon: "close", label: "取消", onPress: () => this.cancelCrop() },
      { icon: "check", label: "完成", onPress: () => this.finishCrop() },
    ];
    // 只建一个、一直留着：Safari 会把没人拿着的 input 收走，选好了也没有回音
    this.chooser = el("input", { type: "file", accept: "image/*", multiple: "", class: "picture-chooser", tabindex: "-1", "aria-hidden": "true" });
    this.chooser.addEventListener("change", () => {
      const files = [...this.chooser.files];
      this.chooser.value = ""; // 同一张再选一次也要有反应
      this.place(files, this.chooseAt);
    });
    this.ui.root.prepend(this.chooser);
  }

  canEdit() {
    return !this.app.locked && !!(this.app.caps && this.app.caps.write) && !this.input.readOnly;
  }

  // ------------------------------------------------------------------ 坐标

  toWorld(clientX, clientY) {
    return this.app.toWorld(clientX, clientY);
  }

  /** 白板坐标的框 → 窗口坐标。 */
  onScreen({ x0, y0, x1, y1 }) {
    const { left, top } = this.input.rect();
    const { scale, x, y } = this.app.viewport;
    return { x0: x0 * scale + x + left, y0: y0 * scale + y + top, x1: x1 * scale + x + left, y1: y1 * scale + y + top };
  }

  view() {
    const [width, height] = this.app.viewSize();
    const bar = this.app.barHeight(); // Mac 的顶栏盖住的那一截看不见
    const [x0, y0] = this.app.viewport.toWorld(0, bar);
    const [x1, y1] = this.app.viewport.toWorld(width, height);
    return { x0, y0, x1, y1 };
  }

  pages() {
    return pagesOf(this.app.state);
  }

  /** 图片在白板坐标 (x, y) 看得见吗：伸出页外的部分不算。 */
  sees(picture, x, y) {
    const box = visibleBox(picture, this.pages());
    return !!box && x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1;
  }

  /** 窗口坐标 (x, y) 指着哪张图片，几张叠着时是最上面那张。锁定的不算。 */
  at(clientX, clientY) {
    const [x, y] = this.toWorld(clientX, clientY);
    let best = null;
    for (const stroke of this.app.state.near(x, y, x, y, 0)) {
      if (isPicture(stroke) && !stroke.lock && (!best || (stroke.n || 0) > (best.n || 0)) && this.sees(stroke, x, y)) best = stroke;
    }
    return best;
  }

  /** 是图片就让它的中心留在页里，别的原样返回。 */
  kept(stroke) {
    return isPicture(stroke) ? keptOnPage(stroke, this.pages()) : stroke;
  }

  // ------------------------------------------------------------------ 放进来

  /** 粘贴、拖进来、选好的几张：依次放在白板坐标 ``at``（没有就是看得见的那一页中间）。 */
  async place(files, at = null) {
    const images = files.filter(isImageFile);
    if (!images.length) return;
    if (!this.canEdit()) {
      this.ui.message("白板是只读的", "close");
      return;
    }
    this.finishCrop();
    const board = this.app.state.id;
    const spot = at || viewSpot(this.pages(), this.view());
    let notice = null;
    const slow = setTimeout(() => (notice = this.ui.message("正在添加图片…", "doc", 60000)), SLOW_MS);
    const failed = [];
    let last = null;
    for (const image of images) {
      try {
        const file = await this.app.pictures.add(image);
        if (this.app.state.id !== board) throw new PictureError("白板已经切换");
        last = this.put(file, spot);
      } catch (err) {
        if (!(err instanceof PictureError)) reportError("picture-tool.place 没放上去", { name: image.name, type: image.type, message: String(err) });
        else console.warn("picture-tool.place 这张不能用", image.type, err);
        failed.push(err instanceof PictureError ? err.message : "无法添加图片");
      }
    }
    clearTimeout(slow);
    if (failed.length) {
      const said = images.length > 1 ? [`${failed.length} 张图片无法添加`, failed[0]] : failed[0];
      if (notice) notice.update(said, "close", 6000);
      else this.ui.message(said, "close", 6000);
    } else if (notice) notice();
    if (this.app.state.byId.has(last)) this.show(last);
  }

  put(file, spot) {
    const { scale } = this.app.viewport;
    const taken = this.app.state.strokes.filter(isPicture).map(pictureBox);
    const where = landing({ at: spot, size: [file.width, file.height], pages: this.pages(), view: this.view(), taken, step: stepAt(scale) });
    const stroke = keptOnPage(newPicture(this.input.newStrokeId(), file, where), this.pages());
    this.app.insertStrokes([stroke]);
    return stroke.id;
  }

  /** 页面里拷的一张图片 ``stroke`` 贴在 ``at``：整张在页里，正好盖住已有的一张时错开。返回中心。 */
  spotFor(stroke, at) {
    const { x0, y0, x1, y1 } = pictureBox(stroke);
    const taken = this.app.state.strokes.filter(isPicture).map(pictureBox);
    return freeSpot({ at, size: [x1 - x0, y1 - y0], page: pageAt(this.pages(), at[1]), taken, step: stepAt(this.app.viewport.scale) });
  }

  /** 刚放好的一张选中。Mac 上只有选择工具能挪它，所以换成选择工具。``whole`` 见 select。 */
  show(id, whole = false) {
    const { tools } = this.ui;
    if (this.desk && !this.app.lasso.missing && tools.current !== "lasso") tools.select("lasso");
    this.select(id, whole);
  }

  /** 触摸设备上的插入图片…：系统的菜单里有照片、拍照、文件。 */
  choose(at) {
    this.chooseAt = at;
    this.chooser.click();
  }

  /** 服务端看过之后才说不收的，和这台设备存不下的。 */
  onFile({ src, state, reason }) {
    if (state === "unsaved") {
      this.ui.message(["这台设备存不下这张图片", "连接电脑之前不要关闭页面"], "info", 10000);
      return;
    }
    if (state !== "refused") return;
    // 文件永远不会来了：留着的话每台设备上都是一块灰
    const gone = this.app.state.strokes.filter((stroke) => isPicture(stroke) && stroke.src === src).map((stroke) => stroke.id);
    this.app.dropStrokes(gone);
    this.ui.message(reason, "close", 6000);
  }

  // ------------------------------------------------------------------ 剪贴板

  /**
   * 系统的剪贴板比页面里拷的（笔迹、文字、图片）新吗。页面读不到系统剪贴板是什么时候变的，只能这样判断：拷了以后
   * 没有离开过这个页面，就还是页面里的新；离开过，而且里面是一张没贴过的图片，才算新的。
   */
  systemIsNewer(files = null) {
    const clip = this.app.lasso.clipboard;
    if (!clip) return true;
    return this.leftAt > clip.at && (!files || signature(files) !== clip.after);
  }

  /** 页面里拷了东西：记下在这之前贴过的系统剪贴板是哪几张，它们不会再算新的。 */
  copied() {
    const clip = this.app.lasso.clipboard;
    if (clip) Object.assign(clip, { at: performance.now(), after: this.pasted });
  }

  /** 指针在哪一页上（没有页的大白板哪里都行）；不在页上是 null。 */
  pointerSpot() {
    const mouse = this.app.lasso.mouseAt;
    if (!mouse) return null;
    const [x, y] = this.toWorld(...mouse);
    const pages = this.pages();
    const on = pages.some((page) => x >= page.x && x <= page.x + page.w && y >= page.y && y <= page.y + page.h);
    return on || !pages.length ? [x, y] : null;
  }

  /**
   * ⌘V 交给浏览器去读系统剪贴板，读到了来 onPaste。万一浏览器不给这个事件，页面里拷的照样贴得出来；
   * 事件只是来晚了的话，那一次不再贴。
   */
  awaitPaste() {
    clearTimeout(this.pasteTimer);
    this.gaveUpAt = -Infinity;
    this.pasteTimer = setTimeout(() => {
      this.gaveUpAt = performance.now();
      this.app.lasso.run("pasteHere");
    }, PASTE_WAIT_MS);
  }

  /** ⌘V：系统剪贴板里有图片就放上去。``event`` 是浏览器的 paste 事件。 */
  onPaste(event) {
    clearTimeout(this.pasteTimer);
    const late = performance.now() - this.gaveUpAt < PASTE_LATE_MS;
    this.gaveUpAt = -Infinity;
    if (late) {
      event.preventDefault();
      return;
    }
    const files = [...((event.clipboardData && event.clipboardData.files) || [])].filter(isImageFile);
    if (files.length && this.systemIsNewer(files)) {
      event.preventDefault();
      this.pasted = signature(files);
      this.place(files, this.pointerSpot());
      return;
    }
    if (this.app.lasso.clipboard && this.canEdit()) {
      event.preventDefault();
      this.app.lasso.run("pasteHere");
    }
  }

  /** 触摸设备长按菜单里的粘贴，贴在白板坐标 ``at``。 */
  async pasteAt(at) {
    const { lasso } = this.app;
    if (lasso.clipboard && !this.systemIsNewer(null)) {
      lasso.pasteAt(at, true);
      return;
    }
    const files = await this.readClipboard();
    if (files && files.length && this.systemIsNewer(files)) {
      this.pasted = signature(files);
      await this.place(files, at);
    } else if (lasso.clipboard) lasso.pasteAt(at, true);
    else if (files) this.ui.message("剪贴板里没有图片", "info", 4000);
    else this.ui.message(["无法读取剪贴板", "用插入图片添加"], "close", 6000);
  }

  /**
   * 读出系统剪贴板里的图片；不让读返回 null。iPad 上白板是 http 地址，没有 navigator.clipboard，只能让浏览器自己
   * 粘贴一次（Safari 会先问一句），所以先试它。它要在点按的那一下里做，前面不能等任何东西。
   */
  async readClipboard() {
    let caught = null;
    const take = (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      caught = [...((event.clipboardData && event.clipboardData.files) || [])];
    };
    document.addEventListener("paste", take, true);
    try {
      document.execCommand("paste");
    } catch (err) {
      console.warn("picture-tool.readClipboard execCommand 不能用", err);
    } finally {
      document.removeEventListener("paste", take, true);
    }
    if (caught) return caught.filter(isImageFile);
    if (!navigator.clipboard || !navigator.clipboard.read) return null;
    try {
      const files = [];
      for (const item of await navigator.clipboard.read()) {
        const type = item.types.find((one) => one.startsWith("image/"));
        if (type) files.push(await item.getType(type));
      }
      return files;
    } catch (err) {
      console.warn("picture-tool.readClipboard 系统不让读剪贴板", err);
      return null;
    }
  }

  // ------------------------------------------------------------------ 选中

  stroke() {
    return this.selected ? this.app.state.byId.get(this.selected) || null : null;
  }

  /** 选中的都有哪些的编号：图片在最前面，后面是和它一组的笔迹。 */
  ids() {
    return this.selected ? [this.selected, ...this.mates] : [];
  }

  /** 和图片一组的笔迹重新数一遍、重新描边：写了新的、别的设备取消了分组。 */
  gather() {
    const ids = (this.whole && this.app.groups.whole(this.stroke(), null)) || [];
    this.mates = ids.filter((id) => id !== this.selected);
    this.whole = !!this.mates.length;
    this.outlined = false;
  }

  /** 选中图片 ``id``；``whole``：连着和它一组的笔迹。 */
  select(id, whole = false) {
    if (!id && !this.selected) return;
    if (id !== this.selected) this.finishCrop();
    this.selected = id || null;
    this.whole = whole;
    this.gather();
    if (this.selected) {
      // 同一时间只有一处选中
      this.app.text.finish();
      this.app.text.select(null);
      if (this.app.lasso.selection) this.app.lasso.clear();
    } else this.lastTap = null;
    this.render();
  }

  /** 换了白板、选中的没了、白板变成只读：做到一半的不算，画面退回现在真正的内容。 */
  forget() {
    this.letGo();
    this.crop = null;
    this.held.restore();
    this.look.dropShade();
    this.select(null);
  }

  /** 手上这一下不接着做了，之后的移动、松手都不算。画面由调用的一方管。 */
  letGo() {
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.drag = null;
  }

  /** 内容变了：撤销、别的设备改了或者删了选中的这张、前面插了一页、重连以后整块换过。 */
  refresh() {
    // 手指拖着时 Pencil 落下会取消选中，拖着的这张照样要看
    const id = this.selected || (this.drag && this.drag.original && this.drag.original.id);
    if (!id) return;
    if (!this.app.state.byId.has(id) || !this.canEdit()) {
      this.forget();
      return;
    }
    const { changed, again } = this.held.disturbed();
    if (changed.length) this.takeOver(...(changed.find(([was]) => was.id === id) || changed[0]));
    else if (again.length && this.crop) this.preview(this.crop.now);
    else if (again.length) this.step();
    this.gather();
    if (this.whole && !this.drag && !this.crop && !this.app.groups.lead(this.ids())) {
      this.app.groups.choose(this.ids()); // 组里来了文字、别的图片：归套索管
      return;
    }
    this.render();
  }

  /**
   * 正挪着、裁着的在外面从 ``was`` 变成了 ``now``：以 ``now`` 为准，手上这一下不算，一起挪着的别的退回原处。只是整个
   * 挪了位置（前面插了、删了一页）的话，裁剪跟着挪过去接着做；别的改动，裁剪就收起来。
   */
  takeOver(was, now) {
    this.letGo();
    const [dx, dy] = [now.p[0] - was.p[0], now.p[1] - was.p[1]];
    if (this.crop && sameStroke(shifted(was, dx, dy), now)) {
      this.held.hold([now.id]);
      this.crop.now = shifted(this.crop.now, dx, dy);
      this.preview(this.crop.now);
      return;
    }
    this.crop = null;
    this.held.restore();
    this.app.renderer.requestFull();
    this.look.dropShade();
  }

  /** 选中的（或者正在裁剪的）图片接不接这一下：长按菜单、套索要让开。 */
  hits(clientX, clientY, pointer = "touch") {
    if (this.crop) return true;
    const stroke = this.stroke();
    return !!stroke && handleAt(this.onScreen(pictureBox(stroke)), clientX, clientY, pointer) !== null;
  }

  /** Mac 上指针在选中图片的哪个把手上，返回指针该是什么样子。 */
  cursorAt(clientX, clientY) {
    const stroke = this.stroke();
    if (!stroke) return "";
    const hit = handleAt(this.onScreen(pictureBox(stroke)), clientX, clientY, "mouse");
    for (const kind of ["corner", "side"]) if (hit && kind in hit) return CURSORS[kind][hit[kind]];
    return this.crop && this.inCrop(clientX, clientY) ? "move" : "";
  }

  /**
   * 手指点一下（没有开手指书写）：点在图片上选中它，选中了很快再点一下是裁剪；点在别处取消选中。上面有文字框的归文字框。
   * 听在白板上，不在 window 上：菜单、面板上的点按和这里没有关系。
   */
  watchTaps() {
    const { stage } = this.input;
    let tap = null;
    stage.addEventListener(
      "pointerdown",
      (event) => {
        if (event.pointerType !== "touch") {
          // 用笔或者别的工具写上去：选中到此为止，这一下照常写
          if (this.app.lasso.active) return;
          if (this.selected && !this.crop) this.select(null);
          if (this.app.lasso.selection) this.app.lasso.clear();
          return;
        }
        if (this.input.fingerDraw || this.input.penActive()) return;
        if (!event.isPrimary) {
          tap = null; // 第二根手指：是手势，不是点了一下
          return;
        }
        tap = tap ? null : { id: event.pointerId, x: event.clientX, y: event.clientY, at: performance.now(), typing: !!this.app.text.session };
      },
      true
    );
    const drop = (event) => {
      if (tap && tap.id === event.pointerId && Math.hypot(event.clientX - tap.x, event.clientY - tap.y) >= TAP_PX) tap = null;
    };
    stage.addEventListener("pointermove", drop, true);
    stage.addEventListener("pointercancel", () => (tap = null), true);
    stage.addEventListener(
      "pointerup",
      (event) => {
        drop(event);
        if (!tap || tap.id !== event.pointerId) return;
        const { x, y, at, typing } = tap;
        tap = null;
        // 正在打字：这一下是写完了，不接着选图片
        if (!typing && performance.now() - at < TAP_MS && !this.crop && this.canEdit()) this.tap(x, y, true);
      },
      true
    );
  }

  /**
   * 点了一下。``finger``：点已经选中的那张是取消选中。图片占满屏幕时没有「别处」可点，不这样就一直选着，
   * 手指翻不了页；接着很快再点一下还是裁剪。点在一组上先选中整组，再点一下进去只选那一样。
   */
  tap(clientX, clientY, finger = false) {
    const last = this.lastTap;
    this.lastTap = null;
    const { text, groups, lasso } = this.app;
    const member = groups.hit(clientX, clientY);
    if (member) {
      this.tapMember(member, clientX, clientY, finger, last);
      return;
    }
    if (!lasso.active && lasso.selection) lasso.clear();
    const hit = text.enabled !== false && text.textAt(...this.toWorld(clientX, clientY)) ? null : this.at(clientX, clientY);
    if (!hit) {
      if (this.selected) this.select(null);
      return;
    }
    this.tapPicture(hit, clientX, clientY, finger, last);
  }

  /** 点了组里的一样：整组没选中就选中它，选中了就进去；已经在里面，点到谁选谁。 */
  tapMember(hit, x, y, finger, last) {
    const { text, groups, lasso } = this.app;
    const ids = groups.whole(hit);
    if (ids) {
      if (!groups.tap(hit, ids, [x, y], finger)) return;
      const tapped = { id: hit.id, at: performance.now(), x, y };
      if (isPicture(hit)) this.lastTap = tapped; // 很快再点一下是裁剪、改字
      else if (isText(hit)) text.lastTap = tapped;
    } else if (isPicture(hit)) this.tapPicture(hit, x, y, finger, last);
    else if (isText(hit) && text.enabled !== false) return; // text-tool.js 的 watchTaps 已经选中它
    else if (lasso.selection && lasso.selection.ids.includes(hit.id)) lasso.clear();
    else lasso.select([hit.id], true);
  }

  tapPicture(hit, clientX, clientY, finger, last) {
    const now = performance.now();
    if (last && last.id === hit.id && now - last.at < DOUBLE_TAP_MS && Math.hypot(clientX - last.x, clientY - last.y) < DOUBLE_TAP_PX) {
      this.select(hit.id);
      this.startCrop();
      return;
    }
    this.select(finger && hit.id === this.selected ? null : hit.id);
    this.lastTap = { id: hit.id, at: now, x: clientX, y: clientY };
  }

  // ------------------------------------------------------------------ 输入

  /** 白板上单指输入的接管：先问选中的图片要不要，不要再给 ``inner``（套索、文字，或者没有）。 */
  claimOver(inner) {
    let owner = null;
    const pass = (name) => (...args) => owner && owner[name] && owner[name](...args);
    const mine = {
      move: (event) => this.onMove(event),
      end: (event) => this.onEnd(event),
      cancel: () => this.cancelDrag(),
    };
    const { lasso } = this.app;
    return {
      down: (event) => {
        const { clientX, clientY, pointerType } = event;
        // 手指拿着别的工具选中了一组：按在上面归套索，放不放大、捏合都一样
        const grouped = !lasso.active && pointerType === "touch" && !this.input.fingerDraw && lasso.hits(clientX, clientY, "touch");
        owner = this.wants(event) && this.begin(event) ? mine : grouped ? lasso.handler : inner;
        return owner === mine || (owner ? owner.down(event) : false);
      },
      move: pass("move"),
      end: pass("end"),
      cancel: pass("cancel"),
      second: (first, event) => (owner && owner.second ? owner.second(first, event) : false),
      lift: pass("lift"),
    };
  }

  wants(event) {
    if (!this.canEdit()) return false;
    if (this.crop) return true;
    if (!this.selected) return false;
    const finger = event.pointerType === "touch" && !this.input.fingerDraw;
    // Pencil 只有拿着套索时才挪图片，别的时候照常写字。Mac 上由 lasso.js 的 deskDown 来问
    return finger || (!this.desk && this.app.lasso.active);
  }

  /** 长按菜单里和图片有关的两项，放在白板坐标 ``at``。不能写的白板没有。 */
  placeItems(clientX, clientY) {
    if (!this.canEdit()) return [];
    const at = this.toWorld(clientX, clientY);
    return [
      { label: "粘贴", icon: "tabler-clipboard", onSelect: () => this.pasteAt(at) },
      { label: "插入图片…", icon: "tabler-photo-plus", onSelect: () => this.choose(at) },
    ];
  }

  /**
   * Mac 的选择工具按下：按在选中图片的把手上，或者按在图片 ``under`` 上，这一下就归这里，返回 true。
   */
  press(event, under) {
    if (!this.canEdit()) return false;
    if (this.begin(event)) return true;
    if (!under || !isPicture(under)) return false;
    this.select(under.id);
    this.grab(event, { inside: true });
    return true;
  }

  /** Mac：刚选中的整组，按在图片外面的笔迹上也接着能拖。 */
  grabWhole(event) {
    this.grab(event, { inside: true });
  }

  /** 按在选中的图片上：开始拖。不在它上面返回 false。 */
  begin(event) {
    const stroke = this.stroke();
    if (!stroke) return false;
    const { clientX: x, clientY: y, pointerType } = event;
    let hit = handleAt(this.onScreen(pictureBox(stroke)), x, y, pointerType);
    if (this.crop) {
      if (!hit && this.inCrop(x, y)) hit = { inside: true };
      if (!hit) {
        this.finishCrop(); // 点外面就是裁好了，这一下不做别的
        this.drag = { mode: "none" };
        return true;
      }
    }
    if (!hit) return false;
    this.grab(event, hit);
    return true;
  }

  /** 裁剪时按在整张图里面（连裁掉的）：挪里面的图。 */
  inCrop(clientX, clientY) {
    const { x0, y0, x1, y1 } = this.onScreen(pictureBox(wholePicture(this.crop.now)));
    return clientX >= x0 && clientX <= x1 && clientY >= y0 && clientY <= y1;
  }

  grab(event, hit) {
    const original = plainStroke(this.stroke());
    if (!this.crop) this.held.hold("side" in hit ? [original.id] : this.ids()); // 裁剪时开始裁的那一刻已经记下了
    this.drag = {
      mode: this.crop ? "crop" : "corner" in hit ? "corner" : "side" in hit ? "side" : "move",
      hit,
      type: event.pointerType,
      from: [event.clientX, event.clientY],
      start: this.toWorld(event.clientX, event.clientY),
      original,
      next: null,
      lines: [],
      moved: false,
    };
  }

  onMove(event) {
    const { drag } = this;
    if (!drag || drag.mode === "none") return;
    if (!drag.moved && Math.hypot(event.clientX - drag.from[0], event.clientY - drag.from[1]) < TAP_PX) return;
    if (!drag.moved && !this.crop) this.look.prepareShade(wholePicture(drag.original), this.app.viewport.scale);
    drag.moved = true;
    this.lastTap = null;
    drag.at = [event.clientX, event.clientY];
    drag.free = event.metaKey; // Mac 按住 ⌘ 不吸
    // 一帧只改一次（指针事件比帧多）
    if (!this.frame) this.frame = requestAnimationFrame(() => ((this.frame = 0), this.step()));
  }

  /** 按手现在的位置重算一份，画在本机。都从手势开始时的那一份算。 */
  step() {
    const { drag } = this;
    if (!drag || !drag.moved) return;
    const [x, y] = this.toWorld(...drag.at);
    const [dx, dy] = [x - drag.start[0], y - drag.start[1]];
    const { original, hit } = drag;
    drag.lines = [];
    if (drag.mode === "crop") {
      this.crop.now = hit.inside ? slidePicture(original, dx, dy) : cropPicture(original, draggedCrop(pictureBox(original), hit, dx, dy));
      drag.next = this.crop.now;
    } else if (drag.mode === "corner") {
      // 手按下时离角差一点点，按差的这点挪，不会一拖就跳一下
      const [cornerX, cornerY] = cornersOf(pictureBox(original))[[0, 1, 3, 2][hit.corner]];
      drag.next = dragCorner(original, hit.corner, cornerX + dx, cornerY + dy);
    } else if (drag.mode === "side") {
      const { x0, y0, x1, y1 } = pictureBox(original);
      drag.next = dragEdge(original, hit.side, [x0, y0, x1, y1][hit.side] + (hit.side % 2 ? dy : dx));
    } else drag.next = this.moved(drag, dx, dy);
    this.preview(drag.next);
  }

  /** 挪到哪：中心留在页里，再和这一页的线、别的图片对齐。 */
  moved(drag, dx, dy) {
    const pages = this.pages();
    const next = keptOnPage(shifted(drag.original, dx, dy), pages);
    if (drag.free) return next;
    const box = pictureBox(next);
    const page = pageAt(pages, (box.y0 + box.y1) / 2);
    const others = this.app.state.strokes
      .filter((one) => isPicture(one) && one.id !== next.id)
      .map((one) => visibleBox(one, pages))
      .filter((one) => one && (page ? overlap(one, pageBox(page)) : overlap(one, this.view())));
    const pull = snapped(box, page, others, { scale: this.app.viewport.scale, pointer: drag.type });
    const placed = pull.dx || pull.dy ? shifted(next, pull.dx, pull.dy) : next;
    if (keptOnPage(placed, pages) !== placed) return next; // 吸过去中心就出了页：不吸
    drag.lines = pull.lines;
    drag.page = page;
    return placed;
  }

  /** 图片从手势开始时变成了 ``next``，一起拿着的笔迹跟着变成什么样。 */
  followers(next) {
    const [base, ...mates] = this.held.bases();
    if (!base || base.id !== next.id || !mates.length) return [];
    const move = movedBy(base, next);
    return mates.map((stroke) => transformStroke(stroke, move));
  }

  /** 只改本机的：换上去，重画它们挪过的地方。 */
  preview(stroke) {
    const { state, renderer } = this.app;
    if (!state.byId.has(stroke.id)) return;
    const next = [stroke, ...this.followers(stroke)];
    const boxes = [next.map(({ id }) => state.byId.get(id)).filter(Boolean), next].map(selectionBounds);
    this.held.show(next);
    for (const { x0, y0, x1, y1 } of boxes) renderer.requestRect(x0, y0, x1, y1);
    this.render();
  }

  onEnd(event) {
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    const { drag } = this;
    if (!drag) return;
    if (drag.moved && event && event.type !== "pointercancel") {
      drag.at = [event.clientX, event.clientY];
      drag.free = event.metaKey;
      this.step();
    }
    this.drag = null;
    if (drag.mode === "none") return;
    if (!this.crop) this.look.dropShade();
    if (!drag.moved) {
      if (!this.crop) this.held.restore();
      // 手指点的那一下由 watchTaps 处理；鼠标和笔在这里
      if (drag.type !== "touch" && !this.crop) this.tap(...drag.from);
      else this.render();
      return;
    }
    if (this.crop) {
      this.render();
      return;
    }
    this.commit(keptOnPage(drag.next, this.pages()));
  }

  /** 先把本机的放回原样，再整个换成新的：发一次 update、记一步撤销。没变就不发。 */
  commit(next) {
    const mates = this.followers(next);
    this.held.restore();
    const stroke = this.app.state.byId.get(next.id);
    if (stroke && !sameLook(stroke, next)) this.app.updateStrokes([next, ...mates]);
    else this.app.renderer.requestFull();
    this.render();
  }

  cancelDrag() {
    const { drag } = this;
    this.letGo();
    if (!drag || !drag.original) return;
    if (this.crop) {
      this.crop.now = drag.original; // 裁剪还在，只退回这一下之前
      if (drag.moved) this.preview(drag.original);
    } else {
      this.look.dropShade();
      this.held.restore();
      this.app.renderer.requestFull();
    }
    this.render();
  }

  // ------------------------------------------------------------------ 裁剪

  startCrop() {
    const stroke = this.stroke();
    if (!stroke || this.crop || !this.canEdit()) return;
    const original = plainStroke(stroke);
    this.held.hold([original.id]);
    this.crop = { now: original };
    this.look.prepareShade(wholePicture(original), this.app.viewport.scale);
    this.render();
  }

  finishCrop() {
    const { crop } = this;
    if (!crop) return;
    this.cancelDrag();
    this.crop = null;
    this.look.dropShade();
    this.commit(keptOnPage(crop.now, this.pages()));
  }

  /** 不裁了，回到进来时的样子。返回刚才是不是在裁剪：撤销先退出裁剪。 */
  cancelCrop() {
    const { crop } = this;
    if (!crop) return false;
    this.cancelDrag();
    this.crop = null;
    this.look.dropShade();
    this.held.restore();
    this.app.renderer.requestFull();
    this.render();
    return true;
  }

  // ------------------------------------------------------------------ 动作

  run(action) {
    try {
      this[action]();
    } catch (err) {
      reportError("picture-tool.run 没做成", { action, message: String(err) });
    }
  }

  /** Mac 选项条上的按钮。 */
  act(action) {
    if (action === "duplicate") this.clip("duplicate");
    else if (action === "lock" || action === "ungroup") this.app.groups.act(action);
    else this.run(action);
  }

  turn() {
    const stroke = this.stroke();
    if (!stroke || !this.canEdit()) return;
    const turned = turnPicture(plainStroke(stroke));
    const next = keptOnPage(turned, this.pages());
    const { x0, y0, x1, y1 } = pictureBox(stroke);
    const mates = this.mates.map((id) => this.app.state.byId.get(id)).filter(Boolean);
    const move = movedBy(turned, next);
    this.app.updateStrokes([next, ...mates.map((one) => transformStroke(turnStroke(plainStroke(one), (x0 + x1) / 2, (y0 + y1) / 2), move))]);
    this.render();
  }

  remove() {
    const ids = this.ids();
    if (!ids.length || !this.canEdit()) return;
    this.select(null);
    this.app.deleteStrokes(ids);
  }

  /** 剪切、拷贝、复制和套索共用一个剪贴板，笔迹、文字、图片贴起来都一样。 */
  clip(action) {
    const { lasso } = this.app;
    const strokes = this.ids().map((id) => this.app.state.byId.get(id)).filter(Boolean);
    if (!strokes.length) return;
    if (lasso.missing) {
      this.ui.message("无法拷贝", "close", 3000); // 剪贴板在套索那里：剪切也不做，不然图片就没了
      return;
    }
    if (action !== "duplicate") lasso.copyStrokes(strokes);
    if (action === "cut") this.remove();
    if (action === "duplicate" && this.canEdit()) this.select(lasso.duplicateStrokes(strokes)[0], strokes.length > 1);
  }

  moreMenu(button) {
    this.ui.contextMenu(
      [
        { label: "剪切", onSelect: () => this.clip("cut") },
        { label: "拷贝", onSelect: () => this.clip("copy") },
        { label: "复制", onSelect: () => this.clip("duplicate") },
        ...(this.whole ? ["-", { label: "取消分组", icon: "ungroup", iconic: true, onSelect: () => this.act("ungroup") }] : []),
      ],
      button,
      "图片"
    );
  }

  /** 右键（触摸设备上长按）点一张图片、写在它上面的笔迹的菜单，没有图片返回 null。 */
  contextItems(clientX, clientY) {
    if (!this.canEdit() || this.crop) return null;
    const { groups } = this.app;
    const member = groups.hit(clientX, clientY);
    const whole = member && groups.whole(member);
    if (whole && !groups.lead(whole)) return null;
    const hit = whole ? this.app.state.byId.get(groups.lead(whole)) : this.at(clientX, clientY);
    if (!hit) return null;
    const show = () => this.show(hit.id, !!whole);
    const pick = (run) => () => (show(), run());
    const keys = (shortcut) => (this.desk ? { shortcut } : {});
    return [
      { label: "裁剪", icon: "crop", onSelect: pick(() => this.run("startCrop")) },
      { label: "向右旋转", icon: "turn", onSelect: pick(() => this.run("turn")) },
      ...groups.menuItems(whole || [hit.id], show),
      "-",
      { label: "剪切", icon: "cut", ...keys("⌘X"), onSelect: pick(() => this.clip("cut")) },
      { label: "拷贝", icon: "copy", ...keys("⌘C"), onSelect: pick(() => this.clip("copy")) },
      { label: "复制", icon: "dup", ...keys("⌘D"), onSelect: pick(() => this.clip("duplicate")) },
      { label: "删除", icon: "trash", ...keys("⌫"), onSelect: pick(() => this.run("remove")) },
    ];
  }

  /** 键盘：处理了返回 true。裁剪时回车是完成，Esc 和 ⌘Z 是取消。 */
  onKey(event) {
    if (!this.selected) return false;
    const meta = event.metaKey || event.ctrlKey;
    const key = event.key.toLowerCase();
    let run = null;
    if (this.crop) {
      if (key === "enter") run = () => this.finishCrop();
      else if (key === "escape" || (meta && key === "z")) run = () => this.cancelCrop();
      else if (key === "backspace" || key === "delete") run = () => {}; // 裁剪时按 ⌫ 不该把整张删掉
      else return false;
    } else if (this.drag) return false;
    else if (meta && !event.shiftKey && !event.altKey && "xcd".includes(key)) run = () => this.clip({ x: "cut", c: "copy", d: "duplicate" }[key]);
    else if (key === "backspace" || key === "delete") run = () => this.run("remove");
    else if (key === "escape") run = () => this.select(null);
    if (!run) return false;
    event.preventDefault();
    run();
    return true;
  }

  // ------------------------------------------------------------------ 画

  render() {
    const stroke = this.stroke();
    const { drag, crop } = this;
    const dragging = !!drag && drag.moved;
    const idle = !!stroke && !dragging;
    // 拖着的时候只留框和对齐的线，选项条也收起来
    if (this.desk) this.ui.setPicture(!stroke ? "" : crop ? "crop" : dragging ? "" : "picture", this.whole);
    if (!stroke) {
      this.look.showCrop(null);
      this.look.showGuides([], pageBox({ x: 0, y: 0, w: 0, h: 0 }));
      this.box.hide();
      this.bar.hide();
      this.layer.remove();
      return;
    }
    if (!this.layer.isConnected) this.ui.root.prepend(this.layer);
    const box = this.onScreen(pictureBox(stroke));
    this.look.showCrop(crop ? box : null);
    if (crop) {
      this.box.hide();
      this.outlined = false;
    } else {
      this.box.show(box, dragging ? [] : cornersOf(box), dragging ? [] : barsOf(box));
      this.outline(stroke);
    }
    if (crop || dragging) this.renderShade(stroke, box);
    this.renderGuides(dragging ? drag : null);
    if (this.desk) return;
    if (idle) this.bar.show(crop ? "裁剪" : "选中的图片", crop ? this.cropActions : this.actions, box, cornersOf(box));
    else this.bar.hide();
  }

  /** 和图片一组的笔迹各描一圈；拖着时整层跟着图片走。 */
  outline(stroke) {
    const { left, top } = this.input.rect();
    const { scale, x, y } = this.app.viewport;
    const follows = this.drag && this.drag.moved && this.drag.mode !== "side";
    if (!this.outlined) {
      this.box.mark(follows ? this.held.bases().slice(1) : this.mates.map((id) => this.app.state.byId.get(id)).filter(Boolean));
      this.outlined = true;
    }
    const { ox, oy, dx, dy, scale: k } = follows ? movedBy(this.drag.original, stroke) : { ox: 0, oy: 0, dx: 0, dy: 0, scale: 1 };
    this.box.moveTo({ x: (ox + dx - ox * k) * scale + x + left, y: (oy + dy - oy * k) * scale + y + top, scale: scale * k });
  }

  /** 淡影：裁剪和拖边时是整张图（连裁掉的），挪动和拖角时只有伸出页边的那一截。 */
  renderShade(stroke, box) {
    const seen = visibleBox(stroke, this.pages());
    const whole = this.onScreen(pictureBox(wholePicture(stroke)));
    const all = this.crop || this.drag.mode === "side";
    this.look.showShade(whole, all ? whole : box, seen && this.onScreen(seen));
  }

  renderGuides(drag) {
    const lines = drag ? drag.lines : [];
    const span = this.onScreen(drag && drag.page ? pageBox(drag.page) : this.view());
    const { scale, x, y } = this.app.viewport;
    const { left, top } = this.input.rect();
    this.look.showGuides(
      lines.map((one) => (one.x !== undefined ? { x: one.x * scale + x + left } : { y: one.y * scale + y + top })),
      span
    );
  }
}

/** 图片从 ``from`` 挪动、按比例缩放成 ``to``：同样的变换（selection.js 的 transformStroke）。 */
function movedBy({ p: from }, { p: to }) {
  return { ox: from[0], oy: from[1], dx: to[0] - from[0], dy: to[1] - from[1], scale: (to[3] - to[0]) / (from[3] - from[0]) };
}

/** 两份图片摆得一样吗：位置、裁剪、方向。 */
function sameLook(a, b) {
  const look = ({ p, crop, rot }) => JSON.stringify([p, crop || 0, rot || 0]);
  return look(a) === look(b);
}
