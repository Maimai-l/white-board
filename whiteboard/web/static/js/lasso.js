// 套索（docs/backlog/017-lasso.md）：圈住写好的笔迹，拖动、拉四角的圆点放大缩小，
// 剪切、拷贝、删除、复制，粘贴。
//
// 样子照 iPadOS 自带的套索：选中之后一圈灰色虚线贴着笔迹（笔迹的凸包往外留一点），不画方框；
// 四角各一个小圆点，拖它按比例放大缩小（线条粗细一起变）。触摸设备上选区上方一条深色菜单
// （剪切 拷贝 删除 复制），点空白处出现「粘贴」；Mac 上是右键菜单和快捷键（⌘X ⌘C ⌘D ⌫ ⌘V）。
//
// 输入：选着套索时，白板上的单指输入由这里接管（InputController.setClaim）：
//   * Pencil、鼠标左键：在别处是圈选；落在选区里拖动，落在圆点上放大缩小；
//   * 手指：落在选区里拖动，两根手指在选区里捏合放大缩小；落在别处照常拖动白板
//     （打开「手指书写」时手指也能圈）。
//
// Mac 上它就是「选择」工具（docs/backlog/025-mac-ui-excalidraw.md 第 2 步，deskDown）：点一下选中笔迹或
// 文字，按住直接拖，按住 Shift 加选、减选，在空白处拖是圈选。复制、删除在工具下面的选项条上。
// 只选中一个文字框时，选中的是 text-tool.js 的 selected（细框、文字的选项），这里没有选区。
// 拖动、缩放中只改本机的笔迹（每帧一次），松手时发一次 update，撤销一步回去（pad.js 的 updateStrokes）。
//
// 剪贴板只在这个页面里：可以贴到另一块白板；重新载入、换一台设备就没了。

import { isText } from "/inksync/text.js";
import { insideLoop, lassoPick, padHull, selectionHull, transformStroke } from "/inksync/selection.js";
import { el, plainStroke } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";
import { pickAt } from "./mac-hover.js";

const SVG = "http://www.w3.org/2000/svg";
// 移动不到这么多屏幕像素算点了一下
const TAP_PX = 6;
// 圆点的命中半径（屏幕像素）：手指粗，鼠标准
const HANDLE_HIT = { mouse: 10, pen: 16, touch: 26 };
// 圆点画多大
const HANDLE_R = { mac: 5, ipad: 7 };
// Mac 的选择工具（原型的尺寸）：圆点小一点，虚线离笔迹再远一点点
const DESK = { handle: 4.2, pad: 9 };
// 虚线离笔迹多远（屏幕像素）
const OUTLINE_PAD = 8;
// 缩小到选区最长的一边不小于这么多屏幕像素，再小就点不中了
const MIN_SIZE_PX = 16;
// 复制出来的那一份往右下错开多少（屏幕像素）
const DUPLICATE_PX = 24;
// 圈的时候两个点至少隔这么远才记（屏幕像素）
const TRAIL_STEP_PX = 2;
// 菜单离选区多远（屏幕像素）
const MENU_GAP = 14;

const LABELS = { cut: "剪切", copy: "拷贝", delete: "删除", duplicate: "复制", paste: "粘贴" };
// 触摸设备上那条菜单的顺序，和 iPadOS 一样
const BUBBLE_ORDER = ["cut", "copy", "delete", "duplicate"];

function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

/** 拷贝一笔：去掉层叠序号（插进去时重新排在最上面）和缓存。 */
function cloneStroke(stroke) {
  const copy = plainStroke(stroke);
  delete copy.n;
  copy.p = stroke.p.slice();
  return copy;
}

function pathOf(points) {
  if (points.length < 4) return "";
  let d = `M${points[0].toFixed(1)} ${points[1].toFixed(1)}`;
  for (let i = 2; i + 1 < points.length; i += 2) d += `L${points[i].toFixed(1)} ${points[i + 1].toFixed(1)}`;
  return d;
}

function boundsOf(points) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (let i = 0; i + 1 < points.length; i += 2) {
    x0 = Math.min(x0, points[i]);
    y0 = Math.min(y0, points[i + 1]);
    x1 = Math.max(x1, points[i]);
    y1 = Math.max(y1, points[i + 1]);
  }
  return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
}

/** 先按 a 变换、再按 b 变换，合成一个（两个都是「以 (ox, oy) 缩放 scale 倍再平移 (dx, dy)」）。 */
function compose(a, b) {
  // b(a(p)) = b.o + (a.o + (p - a.o)·sa + a.d - b.o)·sb + b.d：仍是「以 a.o 缩放 sa·sb，再平移」
  const scale = a.scale * b.scale;
  return {
    scale,
    ox: a.ox,
    oy: a.oy,
    dx: b.ox + (a.ox + a.dx - b.ox) * b.scale + b.dx - a.ox,
    dy: b.oy + (a.oy + a.dy - b.oy) * b.scale + b.dy - a.oy,
  };
}

function mapPoint(t, x, y) {
  return [t.ox + (x - t.ox) * t.scale + t.dx, t.oy + (y - t.oy) * t.scale + t.dy];
}

const IDENTITY = { scale: 1, ox: 0, oy: 0, dx: 0, dy: 0 };

export class Lasso {
  constructor(app) {
    this.app = app;
    this.input = app.input;
    this.ui = app.ui;
    // Mac（和电脑上的浏览器）：点选、拖动这一套，样子也不同
    this.desk = !app.ui.touchDevice;
    this.active = false;
    // 选区：ids 是选中的笔画，hull 是它们的轮廓（世界坐标），bubble 是要不要出那条菜单（触摸设备）
    this.selection = null;
    this.clipboard = null;
    this.drag = null;
    // 触摸设备上点了空白处、要出「粘贴」的那个位置（世界坐标）
    this.pasteSpot = null;
    this.boardId = null;
    this.mouseAt = null;
    this.frame = 0;
    this.build();
    this.handler = this.claimHandler();

    app.on("view", () => this.render());
    app.on("change", () => this.refresh());
    app.on("meta", () => {
      if (this.boardId !== app.state.id) this.clear();
      this.boardId = app.state.id;
    });
    addEventListener("resize", () => this.render(), { passive: true });
    // ⌘V 贴在鼠标所在的地方
    this.input.stage.addEventListener("pointermove", (event) => {
      if (event.pointerType === "mouse") this.mouseAt = [event.clientX, event.clientY];
    });
    this.input.stage.addEventListener("pointerleave", (event) => {
      if (event.pointerType === "mouse") this.mouseAt = null;
    });
  }

  build() {
    this.trail = svg("path", { class: "lasso-trail" });
    this.outline = svg("path", { class: "lasso-outline" });
    this.handles = [0, 1, 2, 3].map(() => svg("circle", { class: "lasso-handle", r: this.desk ? DESK.handle : HANDLE_R[this.app.role] || 6 }));
    this.svg = svg("svg", { class: "lasso-svg", "aria-hidden": "true" });
    this.svg.append(this.trail);
    this.bubble = el("div", { class: "lasso-menu", role: "menu", hidden: "" });
    this.layer = el("div", { class: "lasso-layer" }, [this.svg, this.bubble]);
    // 放在界面最底下：工具栏、菜单都盖在选区上面
    this.ui.root.prepend(this.layer);
  }

  // ------------------------------------------------------------------ 开关

  /** 选了套索或换成别的工具。 */
  setActive(on) {
    this.active = !!on;
    if (!this.active) {
      this.cancelDrag();
      this.clear();
    }
    this.layer.classList.toggle("is-active", this.active);
  }

  /** 交给 InputController.setClaim 的处理器；没选着套索时是 null。 */
  claim() {
    return this.active ? this.handler : null;
  }

  canEdit() {
    return !this.app.locked && !!(this.app.caps && this.app.caps.write) && !this.input.readOnly;
  }

  // ------------------------------------------------------------------ 坐标

  stageOffset() {
    const rect = this.input.rect();
    return [rect.left, rect.top];
  }

  /** 世界坐标 → 窗口坐标。 */
  toClient(x, y) {
    const [left, top] = this.stageOffset();
    const [sx, sy] = this.app.viewport.toScreen(x, y);
    return [sx + left, sy + top];
  }

  toWorld(clientX, clientY) {
    return this.app.toWorld(clientX, clientY);
  }

  // ------------------------------------------------------------------ 选区

  strokes() {
    if (!this.selection) return [];
    const byId = this.app.state.byId;
    return this.selection.ids.map((id) => byId.get(id)).filter(Boolean);
  }

  /** 选中这些笔画。``bubble``：要不要出触摸设备上那条菜单。 */
  select(ids, bubble) {
    if (!ids.length) {
      this.clear();
      return;
    }
    if (this.desk && this.app.text.selected) this.app.text.select(null);
    this.selection = { ids, hull: [], bubble: !!bubble, menu: !!bubble };
    this.selection.hull = selectionHull(this.strokes());
    this.render();
  }

  clear() {
    this.selection = null;
    this.pasteSpot = null;
    this.render();
  }

  /** 选中的都有哪些：选区里的，或者文字工具那边选中的那一个框（Mac）。 */
  chosen() {
    if (this.selection) return this.selection.ids;
    const text = this.app.text.selected;
    return this.desk && text ? [text] : [];
  }

  /**
   * Mac 上选中这些：只有一个文字框就交给文字工具（细框、选项条上是文字的选项），否则是这里的选区。
   * 关掉了文字工具时，字和笔迹一样对待。
   */
  choose(ids) {
    const text = this.app.text;
    const only = ids.length === 1 ? this.app.state.byId.get(ids[0]) : null;
    if (only && isText(only) && text.enabled !== false) {
      this.clear();
      text.select(only.id);
      return;
    }
    text.select(null);
    this.select(this.withoutLocked(ids), false);
  }

  /**
   * 去掉别的设备正在编辑的文字框：它们不能挪、不能删，圈在一起也不行。去掉了就说一声是谁在改。
   */
  withoutLocked(ids) {
    let holder = null;
    const free = ids.filter((id) => {
      const other = this.app.text.lockedBy(id);
      holder = holder || other;
      return !other;
    });
    if (holder) this.ui.message(`${holder.label} 正在编辑这个文字框`, "info", 2500);
    return free;
  }

  /** 设备名单变了：选区里有框被别的设备开始编辑，就把它放开；正在拖的话那个框先回到原处。 */
  onDevices() {
    if (!this.selection) return;
    const drag = this.drag;
    if (drag) {
      if (!drag.originals) return;
      const held = drag.originals.filter((stroke) => this.app.text.lockedBy(stroke.id));
      if (!held.length) return;
      this.app.state.update(held);
      this.app.renderer.requestFull();
      drag.originals = drag.originals.filter((stroke) => !held.includes(stroke));
      this.selection.ids = this.withoutLocked(this.selection.ids);
      if (!drag.originals.length) {
        this.cancelDrag();
        this.clear();
      }
      return;
    }
    const ids = this.withoutLocked(this.selection.ids);
    if (ids.length === this.selection.ids.length) return;
    if (this.desk) this.choose(ids);
    else this.select(ids, this.selection.bubble);
  }

  /** 白板内容变了（撤销、别的设备删了其中几笔）：选区里只留还在的，轮廓按现在的笔迹重算。 */
  refresh() {
    if (!this.selection || this.drag) return;
    const strokes = this.strokes();
    if (!strokes.length) {
      this.clear();
      return;
    }
    if (this.desk && strokes.length < this.selection.ids.length && this.active) {
      this.choose(strokes.map((s) => s.id));
      return;
    }
    this.selection.ids = strokes.map((s) => s.id);
    this.selection.hull = selectionHull(strokes);
    this.render();
  }

  /** 选区在屏幕上的轮廓（窗口坐标，往外留 OUTLINE_PAD）。拖动中按当前的变换挪过去。 */
  screenHull() {
    const selection = this.selection;
    if (!selection || !selection.hull.length) return [];
    const t = this.drag && this.drag.transform;
    const out = [];
    for (let i = 0; i + 1 < selection.hull.length; i += 2) {
      const [x, y] = t ? mapPoint(t, selection.hull[i], selection.hull[i + 1]) : [selection.hull[i], selection.hull[i + 1]];
      out.push(...this.toClient(x, y));
    }
    return padHull(out, this.desk ? DESK.pad : OUTLINE_PAD);
  }

  /** 四个圆点（窗口坐标），左上、右上、左下、右下。 */
  corners(hull = this.screenHull()) {
    const box = boundsOf(hull);
    if (!box) return [];
    return [
      [box.x0, box.y0],
      [box.x1, box.y0],
      [box.x0, box.y1],
      [box.x1, box.y1],
    ];
  }

  /** 窗口坐标 (x, y) 落在哪：一个圆点（0–3）、"inside"，或者 null。 */
  hitTest(x, y, pointerType) {
    if (!this.selection) return null;
    const hull = this.screenHull();
    const reach = HANDLE_HIT[pointerType] || HANDLE_HIT.pen;
    const corners = this.corners(hull);
    let best = null;
    let bestDistance = reach;
    corners.forEach(([cx, cy], index) => {
      const distance = Math.hypot(x - cx, y - cy);
      if (distance <= bestDistance) {
        best = index;
        bestDistance = distance;
      }
    });
    if (best !== null) return best;
    return hull.length >= 6 && insideLoop(hull, x, y) ? "inside" : null;
  }

  /** 这一下会不会被套索接走（落在选区或圆点上）：app.js 的长按页面菜单要让开。 */
  hits(clientX, clientY, pointerType = "touch") {
    return this.active && this.hitTest(clientX, clientY, pointerType) !== null;
  }

  // ------------------------------------------------------------------ 画

  render() {
    const selection = this.selection;
    const hull = selection ? this.screenHull() : [];
    if (hull.length) {
      this.outline.setAttribute("d", `${pathOf(hull)}Z`);
      if (!this.outline.isConnected) this.svg.append(this.outline);
      this.corners(hull).forEach(([x, y], index) => {
        const handle = this.handles[index];
        handle.setAttribute("cx", x.toFixed(1));
        handle.setAttribute("cy", y.toFixed(1));
        if (!handle.isConnected) this.svg.append(handle);
      });
    } else {
      this.outline.remove();
      for (const handle of this.handles) handle.remove();
    }
    this.renderBubble(hull);
    // 选项条：已选几项、复制、删除
    if (this.desk) this.ui.setSelectionCount(selection ? selection.ids.length : 0);
  }

  renderTrail() {
    const drag = this.drag;
    if (!drag || drag.mode !== "loop") {
      this.trail.setAttribute("d", "");
      return;
    }
    const points = [];
    for (let i = 0; i + 1 < drag.trail.length; i += 2) points.push(...this.toClient(drag.trail[i], drag.trail[i + 1]));
    this.trail.setAttribute("d", pathOf(points));
  }

  /** 触摸设备上的那条菜单：选区上方居中，上面放不下就放到下面；粘贴菜单在点的地方。 */
  renderBubble(hull) {
    const bubble = this.bubble;
    let items = null;
    let anchor = null;
    if (this.pasteSpot) {
      items = ["paste"];
      const [x, y] = this.toClient(this.pasteSpot[0], this.pasteSpot[1]);
      anchor = { x0: x, x1: x, y0: y, y1: y };
    } else if (this.selection && this.selection.menu && !this.drag && hull.length) {
      items = BUBBLE_ORDER;
      anchor = boundsOf(hull);
    }
    if (!items) {
      bubble.hidden = true;
      return;
    }
    const key = items.join(" ");
    if (bubble.dataset.items !== key) {
      bubble.dataset.items = key;
      bubble.replaceChildren(
        ...items.map((action) =>
          el("button", {
            type: "button",
            role: "menuitem",
            text: LABELS[action],
            onclick: (event) => {
              event.stopPropagation();
              this.run(action);
            },
          })
        )
      );
    }
    bubble.hidden = false;
    const width = bubble.offsetWidth;
    const height = bubble.offsetHeight;
    const cx = (anchor.x0 + anchor.x1) / 2;
    const left = Math.max(8, Math.min(innerWidth - width - 8, cx - width / 2));
    let top = anchor.y0 - MENU_GAP - height;
    let below = false;
    if (top < 8) {
      top = Math.min(innerHeight - height - 8, anchor.y1 + MENU_GAP);
      below = true;
    }
    bubble.style.left = `${left}px`;
    bubble.style.top = `${top}px`;
    bubble.classList.toggle("below", below);
    // 小三角指着选区的中间
    bubble.style.setProperty("--arrow", `${Math.max(14, Math.min(width - 14, cx - left))}px`);
  }

  // ------------------------------------------------------------------ 输入

  claimHandler() {
    return {
      down: (event) => this.onDown(event),
      move: (event) => this.onMove(event),
      end: (event) => this.onEnd(event),
      cancel: () => this.cancelDrag(),
      second: (first, event) => this.onSecond(first, event),
      lift: (event) => this.onLift(event),
    };
  }

  onDown(event) {
    if (!this.canEdit()) return false;
    const type = event.pointerType;
    if (this.desk && type !== "touch") return this.deskDown(event);
    const at = [event.clientX, event.clientY];
    const hit = this.hitTest(at[0], at[1], type);
    this.pasteSpot = null;
    if (hit !== null) {
      this.grab(event, hit);
      return true;
    }
    // 手指在选区外：照常拖动白板（开了手指书写才圈）
    if (type === "touch" && !this.input.fingerDraw) {
      return false;
    }
    this.selection = null;
    this.drag = { mode: "loop", type, from: at, trail: [...this.toWorld(at[0], at[1])], moved: false };
    this.render();
    this.renderTrail();
    return true;
  }

  /** 开始拖选区（``hit`` 是 "inside"）或者拖它的一个圆点（0–3）。 */
  grab(event, hit) {
    const at = [event.clientX, event.clientY];
    const type = event.pointerType;
    const points = new Map([[event.pointerId, at]]);
    const base = { ...IDENTITY };
    if (hit === "inside") {
      this.drag = { mode: "move", type, points, from: at, base, transform: base, moved: false, originals: this.originals() };
    } else {
      // 对角那个圆点不动，拖的这个跟着手走
      const corners = this.corners();
      const anchor = corners[3 - hit];
      this.drag = {
        mode: "scale",
        type,
        points,
        from: at,
        anchor,
        corner: corners[hit],
        base,
        transform: base,
        moved: false,
        originals: this.originals(),
      };
    }
    this.render();
  }

  // ------------------------------------------------------------------ Mac 的选择工具

  /** 窗口坐标 (x, y) 指着哪一笔或哪个文字框，没有就是 null。 */
  under(clientX, clientY) {
    const [x, y] = this.toWorld(clientX, clientY);
    return pickAt(this.app.state, x, y, this.app.viewport.scale || 1);
  }

  /**
   * Mac 上按下：圆点和文字框的边是改大小；按在已经选中的东西上是拖它们；按在没选中的东西上，选中它，
   * 接着就能拖；按在空白处取消选中，拖出去是圈选。按住 Shift 时已经选中的都留着：点一下加进来或拿掉
   * 一个，拖是再圈一些进来。
   */
  deskDown(event) {
    const text = this.app.text;
    const at = [event.clientX, event.clientY];
    // 正在打字，点了编辑器外面：写完的框不再选中，这一下照常算
    text.finish();
    const under = this.under(...at);
    if (event.shiftKey) {
      this.startLoop(event, { keep: this.chosen().slice(), toggle: under ? under.id : null });
      return true;
    }
    const hit = this.hitTest(at[0], at[1], event.pointerType);
    if (typeof hit === "number") {
      this.grab(event, hit);
      return true;
    }
    if (hit === "inside" || (under && this.selection && this.selection.ids.includes(under.id))) {
      this.grab(event, "inside");
      this.drag.under = under;
      return true;
    }
    if (text.press(event, under)) {
      this.clear();
      this.drag = { mode: "text", from: at, under };
      return true;
    }
    if (under) {
      this.choose([under.id]);
      this.grab(event, "inside");
      this.drag.under = under;
      return true;
    }
    text.select(null);
    this.selection = null;
    this.startLoop(event, { keep: [], toggle: null });
    return true;
  }

  startLoop(event, extra) {
    const at = [event.clientX, event.clientY];
    this.drag = { mode: "loop", type: event.pointerType, from: at, trail: [...this.toWorld(at[0], at[1])], moved: false, ...extra };
    this.render();
    this.renderTrail();
  }

  /** Mac 上圈完（或者只点了一下）。 */
  endDeskLoop(drag) {
    if (drag.moved) {
      const picked = lassoPick(this.app.state.strokes, drag.trail).map((stroke) => stroke.id);
      this.choose([...new Set([...drag.keep, ...picked])]);
    } else if (drag.toggle) {
      const rest = drag.keep.filter((id) => id !== drag.toggle);
      this.choose(rest.length < drag.keep.length ? rest : [...rest, drag.toggle]);
    } else {
      this.render();
    }
  }

  /** Mac 上在选区里点了一下（没有拖）：只选中点到的那一个；点在它们之间的空白上就取消选中。 */
  deskClick(drag) {
    const under = drag.under && this.app.state.byId.get(drag.under.id);
    if (!under) this.clear();
    else if (isText(under) && this.app.text.enabled !== false) {
      this.clear();
      this.app.text.tap(drag.from[0], drag.from[1]); // 记着这一下，很快再点一下就是改字
    } else this.choose([under.id]);
  }

  /** 右键之前：指着没选中的东西就先选中它，指着空白处就取消选中（Mac）。 */
  aim(clientX, clientY) {
    if (!this.desk || !this.active || !this.canEdit()) return;
    this.app.text.finish();
    const under = this.under(clientX, clientY);
    if (under ? this.chosen().includes(under.id) : this.hits(clientX, clientY, "mouse")) return;
    if (under) this.choose([under.id]);
    else {
      this.app.text.select(null);
      this.clear();
    }
  }

  originals() {
    return this.strokes().map((stroke) => ({ ...stroke }));
  }

  onSecond(first, event) {
    const drag = this.drag;
    if (!drag || drag.mode !== "move" || drag.type !== "touch") return false;
    const a = [first.clientX, first.clientY];
    const b = [event.clientX, event.clientY];
    drag.points.set(first.pointerId, a);
    drag.points.set(event.pointerId, b);
    // 两根手指：以落下时的中点为准，缩放跟着两指的距离，平移跟着中点
    drag.mode = "pinch";
    drag.base = drag.transform;
    drag.pinch = { ids: [first.pointerId, event.pointerId], mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2], span: Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1])) };
    return true;
  }

  onLift(event) {
    const drag = this.drag;
    if (!drag || drag.mode !== "pinch") return;
    drag.points.delete(event.pointerId);
    // 剩下一根手指：从现在的样子接着拖
    const [rest] = [...drag.points.values()];
    drag.mode = "move";
    drag.base = drag.transform;
    drag.from = rest || drag.from;
  }

  onMove(event) {
    const drag = this.drag;
    if (!drag) return;
    if (drag.mode === "text") {
      this.app.text.onMove(event);
      return;
    }
    const at = [event.clientX, event.clientY];
    if (Math.hypot(at[0] - drag.from[0], at[1] - drag.from[1]) >= TAP_PX) drag.moved = true;
    if (drag.mode === "loop") {
      const point = this.toWorld(at[0], at[1]);
      const last = drag.trail.slice(-2);
      const scale = this.app.viewport.scale || 1;
      if (Math.hypot(point[0] - last[0], point[1] - last[1]) * scale >= TRAIL_STEP_PX) drag.trail.push(...point);
      this.renderTrail();
      return;
    }
    drag.points.set(event.pointerId, at);
    drag.transform = this.transformFor(drag);
    this.schedulePreview();
  }

  /** 按现在手的位置算出选区的变换（世界坐标）。 */
  transformFor(drag) {
    const scale = this.app.viewport.scale || 1;
    if (drag.mode === "move") {
      const at = [...drag.points.values()].pop();
      const delta = { scale: 1, ox: 0, oy: 0, dx: (at[0] - drag.from[0]) / scale, dy: (at[1] - drag.from[1]) / scale };
      return compose(drag.base, delta);
    }
    if (drag.mode === "scale") {
      const at = [...drag.points.values()].pop();
      // 投影到对角线上：按比例缩放，不变形
      const vx = drag.corner[0] - drag.anchor[0];
      const vy = drag.corner[1] - drag.anchor[1];
      const length = Math.hypot(vx, vy) || 1;
      let factor = ((at[0] - drag.anchor[0]) * vx + (at[1] - drag.anchor[1]) * vy) / (length * length);
      factor = Math.max(factor, MIN_SIZE_PX / length);
      const [ox, oy] = this.toWorld(drag.anchor[0], drag.anchor[1]);
      return { scale: factor, ox, oy, dx: 0, dy: 0 };
    }
    // 两指捏合
    const [a, b] = drag.pinch.ids.map((id) => drag.points.get(id));
    const span = Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1]));
    const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const hull = boundsOf(this.selection.hull) || { x0: 0, y0: 0, x1: 1, y1: 1 };
    const size = Math.max(hull.x1 - hull.x0, hull.y1 - hull.y0) * scale * drag.base.scale;
    const factor = Math.max(span / drag.pinch.span, MIN_SIZE_PX / Math.max(1, size));
    const [ox, oy] = this.toWorld(drag.pinch.mid[0], drag.pinch.mid[1]);
    const step = { scale: factor, ox, oy, dx: (mid[0] - drag.pinch.mid[0]) / scale, dy: (mid[1] - drag.pinch.mid[1]) / scale };
    return compose(drag.base, step);
  }

  /** 一帧只改一次本机的笔迹（指针事件比帧多）。 */
  schedulePreview() {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      const drag = this.drag;
      if (!drag || !drag.originals) return;
      this.app.state.update(drag.originals.map((stroke) => transformStroke(stroke, drag.transform)));
      this.app.renderer.requestFull();
      this.render();
    });
  }

  onEnd(event) {
    const drag = this.drag;
    if (!drag) return;
    if (drag.mode === "text") {
      this.drag = null;
      const still = !event || Math.hypot(event.clientX - drag.from[0], event.clientY - drag.from[1]) < TAP_PX;
      if (still && drag.under && !isText(drag.under)) {
        // 选中的文字框上面压着一笔，点的是那一笔：换成选中它
        this.app.text.cancelDrag();
        this.choose([drag.under.id]);
      } else this.app.text.onEnd(event);
      return;
    }
    if (event && drag.mode !== "loop") drag.points.set(event.pointerId, [event.clientX, event.clientY]);
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    const desk = this.desk && drag.type !== "touch";
    const bubble = !desk && drag.type !== "mouse";
    if (drag.mode === "loop") {
      this.drag = null;
      this.renderTrail();
      if (desk) {
        this.endDeskLoop(drag);
        return;
      }
      if (!drag.moved) {
        // 点了一下空白处：拷贝过东西就在这里出「粘贴」（触摸设备；Mac 上用右键或 ⌘V）
        if (bubble && this.clipboard) this.pasteSpot = this.toWorld(drag.from[0], drag.from[1]);
        this.render();
        return;
      }
      const picked = lassoPick(this.app.state.strokes, drag.trail).map((stroke) => stroke.id);
      this.select(this.withoutLocked(picked), bubble);
      return;
    }
    if (!drag.moved && drag.mode !== "pinch") {
      // 点了一下选区：收起的菜单再出来
      this.drag = null;
      if (desk && drag.mode === "move") {
        this.deskClick(drag);
        return;
      }
      if (this.selection) this.selection.menu = bubble;
      this.render();
      return;
    }
    if (drag.mode !== "loop" && event) drag.transform = this.transformFor(drag);
    this.commit(drag);
  }

  /** 松手：先把本机的笔迹放回原样，再整个换成新的（发 update、记一步撤销）。 */
  commit(drag) {
    this.drag = null;
    const next = drag.originals.map((stroke) => transformStroke(stroke, drag.transform));
    this.app.state.update(drag.originals);
    this.app.updateStrokes(next);
    if (this.selection) {
      this.selection.menu = !this.desk && drag.type !== "mouse";
      this.refresh();
    }
  }

  cancelDrag() {
    const drag = this.drag;
    if (!drag) return;
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.drag = null;
    if (drag.mode === "text") this.app.text.cancelDrag();
    if (drag.originals) {
      this.app.state.update(drag.originals);
      this.app.renderer.requestFull();
    }
    this.renderTrail();
    this.render();
  }

  // ------------------------------------------------------------------ 动作

  run(action) {
    try {
      this[action]();
    } catch (err) {
      reportError("lasso.run 没做成", { action, message: String(err) });
    }
  }

  copy() {
    const strokes = this.strokes();
    if (!strokes.length) return;
    this.clipboard = { strokes: strokes.map(cloneStroke), bounds: boundsOf(this.selection.hull) };
    this.selection.menu = false;
    this.render();
  }

  /** 把这几笔放进剪贴板（文字框的右键和 ⌘C 用：不经过套索选区）。 */
  copyStrokes(strokes) {
    if (!strokes.length) return;
    this.clipboard = { strokes: strokes.map(cloneStroke), bounds: boundsOf(selectionHull(strokes)) };
  }

  /** 在旁边复制一份这几笔，返回新的 id（文字框的右键和 ⌘D 用）。 */
  duplicateStrokes(strokes) {
    if (!strokes.length) return [];
    const offset = DUPLICATE_PX / (this.app.viewport.scale || 1);
    const next = strokes.map((stroke) => ({ ...transformStroke(cloneStroke(stroke), { dx: offset, dy: offset }), id: this.input.newStrokeId() }));
    this.app.insertStrokes(next);
    this.render();
    return next.map((stroke) => stroke.id);
  }

  cut() {
    if (!this.selection) return;
    this.copy();
    this.delete();
  }

  delete() {
    if (!this.selection) return;
    const ids = this.selection.ids.slice();
    this.clear();
    this.app.deleteStrokes(ids);
  }

  duplicate() {
    const strokes = this.strokes();
    if (!strokes.length) return;
    const offset = DUPLICATE_PX / (this.app.viewport.scale || 1);
    const bubble = this.selection.bubble;
    this.insert(strokes.map(cloneStroke), { dx: offset, dy: offset }, bubble);
  }

  /** 把剪贴板里的笔迹贴在世界坐标 ``world``（剪贴板那一块的中心对着它）。 */
  pasteAt(world, bubble) {
    const clip = this.clipboard;
    if (!clip || !clip.strokes.length) return false;
    const box = clip.bounds || { x0: 0, y0: 0, x1: 0, y1: 0 };
    const dx = world[0] - (box.x0 + box.x1) / 2;
    const dy = world[1] - (box.y0 + box.y1) / 2;
    this.insert(clip.strokes.map(cloneStroke), { dx, dy }, bubble);
    return true;
  }

  /** 触摸设备上点「粘贴」：贴在点的地方。 */
  paste() {
    const spot = this.pasteSpot;
    this.pasteSpot = null;
    if (spot) this.pasteAt(spot, true);
    else this.render();
  }

  /** ⌘V：贴在鼠标所在的地方，鼠标不在白板上就贴在屏幕中间。 */
  pasteHere() {
    this.pasteAt(this.mouseAt ? this.toWorld(...this.mouseAt) : this.app.viewCenter(), false);
  }

  /** 加进白板（新 id，记一步撤销）；选着套索时选中新加的这些。 */
  insert(strokes, move, bubble) {
    const next = strokes.map((stroke) => ({ ...transformStroke(stroke, move), id: this.input.newStrokeId() }));
    this.app.insertStrokes(next);
    const ids = next.map((stroke) => stroke.id);
    if (!this.active) this.render();
    else if (this.desk) this.choose(ids);
    else this.select(ids, bubble);
  }

  // ------------------------------------------------------------------ Mac：右键和快捷键

  /**
   * 右键：落在选区里是选区的菜单；选着套索、拷贝过东西时别处是「粘贴」。返回 null 表示
   * 这里不管（app.js 接着看是不是文档页的菜单）。
   */
  contextItems(clientX, clientY) {
    if (!this.active) return null;
    if (this.selection && this.hitTest(clientX, clientY, "mouse") !== null) {
      return [
        { label: LABELS.cut, shortcut: "⌘X", onSelect: () => this.run("cut") },
        { label: LABELS.copy, shortcut: "⌘C", onSelect: () => this.run("copy") },
        { label: LABELS.duplicate, shortcut: "⌘D", onSelect: () => this.run("duplicate") },
        "-",
        { label: LABELS.delete, shortcut: "⌫", onSelect: () => this.run("delete") },
      ];
    }
    if (this.clipboard && this.canEdit()) {
      const at = this.toWorld(clientX, clientY);
      return [{ label: LABELS.paste, shortcut: "⌘V", onSelect: () => this.pasteAt(at, false) }];
    }
    return null;
  }

  /** 键盘：处理了就返回 true（调用方不再往下看）。 */
  onKey(event) {
    const meta = event.metaKey || event.ctrlKey;
    const key = event.key.toLowerCase();
    if (this.drag) return false;
    if (meta && key === "v" && this.clipboard && this.canEdit()) {
      event.preventDefault();
      this.run("pasteHere");
      return true;
    }
    if (!this.selection) return false;
    const action = meta
      ? { x: "cut", c: "copy", d: "duplicate" }[key]
      : key === "backspace" || key === "delete"
        ? "delete"
        : key === "escape"
          ? "clear"
          : null;
    if (!action) return false;
    if (action !== "copy" && action !== "clear" && !this.canEdit()) return false;
    event.preventDefault();
    this.run(action);
    return true;
  }
}
