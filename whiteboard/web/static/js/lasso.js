// 套索（docs/backlog/017-lasso.md）：圈住写好的笔迹，拖动、拉四角的圆点放大缩小，
// 剪切、拷贝、删除、复制，粘贴。
//
// 样子在 selection-frame.js：选中之后一个蓝框，四角各一个圆点，拖它按比例放大缩小（线条粗细一起变）；框里可能有
// 没圈中的字，所以选中的每一笔都描一层淡蓝。触摸设备上框旁边一条操作条（selection-bar.js：剪切、拷贝、复制、
// 删除），点空白处出现「粘贴」；Mac 上是右键菜单和快捷键（⌘X ⌘C ⌘D ⌫ ⌘V）。
//
// 输入：选着套索时，白板上的单指输入由这里接管（InputController.setClaim）：
//   * Pencil、鼠标左键：在别处是圈选；落在选区里拖动，落在圆点上放大缩小；
//   * 手指：落在选区里拖动，两根手指在选区里捏合放大缩小；落在别处照常拖动白板
//     （打开「手指书写」时手指也能圈）。
//
// Mac 上它就是「选择」工具（docs/backlog/025-mac-ui-excalidraw.md 第 2 步，deskDown）：点一下选中笔迹或
// 文字，按住直接拖，按住 Shift 加选、减选，在空白处拖是圈选。复制、删除在工具下面的选项条上。
// 只选中一个文字框时，选中的是 text-tool.js 的 selected（细框、文字的选项），只选中一张图片时是 picture-tool.js 的，
// 这里没有选区。按在它们上面的那一下转交给它们（drag.mode 是 "lent"，drag.tool 是谁）。
// 拖动、缩放中只改本机的笔迹（每帧一次），松手时发一次 update，撤销一步回去（pad.js 的 updateStrokes）。
//
// 剪贴板只在这个页面里：可以贴到另一块白板；重新载入、换一台设备就没了。

import { isPicture } from "/inksync/pictures.js";
import { isText } from "/inksync/text.js";
import { lassoPick, selectionBounds, transformStroke } from "/inksync/selection.js";
import { el, plainStroke, uid } from "/inksync/util.js";
import { reportError } from "/inksync/report.js";
import { regrouped } from "./group-rules.js";
import { LocalPreview } from "./local-preview.js";
import { pickAt } from "./mac-hover.js";
import { SelectionBar } from "./selection-bar.js";
import { SelectionFrame, cornersOf, hitFrame, roomyBox, svgNode } from "./selection-frame.js";

// 移动不到这么多屏幕像素算点了一下
const TAP_PX = 6;
// 缩小到选区最长的一边不小于这么多屏幕像素，再小就点不中了
const MIN_SIZE_PX = 16;
// 复制出来的那一份往右下错开多少（屏幕像素）
const DUPLICATE_PX = 24;
// 圈的时候两个点至少隔这么远才记（屏幕像素）
const TRAIL_STEP_PX = 2;
// 「粘贴」离点的地方多远（屏幕像素）
const MENU_GAP = 14;

const LABELS = { cut: "剪切", copy: "拷贝", delete: "删除", duplicate: "复制", paste: "粘贴" };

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
    // 选区：ids 是选中的笔画，bounds 是它们的外框（世界坐标），bubble 是要不要出操作条（触摸设备），menu 是现在出不出
    this.selection = null;
    this.clipboard = null;
    this.drag = null;
    this.held = new LocalPreview(app); // 拖着的这些原来的样子
    // 触摸设备上点了空白处、要出「粘贴」的那个位置（世界坐标）
    this.pasteSpot = null;
    this.boardId = null;
    this.mouseAt = null;
    // 图片伸出页外的部分看不见，点不中（mac-hover.js 的 pickAt）
    this.see = (picture, x, y) => app.pictureTool.sees(picture, x, y);
    this.frame = 0;
    this.build();
    this.handler = this.claimHandler();

    app.on("view", () => this.render());
    app.on("change", () => this.refresh());
    app.on("synced", () => this.refresh()); // 整块换过内容时只有这个，没有 change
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
    this.trail = svgNode("path", { class: "lasso-trail" });
    this.svg = svgNode("svg", { class: "lasso-svg", "aria-hidden": "true" });
    this.svg.append(this.trail);
    this.layer = el("div", { class: "lasso-layer" }, [this.svg]);
    this.look = new SelectionFrame(this.layer, this.desk);
    this.bar = new SelectionBar(this.layer, this.ui.root);
    this.actions = [
      { icon: "cut", label: LABELS.cut, onPress: () => this.run("cut") },
      { icon: "copy", label: LABELS.copy, onPress: () => this.run("copy") },
      { icon: "dup", label: LABELS.duplicate, onPress: () => this.run("duplicate") },
      "-",
      { icon: "trash", label: LABELS.delete, onPress: () => this.run("delete") },
      { icon: "more", label: "更多", onPress: (event) => this.moreMenu(event.currentTarget) },
    ];
    // 选中整组时：和图片的一样，常用的锁定、删除在外面，别的在更多里
    this.groupActions = [
      { icon: "lock", label: "锁定", onPress: () => this.app.groups.act("lock") },
      { icon: "trash", label: LABELS.delete, onPress: () => this.run("delete") },
      { icon: "more", label: "更多", onPress: (event) => this.moreMenu(event.currentTarget) },
    ];
    this.pasteButton = el("button", {
      type: "button",
      role: "menuitem",
      text: LABELS.paste,
      onclick: (event) => {
        event.stopPropagation();
        this.run("paste");
      },
    });
    this.bubble = el("div", { class: "lasso-menu", role: "menu", hidden: "" }, [this.pasteButton]);
    this.layer.append(this.bubble);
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

  /** 选中这些笔画。``bubble``：要不要出触摸设备上的操作条。 */
  select(ids, bubble) {
    if (!ids.length) {
      this.clear();
      return;
    }
    if (this.app.text.selected) this.app.text.select(null);
    this.app.pictureTool.select(null);
    this.selection = { ids, bounds: null, bubble: !!bubble, menu: !!bubble };
    this.measure(this.strokes());
    this.render();
  }

  /** 选中的笔画变了：框重新量，描边重新描。 */
  measure(strokes) {
    this.selection.bounds = selectionBounds(strokes);
    this.look.mark(strokes);
  }

  clear() {
    this.selection = null;
    this.pasteSpot = null;
    this.render();
  }

  /** 选中的都有哪些：选区里的，或者文字工具、图片工具那边选中的（Mac）。 */
  chosen() {
    if (this.selection) return this.selection.ids;
    if (!this.desk) return [];
    return this.app.text.selected ? [this.app.text.selected] : this.app.pictureTool.ids();
  }

  /** 选中的只有一张图片，或者它和写在上面的一组：交给图片工具（四边能裁剪，选项里有旋转），返回 true。 */
  handOver(ids) {
    if (this.app.pictureTool.missing) return false;
    const only = ids.length === 1 ? this.app.state.byId.get(ids[0]) : null;
    const lead = only ? isPicture(only) && only.id : this.app.groups.lead(ids);
    if (!lead) return false;
    this.clear();
    this.app.pictureTool.select(lead, !only);
    return true;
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
    if (this.handOver(ids)) return;
    this.app.pictureTool.select(null);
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
      if (!drag.holds) return;
      const taken = this.held.bases().map(({ id }) => id).filter((id) => this.app.text.lockedBy(id));
      if (!taken.length) return;
      this.held.restore(taken);
      this.app.renderer.requestFull();
      this.selection.ids = this.withoutLocked(this.selection.ids);
      if (!this.held.bases().length) {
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

  /** 白板内容变了（撤销、别的设备删了其中几笔）：选区里只留还在的，框和描边按现在的笔迹重算。 */
  refresh() {
    if (this.drag && this.drag.holds) this.checkHeld();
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
    this.measure(strokes);
    this.render();
  }

  /** 白板坐标 → 窗口坐标，拖动中把选中东西的变换也算进去：窗口坐标 = 白板坐标 × scale + (x, y)。 */
  selectionView() {
    const [x, y] = this.toClient(0, 0);
    const { scale } = this.app.viewport;
    const t = (this.drag && this.drag.transform) || IDENTITY;
    const [tx, ty] = mapPoint(t, 0, 0);
    return { x: x + tx * scale, y: y + ty * scale, scale: scale * t.scale };
  }

  /** 选中的框（窗口坐标），拖动中跟着走。没有选中时是 null。 */
  frameBox() {
    const bounds = this.selection && this.selection.bounds;
    if (!bounds) return null;
    const { x, y, scale } = this.selectionView();
    return roomyBox({ x0: bounds.x0 * scale + x, y0: bounds.y0 * scale + y, x1: bounds.x1 * scale + x, y1: bounds.y1 * scale + y }, this.desk);
  }

  /** 窗口坐标 (x, y) 落在哪：一个圆点（0–3）、"inside"，或者 null。 */
  hitTest(x, y, pointerType) {
    const box = this.frameBox();
    return box ? hitFrame(box, cornersOf(box), x, y, pointerType) : null;
  }

  /** 这一下会不会被套索接走（落在选区或圆点上）：app.js 的长按页面菜单要让开。 */
  hits(clientX, clientY, pointerType = "touch") {
    // 手指拿着别的工具也能选中整组（groups.js）
    return (this.active || !!this.selection) && this.hitTest(clientX, clientY, pointerType) !== null;
  }

  // ------------------------------------------------------------------ 画

  render() {
    const box = this.frameBox();
    if (box) {
      this.look.show(box);
      this.look.moveTo(this.selectionView());
    } else {
      this.look.hide();
    }
    // 操作条：拖动时藏起来；要粘贴时也不出，免得两条叠着
    if (box && this.selection.menu && !this.drag && !this.pasteSpot) {
      const whole = this.app.groups.grouping(this.selection.ids) === "ungroup";
      this.bar.show(whole ? "选中的组" : "选中的笔迹", whole ? this.groupActions : this.actions, box, cornersOf(box));
    }
    else this.bar.hide();
    this.renderPaste();
    // 选项条：分组、已选几项、锁定、复制、删除
    if (!this.desk) return;
    const ids = this.selection ? this.selection.ids : [];
    this.ui.setSelectionCount(ids.length, ids.length ? this.app.groups.grouping(ids) : "");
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

  /** 触摸设备上点了空白处：点的地方上方出「粘贴」，上面放不下就放到下面。 */
  renderPaste() {
    const { bubble } = this;
    bubble.hidden = !this.pasteSpot;
    if (!this.pasteSpot) return;
    const [x, y] = this.toClient(...this.pasteSpot);
    const width = bubble.offsetWidth;
    const height = bubble.offsetHeight;
    const left = Math.max(8, Math.min(innerWidth - width - 8, x - width / 2));
    const above = y - MENU_GAP - height;
    const below = above < 8;
    bubble.style.left = `${left}px`;
    bubble.style.top = `${below ? Math.min(innerHeight - height - 8, y + MENU_GAP) : above}px`;
    bubble.classList.toggle("below", below);
    // 小三角指着点的地方
    bubble.style.setProperty("--arrow", `${Math.max(14, Math.min(width - 14, x - left))}px`);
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
      this.drag = { mode: "move", type, points, from: at, base, transform: base, moved: false, holds: this.hold() };
    } else {
      // 对角那个圆点不动，拖的这个跟着手走
      const corners = cornersOf(this.frameBox());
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
        holds: this.hold(),
      };
    }
    this.render();
  }

  // ------------------------------------------------------------------ Mac 的选择工具

  /** 窗口坐标 (x, y) 指着哪一笔或哪个文字框，没有就是 null。 */
  under(clientX, clientY) {
    const [x, y] = this.toWorld(clientX, clientY);
    return pickAt(this.app.state, x, y, this.app.viewport.scale || 1, { see: this.see });
  }

  /**
   * Mac 上按下：圆点和文字框的边是改大小；按在已经选中的东西上是拖它们；按在没选中的东西上，选中它，
   * 接着就能拖；按在空白处取消选中，拖出去是圈选。按住 Shift 时已经选中的都留着：点一下加进来或拿掉
   * 一个，拖是再圈一些进来。按在一组里的哪一样上都是整组，很快点两下才进去只选那一样（groups.js）。
   */
  deskDown(event) {
    const text = this.app.text;
    const at = [event.clientX, event.clientY];
    const inside = this.app.groups.inside();
    // 正在打字，点了编辑器外面：写完的框不再选中，这一下照常算
    text.finish();
    const under = this.under(...at);
    const group = this.app.groups.whole(under, inside);
    if (event.shiftKey) {
      this.startLoop(event, { keep: this.chosen().slice(), toggle: group || (under ? [under.id] : []) });
      return true;
    }
    const hit = this.hitTest(at[0], at[1], event.pointerType);
    if (typeof hit === "number") {
      this.grab(event, hit);
      return true;
    }
    if (hit === "inside" || (under && this.selection && this.selection.ids.includes(under.id))) {
      this.grab(event, "inside");
      Object.assign(this.drag, { under, group });
      return true;
    }
    const { pictureTool } = this.app;
    let tool = [text, pictureTool].find((one) => one.press(event, group ? null : under));
    if (!tool && under) {
      this.choose(group || [under.id]);
      if (this.selection) {
        this.grab(event, "inside");
        Object.assign(this.drag, { under, group });
        return true;
      }
      if (group && pictureTool.selected) tool = pictureTool;
      if (tool) tool.grabWhole(event);
    }
    if (tool) {
      this.clear();
      this.drag = { mode: "lent", tool, from: at, under, group };
      return true;
    }
    if (under) return true; // 别的设备正在改它，选不中
    text.select(null);
    this.app.pictureTool.select(null);
    this.selection = null;
    this.startLoop(event, { keep: [], toggle: [] });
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
    } else if (drag.toggle.length) {
      const rest = drag.keep.filter((id) => !drag.toggle.includes(id));
      this.choose(rest.length < drag.keep.length ? rest : [...rest, ...drag.toggle]);
    } else {
      this.render();
    }
  }

  /** Mac 上在选区里点了一下（没有拖）：只选中点到的那一个；点在它们之间的空白上就取消选中。 */
  deskClick(drag) {
    const under = drag.under && this.app.state.byId.get(drag.under.id);
    if (!under) this.clear();
    else if (drag.group) this.app.groups.tap(under, drag.group, drag.from, false);
    else if (isText(under) && this.app.text.enabled !== false) {
      this.clear();
      this.app.text.tap(drag.from[0], drag.from[1]); // 记着这一下，很快再点一下就是改字
    } else this.choose([under.id]);
  }

  /** 右键之前：指着没选中的东西就先选中它，指着空白处就取消选中（Mac）。 */
  aim(clientX, clientY) {
    if (!this.desk || !this.active || !this.canEdit()) return;
    const inside = this.app.groups.inside();
    this.app.text.finish();
    const under = this.under(clientX, clientY);
    if (under ? this.chosen().includes(under.id) : this.hits(clientX, clientY, "mouse")) return;
    if (under) this.choose(this.app.groups.whole(under, inside) || [under.id]);
    else {
      this.app.text.select(null);
      this.app.pictureTool.select(null);
      this.clear();
    }
  }

  /** 记下选中的这些原来的样子，接下来只改本机的画面。 */
  hold() {
    this.held.hold(this.strokes().map(({ id }) => id));
    return true;
  }

  /**
   * 正拖着，内容从外面变了。拖着的有哪一样被改了（别的设备挪了它、前面插了一页）：以改了的为准，这一下不算，别的退回
   * 原处。只是删掉了几样：剩下的接着拖。
   */
  checkHeld() {
    const { changed, gone } = this.held.disturbed();
    if (changed.length || (gone.length && !this.held.bases().length)) this.cancelDrag();
    else if (this.drag.moved) this.schedulePreview();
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
    if (drag.mode === "lent") {
      drag.tool.onMove(event);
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
    const { x0, y0, x1, y1 } = this.selection.bounds;
    const size = Math.max(x1 - x0, y1 - y0) * scale * drag.base.scale;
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
      if (!drag || !drag.holds) return;
      this.held.show(this.held.bases().map((stroke) => transformStroke(stroke, drag.transform)));
      this.app.renderer.requestFull();
      this.render();
    });
  }

  onEnd(event) {
    const drag = this.drag;
    if (!drag) return;
    if (drag.mode === "lent") {
      this.drag = null;
      const still = !event || Math.hypot(event.clientX - drag.from[0], event.clientY - drag.from[1]) < TAP_PX;
      const own = drag.tool === this.app.text ? isText : isPicture;
      if (still && drag.under && drag.group && !this.app.pictureTool.crop) {
        drag.tool.cancelDrag();
        this.app.groups.tap(drag.under, drag.group, drag.from, false);
      } else if (still && drag.under && !own(drag.under)) {
        // 选中的文字框、图片上面压着一笔，点的是那一笔：换成选中它
        drag.tool.cancelDrag();
        this.choose([drag.under.id]);
      } else drag.tool.onEnd(event);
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
      const picked = this.withoutLocked(lassoPick(this.app.state.strokes, drag.trail).map((stroke) => stroke.id));
      if (!this.handOver(picked)) this.select(picked, bubble);
      return;
    }
    if (!drag.moved && drag.mode !== "pinch") {
      this.held.restore();
      // 点了一下选区：收起的操作条再出来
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
    const next = this.held.bases().map((stroke) => transformStroke(stroke, drag.transform));
    this.held.restore();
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
    if (drag.mode === "lent") drag.tool.cancelDrag();
    if (drag.holds) {
      this.held.restore();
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
    this.copyStrokes(strokes);
    this.selection.menu = false;
    this.render();
  }

  /** 把这几笔放进剪贴板（文字框的右键和 ⌘C 用：不经过套索选区）。 */
  copyStrokes(strokes) {
    if (!strokes.length) return;
    this.clipboard = { strokes: strokes.map(cloneStroke), bounds: selectionBounds(strokes) };
    this.app.pictureTool.copied();
  }

  /** 在旁边复制一份这几笔，返回新的 id（文字框的右键和 ⌘D 用）。 */
  duplicateStrokes(strokes) {
    if (!strokes.length) return [];
    const offset = DUPLICATE_PX / (this.app.viewport.scale || 1);
    const next = this.fresh(strokes.map(cloneStroke), { dx: offset, dy: offset });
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
    const [only] = clip.strokes;
    const [x, y] = clip.strokes.length === 1 && isPicture(only) ? this.app.pictureTool.spotFor(only, world) : world;
    const dx = x - (box.x0 + box.x1) / 2;
    const dy = y - (box.y0 + box.y1) / 2;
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

  /** 挪开一点、换上新的 id，自成新的组。图片的中心留在页里，和它一组的跟着它。 */
  fresh(strokes, move) {
    const moved = strokes.map((stroke) => transformStroke(stroke, move));
    const shifts = new Map(); // 组 → 图片为了留在页里又挪了多少
    const next = moved.map((stroke) => {
      const kept = this.app.pictureTool.kept(stroke);
      if (stroke.grp && isPicture(stroke) && !shifts.has(stroke.grp)) shifts.set(stroke.grp, { dx: kept.p[0] - stroke.p[0], dy: kept.p[1] - stroke.p[1] });
      return kept;
    });
    const placed = next.map((stroke, i) => (shifts.has(stroke.grp) ? transformStroke(moved[i], shifts.get(stroke.grp)) : stroke));
    return regrouped(placed.map((stroke) => ({ ...stroke, id: this.input.newStrokeId() })), () => uid(12));
  }

  /** 加进白板（新 id，记一步撤销）；选着套索时选中新加的这些，只有一张图片时总是选中它。 */
  insert(strokes, move, bubble) {
    const next = this.fresh(strokes, move);
    this.app.insertStrokes(next);
    const ids = next.map((stroke) => stroke.id);
    const alone = next.length === 1 && isPicture(next[0]);
    if ((alone || this.app.groups.lead(ids)) && !this.app.pictureTool.missing) this.app.pictureTool.show(ids.find((_, i) => isPicture(next[i])), !alone);
    else if (!this.active) this.render();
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
      return this.menuItems(this.selection.ids);
    }
    if (this.clipboard && this.canEdit()) {
      const at = this.toWorld(clientX, clientY);
      return [{ label: LABELS.paste, shortcut: "⌘V", onSelect: () => this.pasteAt(at, false) }];
    }
    return null;
  }

  /** 选中 ``ids`` 时的菜单；``before`` 是做之前先选中它们。 */
  menuItems(ids, before = () => {}) {
    const item = (action, icon, shortcut) => ({
      label: LABELS[action],
      icon,
      ...(this.desk ? { shortcut } : {}),
      onSelect: () => (before(), this.run(action)),
    });
    return [
      item("cut", "cut", "⌘X"),
      item("copy", "copy", "⌘C"),
      item("duplicate", "dup", "⌘D"),
      "-",
      ...this.app.groups.menuItems(ids, before),
      "-",
      item("delete", "trash", "⌫"),
    ];
  }

  /** 操作条上的更多：外面没有的那几项。 */
  moreMenu(button) {
    const whole = this.app.groups.grouping(this.selection.ids) === "ungroup";
    const items = this.app.groups.menuItems().map((item) => ({ ...item, iconic: true }));
    const clips = ["cut", "copy", "duplicate"].map((action) => ({ label: LABELS[action], onSelect: () => this.run(action) }));
    this.ui.contextMenu(whole ? [...clips, "-", items[0]] : items, button, whole ? "组" : "笔迹");
  }

  /** 键盘：处理了就返回 true（调用方不再往下看）。 */
  onKey(event) {
    const meta = event.metaKey || event.ctrlKey;
    const key = event.key.toLowerCase();
    if (this.drag) return false;
    if (meta && key === "v" && this.clipboard && this.canEdit()) {
      // 离开过这个页面：系统剪贴板里可能是刚拷的图片，让浏览器去读，读到的来 picture-tool.js 的 onPaste
      if (this.app.pictureTool.systemIsNewer()) {
        this.app.pictureTool.awaitPaste();
        return true;
      }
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
