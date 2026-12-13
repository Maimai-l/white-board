// 文字工具（docs/backlog/023-text-editing.md）：对角拖出文字框、打字、改字。
//
// 文字框是一笔 tool 为 "text" 的笔画（docs/format.md「文字框」），画在画布上（inksync 的 text.js）。
// 正在编辑的那一个由这里的编辑器（一个 contenteditable）显示，画布上先藏起来，免得重影。
//
// 编辑器放在画布外面那一层（和套索同一层）：画布上的触摸事件一律 preventDefault，放在里面的话
// iPad 上的随手写（Pencil 写字转文字）和系统的文字选择都用不了。编辑器按白板的缩放整体 transform，
// 里面的排版全用世界单位，所以它分行的位置和 measureBreaks 量的一样，结束编辑时画布上的字不跳。
//
// 同步：边打边同步（不在组字时，每 250 毫秒最多发一次），编辑结束记一步撤销：新建的框撤销就删掉，
// 改过的框撤销回到编辑之前。空着结束的新框直接删掉，不留下也不记撤销。

import { el, isComposing, uid } from "/inksync/util.js";
import {
  BOLD_WEIGHT,
  LINE_HEIGHT,
  PAD_X,
  PAD_Y,
  TEXT_FONT,
  fillRuns,
  isText,
  measureAuto,
  measureBreaks,
  textBBox,
  textFrame,
} from "/inksync/text.js";
import { reportError } from "/inksync/report.js";

const SVG = "http://www.w3.org/2000/svg";
// 移动不到这么多屏幕像素算点了一下
const TAP_PX = 6;
// 新字在屏幕上大约多大（空白处的默认字号，见 defaultSize）
const SCREEN_TEXT_PX = 17;
// 编辑中同步的间隔（毫秒）
const SYNC_MS = 250;
const TEXT_KEY = "whiteboard.text";

function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

/** 好看的字号：取整到 0.5 以下的精度（世界单位），同一缩放下每个框一样大。 */
function tidy(size) {
  if (size >= 10) return Math.round(size);
  return Math.round(size * 2) / 2;
}

/**
 * 把编辑器里的 DOM 读回字和粗体区间。不同浏览器换行的写法不一样（Chromium 在 pre-wrap 里是
 * "\n"，WebKit 可能是 <br> 或 <div>），这里都认。
 */
export function readEditor(root) {
  let text = "";
  const bold = [];
  let boldStart = -1;
  const setBold = (on) => {
    if (on && boldStart < 0) boldStart = text.length;
    if (!on && boldStart >= 0) {
      if (text.length > boldStart) bold.push(boldStart, text.length);
      boldStart = -1;
    }
  };
  const walk = (node, isBold) => {
    for (const child of node.childNodes) {
      if (child.nodeType === 3) {
        const value = child.nodeValue.replace(/​/g, "");
        if (!value) continue;
        setBold(isBold);
        text += value;
        continue;
      }
      if (child.nodeType !== 1) continue;
      const tag = child.tagName;
      if (tag === "BR") {
        // 最后一个 <br> 是浏览器垫着让空行看得见的，不是字
        if (child === root.lastChild && (!text || text.endsWith("\n"))) continue;
        setBold(isBold);
        text += "\n";
        continue;
      }
      if ((tag === "DIV" || tag === "P") && text && !text.endsWith("\n")) {
        setBold(false);
        text += "\n";
      }
      let childBold = isBold;
      if (tag === "B" || tag === "STRONG") childBold = true;
      const weight = child.style && child.style.fontWeight;
      if (weight) childBold = weight === "bold" || Number(weight) >= 600;
      walk(child, childBold);
    }
  };
  walk(root, false);
  setBold(false);
  // 相邻的区间并起来
  const merged = [];
  for (let i = 0; i < bold.length; i += 2) {
    if (merged.length && merged[merged.length - 1] === bold[i]) merged[merged.length - 1] = bold[i + 1];
    else merged.push(bold[i], bold[i + 1]);
  }
  return { text, bold: merged };
}

export class TextTool {
  constructor(app) {
    this.app = app;
    this.input = app.input;
    this.ui = app.ui;
    this.active = false;
    this.drag = null;
    this.session = null;
    this.syncTimer = 0;
    this.composing = false;
    this.prefs = this.loadPrefs();
    this.build();
    this.handler = {
      down: (event) => this.onDown(event),
      move: (event) => this.onMove(event),
      end: (event) => this.onEnd(event),
      cancel: () => this.cancelDrag(),
    };
    app.on("view", () => {
      this.place();
      this.renderLocks();
    });
    app.on("change", () => {
      this.onBoardChange();
      this.renderLocks();
    });
    app.on("meta", () => {
      if (this.session && this.session.board !== app.state.id) this.finish();
    });
    addEventListener("resize", () => this.place(), { passive: true });
    this.watchTaps();
  }

  loadPrefs() {
    const prefs = { color: "#1b1b1f", step: 1 };
    try {
      const saved = JSON.parse(localStorage.getItem(TEXT_KEY) || "null");
      if (saved && /^#[0-9a-f]{6}$/i.test(saved.color)) prefs.color = saved.color.toLowerCase();
      if (saved && [0, 1, 2, 3].includes(saved.step)) prefs.step = saved.step;
    } catch (err) {
      // 忽略：读不了就用默认的黑字、正常大小
    }
    return prefs;
  }

  savePrefs() {
    try {
      localStorage.setItem(TEXT_KEY, JSON.stringify(this.prefs));
    } catch (err) {
      // 忽略：存不下就下次从默认值开始
    }
  }

  build() {
    this.rect = svg("rect", { class: "text-draft" });
    this.svg = svg("svg", { class: "text-svg", "aria-hidden": "true" });
    this.svg.append(this.rect);
    this.editor = el("div", {
      class: "text-editor",
      contenteditable: "true",
      role: "textbox",
      "aria-multiline": "true",
      "aria-label": "文字",
      spellcheck: "false",
      hidden: "",
    });
    Object.assign(this.editor.style, {
      fontFamily: TEXT_FONT,
      lineHeight: String(LINE_HEIGHT),
    });
    this.frame = el("div", { class: "text-frame", hidden: "" });
    this.locks = el("div", { class: "text-locks" });
    this.layer = el("div", { class: "text-layer" }, [this.svg, this.locks, this.frame, this.editor]);
    this.ui.root.prepend(this.layer);

    const editor = this.editor;
    editor.addEventListener("beforeinput", (event) => {
      // 回车：只换行，不让浏览器包一层 <div>
      if (event.inputType === "insertParagraph") {
        event.preventDefault();
        document.execCommand("insertLineBreak");
      }
      // 只收纯文字：拖进来的、富文本格式都不要
      if (event.inputType === "insertFromDrop") event.preventDefault();
    });
    editor.addEventListener("paste", (event) => {
      event.preventDefault();
      const text = (event.clipboardData && event.clipboardData.getData("text/plain")) || "";
      if (text) document.execCommand("insertText", false, text.replace(/\r\n?/g, "\n"));
    });
    editor.addEventListener("input", () => this.onInput());
    editor.addEventListener("compositionstart", () => {
      this.composing = true;
    });
    editor.addEventListener("compositionend", () => {
      this.composing = false;
      this.onInput();
    });
    editor.addEventListener("keydown", (event) => {
      if (isComposing(event)) return;
      if (event.key === "Escape") {
        event.preventDefault();
        this.finish();
      }
    });
    editor.addEventListener("focusout", (event) => {
      // 焦点去了格式条之类自己的东西不算结束；去了别处（点了工具栏、切了窗口里的别的输入框）就结束
      const next = event.relatedTarget;
      if (next && this.layer.contains(next)) return;
      setTimeout(() => {
        if (this.session && document.activeElement !== this.editor && !this.layer.contains(document.activeElement)) {
          this.finish();
        }
      }, 0);
    });
  }

  // ------------------------------------------------------------------ 开关

  setActive(on) {
    this.active = !!on;
    if (!this.active) {
      this.cancelDrag();
      this.finish();
    }
    this.layer.classList.toggle("is-active", this.active);
  }

  claim() {
    return this.active ? this.handler : null;
  }

  canEdit() {
    return !this.app.locked && !!(this.app.caps && this.app.caps.write) && !this.input.readOnly;
  }

  // ------------------------------------------------------------------ 坐标

  toClient(x, y) {
    const rect = this.input.rect();
    const [sx, sy] = this.app.viewport.toScreen(x, y);
    return [sx + rect.left, sy + rect.top];
  }

  toWorld(clientX, clientY) {
    return this.app.toWorld(clientX, clientY);
  }

  get scale() {
    return this.app.viewport.scale;
  }

  /** 世界坐标 (x, y) 上最上面的那个文字框。 */
  textAt(x, y) {
    const slop = 4 / this.scale;
    const strokes = this.app.state.near(x, y, x, y, slop);
    let best = null;
    for (const stroke of strokes) {
      if (!isText(stroke)) continue;
      const b = textBBox(stroke);
      if (x < b.x0 - slop || x > b.x1 + slop || y < b.y0 - slop || y > b.y1 + slop) continue;
      if (!best || (stroke.n || 0) > (best.n || 0)) best = stroke;
    }
    return best;
  }

  // ------------------------------------------------------------------ 字号

  /** 新框的字号（世界单位）：按当前缩放，新字在屏幕上大约 17 点。 */
  defaultSize() {
    const steps = [0.75, 1, 1.5, 2.25];
    return tidy((SCREEN_TEXT_PX / this.scale) * steps[this.prefs.step]);
  }

  // ------------------------------------------------------------------ 指针

  onDown(event) {
    if (!this.canEdit()) return false;
    // 手指（没开手指书写）：拖动照常平移白板，点一下由 watchTaps 处理
    if (event.pointerType === "touch" && !this.input.fingerDraw) return false;
    if (this.session) {
      // 编辑中点了编辑器外面：先结束这次编辑，这一下不新建
      this.finish();
      this.drag = { from: [event.clientX, event.clientY], type: event.pointerType, consumed: true };
      return true;
    }
    const at = this.toWorld(event.clientX, event.clientY);
    this.drag = { from: [event.clientX, event.clientY], start: at, end: at, type: event.pointerType, moved: false };
    return true;
  }

  onMove(event) {
    const drag = this.drag;
    if (!drag || drag.consumed) return;
    const at = [event.clientX, event.clientY];
    if (Math.hypot(at[0] - drag.from[0], at[1] - drag.from[1]) >= TAP_PX) drag.moved = true;
    drag.end = this.toWorld(at[0], at[1]);
    if (drag.moved) this.renderDraft();
  }

  onEnd(event) {
    const drag = this.drag;
    this.drag = null;
    this.hideDraft();
    if (!drag || drag.consumed) return;
    if (!drag.moved) {
      this.tap(drag.from[0], drag.from[1]);
      return;
    }
    this.create(drag.start, drag.end);
  }

  /** 点了一下：点在文字框上就改它，点在空白处放一个新框。别的设备正在改的框不让进。 */
  tap(clientX, clientY) {
    const point = this.toWorld(clientX, clientY);
    const hit = this.textAt(point[0], point[1]);
    if (!hit) {
      this.create(point, null);
      return;
    }
    const other = this.lockedBy(hit.id);
    if (other) {
      this.ui.message(`${other.label} 正在编辑这个文字框`, "info", 2500);
      return;
    }
    this.edit(hit, [clientX, clientY]);
  }

  // ------------------------------------------------------------------ 别的设备在改

  editingId() {
    return this.session && this.session.sent ? this.session.id : null;
  }

  /** 正在改这个框的另一台设备（devices 名单里的一项），没有就是 null。 */
  lockedBy(id) {
    const self = this.app.net && this.app.net.clientId;
    return (this.app.devices || []).find((device) => device.id !== self && device.editing === id) || null;
  }

  /**
   * 设备名单变了：两台设备几乎同时开始改同一个框时，连接 id 小的那台留下，另一台结束编辑
   * （已经打的字照常保存）；再把别的设备正在改的框标出来。
   */
  onDevices() {
    const session = this.session;
    const self = this.app.net && this.app.net.clientId;
    if (session && session.sent) {
      const other = this.lockedBy(session.id);
      if (other && self && other.id < self) {
        this.finish();
        this.ui.message(`${other.label} 正在编辑这个文字框`, "info", 2500);
      }
    }
    this.renderLocks();
  }

  /** 别的设备正在改的框上方挂一个小标签：某某正在编辑。 */
  renderLocks() {
    const board = this.app.state.id;
    const self = this.app.net && this.app.net.clientId;
    const labels = [];
    for (const device of this.app.devices || []) {
      if (device.id === self || !device.editing || !device.view || device.view.board !== board) continue;
      const stroke = this.app.state.byId.get(device.editing);
      if (!stroke) continue;
      labels.push({ stroke, text: `${device.label} 正在编辑` });
    }
    const root = this.layer.getBoundingClientRect();
    const nodes = labels.map(({ stroke, text }) => {
      const box = textBBox(stroke);
      const [left, top] = this.toClient(box.x0, box.y0);
      return el("div", {
        class: "text-lock",
        text,
        style: { left: `${left - root.left}px`, top: `${top - root.top}px` },
      });
    });
    this.locks.replaceChildren(...nodes);
  }

  /**
   * 手指点一下（没开手指书写时手指在白板上是平移，不经过 onDown）：落下、抬起之间没怎么动、
   * 没有第二根手指，就当点了一下。
   */
  watchTaps() {
    let tap = null;
    addEventListener(
      "pointerdown",
      (event) => {
        if (event.pointerType !== "touch" || !this.active || this.input.fingerDraw) return;
        if (!this.input.stage.contains(event.target)) return;
        tap = tap ? null : { id: event.pointerId, x: event.clientX, y: event.clientY, at: performance.now() };
      },
      true
    );
    addEventListener(
      "pointermove",
      (event) => {
        if (tap && tap.id === event.pointerId && Math.hypot(event.clientX - tap.x, event.clientY - tap.y) >= TAP_PX) tap = null;
      },
      true
    );
    addEventListener(
      "pointerup",
      (event) => {
        if (!tap || tap.id !== event.pointerId) return;
        const quick = performance.now() - tap.at < 500;
        const { x, y } = tap;
        tap = null;
        if (!quick || !this.active || !this.canEdit()) return;
        if (this.session) this.finish();
        else this.tap(x, y);
      },
      true
    );
    addEventListener("pointercancel", () => (tap = null), true);
  }

  cancelDrag() {
    this.drag = null;
    this.hideDraft();
  }

  renderDraft() {
    const drag = this.drag;
    if (!drag || !drag.start) return;
    const [ax, ay] = this.toClient(...drag.start);
    const [bx, by] = this.toClient(...drag.end);
    const root = this.layer.getBoundingClientRect();
    this.rect.setAttribute("x", String(Math.min(ax, bx) - root.left));
    this.rect.setAttribute("y", String(Math.min(ay, by) - root.top));
    this.rect.setAttribute("width", String(Math.abs(bx - ax)));
    this.rect.setAttribute("height", String(Math.abs(by - ay)));
    this.svg.classList.add("is-drafting");
  }

  hideDraft() {
    this.svg.classList.remove("is-drafting");
  }

  // ------------------------------------------------------------------ 新建、编辑

  /**
   * 新建文字框。``end`` 为空（点了一下）或拖得太小：在点的地方放一个默认宽度、一行高的框。
   * 拖出来的框比一行字还矮：字缩小到放得下；框再大字也不变大。
   */
  create(start, end) {
    let fs = this.defaultSize();
    let x0 = start[0];
    let y0 = start[1];
    let x1;
    let y1;
    const minWidth = 2 * fs + 2 * fs * PAD_X;
    let auto = false;
    if (!end || Math.abs(end[0] - start[0]) < minWidth) {
      // 点一下（或拖得太小）：自动宽度的字，像 Excalidraw 一样只有光标没有框，字往右长，
      // 想换行就按回车。光标落在点的地方：第一行字的左边和中间对着这一点
      auto = true;
      const height = fs * (LINE_HEIGHT + 2 * PAD_Y);
      x0 -= fs * PAD_X;
      y0 -= height / 2;
      x1 = x0 + 2 * fs * PAD_X + 1;
      y1 = y0 + height;
    } else {
      x0 = Math.min(start[0], end[0]);
      x1 = Math.max(start[0], end[0]);
      y0 = Math.min(start[1], end[1]);
      y1 = Math.max(start[1], end[1]);
      const room = (y1 - y0) / (LINE_HEIGHT + 2 * PAD_Y);
      if (room < fs) fs = tidy(Math.max(1, room));
    }
    const stroke = {
      id: uid(12),
      tool: "text",
      color: this.prefs.color,
      w: 1,
      p: [x0, y0, 0, x1, y1, 0],
      x: "",
      fs,
      dev: this.app.role,
    };
    if (auto) stroke.aw = 1;
    this.open(stroke, null, null);
  }

  /** 编辑已有的文字框，光标放在点的地方。 */
  edit(stroke, clientPoint) {
    this.open({ ...stroke }, { ...stroke }, clientPoint);
  }

  open(stroke, before, clientPoint) {
    this.finish();
    this.session = {
      id: stroke.id,
      board: this.app.state.id,
      stroke,
      before: before ? stripCache(before) : null,
      sent: !!before,
    };
    this.app.renderer.setHidden([stroke.id]);
    const editor = this.editor;
    editor.hidden = false;
    fillRuns(editor, stroke);
    this.place();
    editor.focus({ preventScroll: true });
    this.placeCaret(clientPoint);
    this.app.emit("textediting", { id: stroke.id });
  }

  placeCaret(clientPoint) {
    const selection = getSelection();
    let range = null;
    if (clientPoint) {
      const [x, y] = clientPoint;
      if (document.caretRangeFromPoint) range = document.caretRangeFromPoint(x, y);
      else if (document.caretPositionFromPoint) {
        const pos = document.caretPositionFromPoint(x, y);
        if (pos) {
          range = document.createRange();
          range.setStart(pos.offsetNode, pos.offset);
        }
      }
      if (range && !this.editor.contains(range.startContainer)) range = null;
    }
    if (!range) {
      range = document.createRange();
      range.selectNodeContents(this.editor);
      range.collapse(false);
    }
    selection.removeAllRanges();
    selection.addRange(range);
  }

  /** 编辑器摆到框的位置：排版用世界单位，整体按当前缩放变换。 */
  place() {
    const session = this.session;
    if (!session) return;
    const stroke = session.stroke;
    const frame = textFrame(stroke);
    const fs = stroke.fs;
    const root = this.layer.getBoundingClientRect();
    const [left, top] = this.toClient(frame.x0, frame.y0);
    const style = this.editor.style;
    // 自动宽度：编辑器跟着字变宽，不换行；定宽的框：宽度是框的宽度，字在里面换行
    style.width = stroke.aw ? "max-content" : `${frame.x1 - frame.x0}px`;
    style.minWidth = stroke.aw ? `${2 * fs * PAD_X + 2}px` : "";
    style.whiteSpace = stroke.aw ? "pre" : "pre-wrap";
    style.minHeight = stroke.aw ? "" : `${frame.y1 - frame.y0}px`;
    style.fontSize = `${fs}px`;
    style.padding = `${fs * PAD_Y}px ${fs * PAD_X}px`;
    style.color = stroke.color;
    style.transform = `translate(${left - root.left}px, ${top - root.top}px) scale(${this.scale})`;
    this.editor.querySelectorAll("b").forEach((b) => {
      b.style.fontWeight = String(BOLD_WEIGHT);
    });
    this.placeFrame();
  }

  /** 框的蓝色边（屏幕坐标），跟着编辑器的实际大小（字多了往下长）。 */
  placeFrame() {
    const session = this.session;
    if (!session) {
      this.frame.hidden = true;
      return;
    }
    // 编辑中不画框（只有光标）；拖出来的定宽框淡淡标出边，知道字会在哪里换行
    this.frame.classList.toggle("is-hint", true);
    if (session.stroke.aw) {
      this.frame.hidden = true;
      return;
    }
    const root = this.layer.getBoundingClientRect();
    const rect = this.editor.getBoundingClientRect();
    Object.assign(this.frame.style, {
      left: `${rect.left - root.left}px`,
      top: `${rect.top - root.top}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
    });
    this.frame.hidden = false;
  }

  /** 编辑器里现在的样子（不含换行位置）。 */
  current() {
    const session = this.session;
    const { text, bold } = readEditor(this.editor);
    const next = { ...session.stroke, x: text };
    if (bold.length) next.b = bold;
    else delete next.b;
    delete next.br;
    return next;
  }

  onInput() {
    const session = this.session;
    if (!session) return;
    session.stroke = this.current();
    this.placeFrame();
    if (this.composing) return; // 拼音还没选字：只在本机显示
    if (this.syncTimer) return;
    this.syncTimer = setTimeout(() => {
      this.syncTimer = 0;
      this.sync();
    }, SYNC_MS);
  }

  /** 把编辑中的字发出去（不记撤销）。空的新框还没发过，就先不发。 */
  sync() {
    const session = this.session;
    if (!session || this.composing) return;
    const stroke = withBreaks(session.stroke);
    if (!stroke.x && !session.sent) return;
    const first = !session.sent;
    session.sent = true;
    session.stroke = stroke;
    this.app.previewStrokes([stroke]);
    if (first) this.app.emit("textediting", { id: stroke.id }); // 新框发出去了：报给别的设备
  }

  /** 结束编辑：空的删掉；改了的记一步撤销。 */
  finish() {
    const session = this.session;
    if (!session) return;
    clearTimeout(this.syncTimer);
    this.syncTimer = 0;
    this.composing = false;
    let final = session.stroke;
    try {
      final = withBreaks(this.current());
    } catch (err) {
      reportError("text-tool.read", err);
    }
    this.session = null;
    try {
      const exists = this.app.state.byId.has(session.id);
      if (!final.x) {
        if (exists) this.app.dropStrokes([session.id]);
        if (session.before) this.app.pushHistory({ type: "removed", strokes: [session.before] });
      } else {
        this.app.previewStrokes([final]);
        const after = stripCache(this.app.state.byId.get(session.id) || final);
        if (!session.before) this.app.pushHistory({ type: "added", ids: [session.id], strokes: [after] });
        else if (changed(session.before, after)) this.app.pushHistory({ type: "updated", before: [session.before], after: [after] });
      }
    } catch (err) {
      reportError("text-tool.finish", err);
    } finally {
      this.editor.hidden = true;
      this.editor.textContent = "";
      this.frame.hidden = true;
      this.app.renderer.setHidden([]);
      if (document.activeElement === this.editor) this.editor.blur();
      this.app.emit("textediting", { id: null });
    }
  }

  /** 别的设备删掉了正在编辑的框：不再编辑，也不把它加回来。 */
  onBoardChange() {
    const session = this.session;
    if (!session || !session.sent) return;
    if (!this.app.state.byId.has(session.id)) {
      clearTimeout(this.syncTimer);
      this.syncTimer = 0;
      this.session = null;
      this.editor.hidden = true;
      this.editor.textContent = "";
      this.frame.hidden = true;
      this.app.renderer.setHidden([]);
      this.app.emit("textediting", { id: null });
    }
  }

  /** 编辑中按 Esc 之外的白板快捷键：选了文字工具时 Delete 等以后在这里处理。 */
  onKey() {
    return false;
  }
}

function stripCache(stroke) {
  const out = {};
  for (const [key, value] of Object.entries(stroke)) if (!key.startsWith("_")) out[key] = value;
  return out;
}

/**
 * 量好再存：定宽的框量换行位置；自动宽度的字量宽高，框正好包住字。
 */
function withBreaks(stroke) {
  const next = stripCache(stroke);
  delete next.br;
  if (next.aw) {
    const size = measureAuto(next);
    if (size) next.p = [next.p[0], next.p[1], 0, next.p[0] + size.width, next.p[1] + size.height, 0];
    return next;
  }
  const breaks = measureBreaks(next);
  if (breaks.length) next.br = breaks;
  return next;
}

function changed(a, b) {
  const keys = ["x", "fs", "color", "b", "br", "p"];
  return keys.some((key) => JSON.stringify(a[key]) !== JSON.stringify(b[key]));
}
