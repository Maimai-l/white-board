// 触摸设备上写答题横线用的编辑器：每条线一个输入框（docs/backlog/024-form-field-detection.md）。
//
// iPad 的随手写按落笔的位置找输入框。整排只有一个输入框时，它常把字送进上一行的末尾；每条线一个，落在哪条线
// 就进哪条线。对外和 BoxEditor（text-editor.js）是同一套方法，存下来的也还是一个文字框。
//
// 字和选中的位置以这里记的 x、b、sel 为准，输入框只是把它们排成一行一行地显示。在一行里打字、挪光标由浏览器做，
// 做完读回来（absorb）；牵涉到别的行的（一行写满、回车、行首退格、选中几行）改 x，再重排（render）。
// 重排只动字变了的行。
//
// 随手写期间不碰正在写的那个输入框：改它的字、挪它，系统会丢字或者中断。写满了要挪词的，等停笔 HOLD_MS 再重排。
// 网页不知道一次输入是不是随手写，所以笔碰到输入框、或者没有按键就进来的字，都按随手写算。

import { el, isComposing } from "/inksync/util.js";
import { PAD_X, PAD_Y, TEXT_FONT, fillRuns, rowHeight, textFrame, trackingAt } from "/inksync/text.js";
import { offsetIn, readEditor, spotsIn, typingBox } from "./text-editor.js";
import { linesOf, rowOf } from "./text-measure.js";
import { written } from "./text-rules.js";

// 停笔这么久算一次随手写结束（毫秒）。系统在停笔后不到一秒把字送进来
const HOLD_MS = 1000;
// 点完、按完这么久以后的 selectstart 是系统菜单里的「全选」（毫秒）
const MENU_MS = 500;

const segmenter = typeof Intl !== "undefined" && Intl.Segmenter ? new Intl.Segmenter() : null;

/** ``text`` 分成一个个看得见的字：表情、带声调的字母不拆开。 */
const letters = (text) => (segmenter ? [...segmenter.segment(text)].map(({ segment }) => segment) : Array.from(text));

/** 从第 ``at`` 个字往前（``by`` 是 -1）、往后（1）挪一个字，到第几个。换行也算一个。 */
function step(text, at, by) {
  const near = by < 0 ? letters(text.slice(Math.max(0, at - 32), at)).pop() : letters(text.slice(at, at + 32))[0];
  return at + by * (near || "").length;
}

/** 粗体区间里 ``[from, to)`` 这一段，挪动 ``by``。 */
function slice(bold, from, to, by = 0) {
  const kept = [];
  for (let i = 0; i < bold.length; i += 2) {
    const start = Math.max(bold[i], from);
    const end = Math.min(bold[i + 1], to);
    if (start < end) kept.push(start + by, end + by);
  }
  return kept;
}

/** 首尾相接的区间并起来。 */
function joined(bold) {
  const next = [];
  for (let i = 0; i < bold.length; i += 2) {
    if (next.length && next[next.length - 1] === bold[i]) next[next.length - 1] = bold[i + 1];
    else next.push(bold[i], bold[i + 1]);
  }
  return next;
}

/** ``{ x, b }`` 里 ``[from, to)`` 换成 ``text``，``bold`` 是换完以后其中粗的几段（从整段的开头数）。 */
function spliced({ x, b }, from, to, text, bold) {
  const by = text.length - (to - from);
  return {
    x: x.slice(0, from) + text + x.slice(to),
    b: joined([...slice(b, 0, from), ...bold, ...slice(b, to, x.length, by)]),
  };
}

/** ``box`` 的第 ``index`` 段（回车分开的）换成 ``other`` 的第 ``from`` 段。 */
export function withParagraph(box, index, other, from) {
  const at = (x, n) => x.split("\n").slice(0, n).join("\n").length + (n ? 1 : 0);
  const [start, source] = [at(box.x, index), at(other.x, from)];
  const [was, text] = [box.x.split("\n")[index], other.x.split("\n")[from]];
  const bold = slice(other.b || [], source, source + text.length, start - source);
  return spliced({ x: box.x, b: box.b || [] }, start, start + was.length, text, bold);
}

/** 选中的 ``{ anchor, focus }`` 从哪到哪。 */
const sorted = (sel) => sel && [Math.min(sel.anchor, sel.focus), Math.max(sel.anchor, sel.focus)];

const keyOf = (text, bold) => `${bold.join()}|${text}`;

export class LineEditor {
  /**
   * ``host`` 是 text-tool.js 给的几件事：typed 停笔了，写的时候没排的字现在排；released 停笔了；
   * remove(name) 删掉选中的（没有就删光标旁边一个字，name 是 delete 或 forwardDelete）；selectAll 全选。
   */
  constructor(host) {
    this.host = host;
    this.marks = el("div", { "aria-hidden": "true" });
    this.root = el("div", { class: "text-lines", role: "group", "aria-label": "文字", hidden: "" }, [this.marks]);
    this.root.style.fontFamily = TEXT_FONT;
    this.rows = []; // 屏幕上的每一行 { el, start, end, key }：显示 x 的 [start, end)，key 是里面的字和粗体
    this.stroke = null;
    this.scale = 1;
    this.touched = 0; // 上一次点、按键的时刻
    this.reset();
    this.listen();
  }

  reset() {
    this.x = "";
    this.b = [];
    this.sel = null; // 选中的 { anchor, focus }；只在 batch 里和选中了几行时有效，别的时候以浏览器的为准
    this.wide = null; // 选中了几行：浏览器的光标停在哪一行的哪一段 { row, spots }，别的行由 mark 画
    this.near = -1; // 光标在屏幕上的哪一行：自动换行的地方，上一行末尾和下一行开头是同一个位置
    this.thick = null; // batch 里：接下来打的字是不是粗体，null 是照光标旁边的字
    this.depth = 0;
    this.composing = false;
    this.writing = false; // 笔正在往里写
    this.pending = false; // 写着的字要重新排，等停笔
    this.keyed = false; // 刚按过键：接着进来的字是键盘打的
    this.column = null; // 上下键走过短的行，还回到原来那一列
    this.drag = null; // 鼠标从第几个字拖起
    clearTimeout(this.timer);
  }

  listen() {
    const { root } = this;
    root.addEventListener("beforeinput", (event) => {
      if (this.own) event.stopImmediatePropagation();
    });
    root.addEventListener("input", (event) => {
      if (this.own) {
        event.stopImmediatePropagation(); // 我们自己给光标切换的粗体
        return;
      }
      if (!this.keyed && !this.composing && !event.isComposing) this.hold();
      this.keyed = false;
      this.absorb(event.target);
    });
    root.addEventListener("compositionstart", () => (this.composing = true));
    root.addEventListener("compositionend", () => (this.composing = false));
    root.addEventListener("keydown", (event) => this.onKey(event));
    for (const type of ["pointerdown", "pointermove", "pointerup", "pointercancel"]) {
      addEventListener(type, (event) => this.onPointer(event), { capture: true, passive: true });
    }
    document.addEventListener("selectionchange", () => this.onSelection());
    root.addEventListener("selectstart", () => this.onSelectStart());
  }

  // ------------------------------------------------------------------ 和 BoxEditor 一样的方法

  get hidden() {
    return this.root.hidden;
  }

  show() {
    this.root.hidden = false;
  }

  close() {
    this.blur();
    this.reset();
    this.root.hidden = true;
    for (const row of this.rows.splice(0)) row.el.remove();
    this.marks.textContent = "";
  }

  get focused() {
    return this.root.contains(document.activeElement);
  }

  focus() {
    const sel = this.shown() || this.sel;
    if (!this.focused && sel) this.choose(sel.anchor, sel.focus);
  }

  blur() {
    if (this.focused) document.activeElement.blur();
  }

  read() {
    return { text: this.x, bold: [...this.b] };
  }

  fill(stroke) {
    this.batch(() => {
      this.stroke = stroke;
      this.x = stroke.x || "";
      this.b = [...(stroke.b || [])];
      this.thick = null;
    });
  }

  clear() {
    this.batch(() => {
      this.x = "";
      this.b = [];
    });
  }

  range() {
    return sorted(this.depth || this.wide ? this.sel : this.shown());
  }

  select(start, end) {
    this.choose(start, end);
  }

  placeCaret([x, y]) {
    this.choose(...Array(2).fill(this.at(x, y)), this.rowAt(y));
    return true;
  }

  caretToEnd() {
    this.choose(this.x.length, this.x.length);
  }

  get bold() {
    if (this.wide && !this.depth) return this.allBold(...this.range());
    return this.thick === null ? document.queryCommandState("bold") : this.thick;
  }

  run(name, value) {
    this.batch(() => {
      if (!this.sel) return;
      let [from, to] = this.range();
      if (name === "bold") {
        this.thick = from < to ? !this.allBold(from, to) : !this.thick;
        if (from < to) this.replace(from, to, this.x.slice(from, to), this.thick ? [from, to] : []);
        return;
      }
      if (from === to && name === "delete") from = step(this.x, from, -1);
      if (from === to && name === "forwardDelete") to = step(this.x, to, 1);
      const text = { insertText: value, insertLineBreak: "\n" }[name] || "";
      const end = from + text.length;
      this.replace(from, to, text, this.thick && text ? [from, end] : []);
      this.choose(end, end);
    });
  }

  insertRows(text) {
    this.run("insertText", text);
  }

  /** 在一行里打字、删字由浏览器做。删到行首、行尾外面，选中了几行再删，进来的字里有换行，都要改别的行。 */
  handles({ inputType, data }) {
    if (this.composing) return true;
    if (inputType === "insertLineBreak") return false;
    if (inputType === "insertText") return !(data || "").includes("\n");
    return !inputType.startsWith("delete") || !(this.wide || this.atEdge(inputType.endsWith("Forward") ? 1 : -1));
  }

  get spanning() {
    return this.wide ? this.range() : null;
  }

  /** 几步改动一起做，做完只重排一次：中间不来回换输入框。 */
  batch(run) {
    if (!this.depth) {
      if (!this.wide) this.sel = this.shown();
      this.near = this.rows.findIndex((row) => row.el === document.activeElement);
      this.thick = this.bold;
    }
    this.depth += 1;
    try {
      return run();
    } finally {
      this.depth -= 1;
      if (!this.depth) {
        this.render();
        this.thick = null;
      }
    }
  }

  settle() {
    if (this.writing) this.release();
  }

  place(stroke, { left, top, scale }) {
    const { fs } = stroke;
    const frame = textFrame(stroke);
    const { style } = this.root;
    style.width = `${frame.x1 - frame.x0}px`;
    style.fontSize = `${fs}px`;
    style.letterSpacing = `${trackingAt(fs)}em`;
    style.setProperty("--bold-spacing", `${trackingAt(fs, true)}em`);
    style.lineHeight = `${rowHeight(stroke)}px`;
    style.padding = `${fs * PAD_Y}px 0`;
    style.color = stroke.color;
    style.transform = `translate(${left}px, ${top}px) scale(${scale})`;
    style.setProperty("--pad", `${fs * PAD_X}px`);
    style.setProperty("--row", `${rowHeight(stroke)}px`);
    this.batch(() => {
      this.stroke = stroke;
      this.scale = scale;
    });
  }

  // ------------------------------------------------------------------ 改字

  now() {
    const next = { ...this.stroke, x: this.x, b: this.b };
    if (!this.b.length) delete next.b;
    return next;
  }

  /** ``[from, to)`` 换成 ``text``，``bold`` 是换完以后其中粗的几段。 */
  replace(from, to, text, bold) {
    Object.assign(this, spliced(this, from, to, text, bold));
  }

  allBold(from, to) {
    return this.b.some((start, i) => i % 2 === 0 && start <= from && this.b[i + 1] >= to);
  }

  /** 一共留 ``count`` 行，每条空线都有输入框：少了在末尾补空行，多了去掉末尾的空行。光标在的那一行不去掉。 */
  pad(count) {
    this.batch(() => {
      const { length } = linesOf(this.now());
      if (length < count) this.x += "\n".repeat(count - length);
      const caret = this.sel ? Math.max(this.sel.anchor, this.sel.focus) : 0;
      const spare = Math.min(length - count, /\n*$/.exec(this.x.slice(caret))[0].length);
      if (spare > 0) this.x = this.x.slice(0, -spare);
    });
  }

  /** 浏览器在一行里改了字，读回来。选中了几行时，它只换了光标那一行里选中的，别的行里选中的在这里去掉。 */
  absorb(node) {
    const index = this.rows.findIndex((row) => row.el.contains(node));
    if (index < 0) return;
    const row = this.rows[index];
    const { text, bold } = readEditor(row.el);
    const [a, b] = this.wide ? this.range() : [row.start, row.end];
    const from = Math.min(a, row.start);
    const to = Math.max(b, row.end);
    const by = text.length - (to - from);
    this.replace(from, to, text, bold.map((at) => at + from));
    for (const [i, other] of this.rows.entries()) {
      if (i < index) {
        other.end = Math.min(other.end, Math.max(from, other.start));
        other.start = Math.min(other.start, other.end);
      } else if (i > index) {
        other.start = Math.max(other.start, to) + by;
        other.end = Math.max(other.end, to) + by;
      }
      if (this.wide && i !== index) this.write(other, this.x.slice(other.start, other.end), slice(this.b, other.start, other.end, -other.start));
    }
    Object.assign(row, { start: from, end: from + text.length, key: keyOf(text, bold) });
    this.wide = null;
    this.marks.textContent = "";
    this.column = null;
    this.pending = this.writing && !this.inPlace();
  }

  /** 屏幕上的每一行正好是现在该排成的样子。 */
  inPlace() {
    const lines = linesOf(this.now());
    return lines.length === this.rows.length && lines.every(({ start, end }, i) => this.rows[i].start === start && this.rows[i].end === end);
  }

  // ------------------------------------------------------------------ 排到屏幕上

  write(row, text, bold) {
    const key = keyOf(text, bold);
    if (row.key === key) return;
    fillRuns(row.el, bold.length ? { x: text, b: bold } : { x: text });
    row.key = key;
  }

  /** 照现在的字排好每一行，放好光标。正在选拼音、随手写写满了一行时先不动。 */
  render() {
    if (this.hidden || !this.stroke || this.composing || this.pending) return;
    const lines = linesOf(this.now());
    for (const [i, { start, end }] of lines.entries()) {
      if (!this.rows[i]) {
        const box = typingBox(`第 ${i + 1} 行文字`);
        box.classList.add("text-line");
        this.root.append(box);
        this.rows[i] = { el: box, key: keyOf("", []) };
      }
      this.write(this.rows[i], this.x.slice(start, end), slice(this.b, start, end, -start));
      Object.assign(this.rows[i], { start, end });
    }
    const spare = this.rows.splice(lines.length);
    if (this.sel) this.park();
    for (const row of spare) row.el.remove();
    this.mark();
  }

  // ------------------------------------------------------------------ 选中

  /** 浏览器的光标（选中的一段）在哪里；不在这些输入框里是 null。 */
  shown() {
    const selection = getSelection();
    const row = selection.rangeCount ? this.rows.find((one) => one.el.contains(selection.anchorNode)) : null;
    if (!row || !row.el.contains(selection.focusNode)) return null;
    // 刚清空的一行，WebKit 报的还是清空以前的位置
    const inside = (node, offset) => Math.min(offset, (node.nodeType === 3 ? node.nodeValue : node.childNodes).length);
    const at = (node, offset) => Math.min(row.start + offsetIn(row.el, node, inside(node, offset)), row.end);
    return { anchor: at(selection.anchorNode, selection.anchorOffset), focus: at(selection.focusNode, selection.focusOffset) };
  }

  /** 选中从 ``anchor`` 到 ``focus``；``near``：光标要放在屏幕上的哪一行。 */
  choose(anchor, focus, near) {
    this.batch(() => {
      this.sel = { anchor, focus };
      if (near !== undefined) this.near = near;
    });
    this.column = null;
  }

  /** 选中的头尾在哪两行。自动换行的地方：选中的末尾算上一行的，光标算它原来在的那一行的。 */
  ends() {
    const [from, to] = sorted(this.sel);
    const near = this.rows[this.near];
    if (from === to && near && near.end === to && near.start <= to) return [this.near, this.near];
    const first = rowOf(this.rows, from);
    const last = rowOf(this.rows, to);
    return [first, last > first && this.rows[last - 1].end === to ? last - 1 : last];
  }

  /**
   * 把 sel 放进输入框。选中了几行时光标停在末端那一行，浏览器只选中那一行里的一段；末端在补的空行上时停在
   * 有字的那一行：接着用输入法打字，字要出现在那条线上。
   */
  park() {
    const { anchor, focus } = this.sel;
    const [first, last] = this.ends();
    let index = focus < anchor ? first : last;
    if (first !== last) {
      const [from, to] = written(this.x, focus);
      if (focus < from || focus > to) index = Math.min(Math.max(rowOf(this.rows, focus < from ? from : to), first), last);
    }
    const row = this.rows[index];
    const spots = [anchor, focus].map((at) => Math.min(Math.max(at, row.start), row.end) - row.start);
    this.wide = first === last ? null : { row, spots };
    if (document.activeElement !== row.el) row.el.focus({ preventScroll: true });
    if (!this.parked(row, spots)) {
      const [start, end] = spotsIn(row.el, spots);
      getSelection().setBaseAndExtent(...start, ...end);
    }
    if (this.thick === null || anchor !== focus || document.queryCommandState("bold") === this.thick) return;
    this.own = true;
    document.execCommand("bold");
    this.own = false;
  }

  /** 浏览器的光标已经在 ``row`` 的 ``spots`` 这一段上。 */
  parked(row, spots) {
    const now = row.el.contains(getSelection().anchorNode) ? this.shown() : null;
    return !!now && now.anchor - row.start === spots[0] && now.focus - row.start === spots[1];
  }

  /** 选中了几行：浏览器只在一个输入框里画得出选中的底色，别的行由这里画。 */
  mark() {
    this.marks.textContent = "";
    if (!this.wide) return;
    const [from, to] = this.range();
    const [first, last] = this.ends();
    const root = this.root.getBoundingClientRect();
    for (const row of this.rows.slice(first, last + 1)) {
      if (row === this.wide.row) continue;
      const box = row.el.getBoundingClientRect();
      const [left, right] = [from, to].map((at) => this.edge(row, Math.min(Math.max(at, row.start), row.end)));
      const style = { left: left - root.left, top: box.top - root.top, width: Math.max(right - left, 4), height: box.height };
      for (const key of Object.keys(style)) style[key] = `${style[key] / this.scale}px`;
      this.marks.append(el("i", { style }));
    }
  }

  /** 第 ``at`` 个字在 ``row`` 里的左边，屏幕上的 x。 */
  edge(row, at) {
    if (at > row.start) {
      const range = document.createRange();
      const [start, end] = spotsIn(row.el, [0, at - row.start]);
      range.setStart(...start);
      range.setEnd(...end);
      return range.getBoundingClientRect().right;
    }
    return row.el.getBoundingClientRect().left + this.stroke.fs * PAD_X * this.scale;
  }

  rowAt(y) {
    const { top } = this.rows[0].el.getBoundingClientRect();
    const index = Math.floor((y - top) / (rowHeight(this.stroke) * this.scale));
    return Math.min(Math.max(index, 0), this.rows.length - 1);
  }

  /** 屏幕上 x 离 ``row`` 的哪个字最近。 */
  letterAt(row, x) {
    let at = row.start;
    let best = { at, gap: Math.abs(x - this.edge(row, at)) };
    for (const letter of letters(this.x.slice(row.start, row.end))) {
      at += letter.length;
      const gap = Math.abs(x - this.edge(row, at));
      if (gap < best.gap) best = { at, gap };
    }
    return best.at;
  }

  at(x, y) {
    return this.letterAt(this.rows[this.rowAt(y)], x);
  }

  // ------------------------------------------------------------------ 笔、鼠标、键盘

  /** 笔（或者没有按键就进来的字）正在往里写，停笔以后再重排。 */
  hold() {
    this.writing = true;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.release(), HOLD_MS);
  }

  release() {
    clearTimeout(this.timer);
    this.writing = false;
    const late = this.pending;
    this.pending = false;
    if (late) this.host.typed();
    this.host.released();
  }

  onPointer(event) {
    if (this.hidden) return;
    const { type, pointerType, clientX, clientY } = event;
    const inside = type === "pointerdown" && this.root.contains(event.target);
    this.touched = performance.now();
    if (type === "pointerdown") this.keyed = false;
    if (pointerType === "pen" && (inside || this.writing)) this.hold();
    if (inside) this.column = null;
    // 光标本来就在点的地方时，浏览器不会说选中变了。手指点在选中的字上是要出菜单，不算取消
    if (inside && this.wide && !event.button && (pointerType === "mouse" || getSelection().isCollapsed)) this.narrow();
    if (inside && pointerType === "mouse" && !event.button) this.drag = { anchor: this.at(clientX, clientY), row: this.rowAt(clientY) };
    else if (type !== "pointermove") this.drag = null;
    if (!this.drag || type !== "pointermove") return;
    // 浏览器不许从一个输入框选到另一个：拖出这一行就由我们选
    if (this.wide || this.rowAt(clientY) !== this.drag.row) this.choose(this.drag.anchor, this.at(clientX, clientY));
  }

  /** 不再选中几行，只算浏览器在这一行里选中的。 */
  narrow() {
    this.wide = null;
    this.marks.textContent = "";
  }

  onSelection() {
    if (this.hidden || this.composing || this.drag || !this.wide) return;
    if (!this.parked(this.wide.row, this.wide.spots)) this.narrow();
  }

  /**
   * 系统菜单里的「全选」：浏览器只选中光标那一行，要的是整段。没有点、没有按键就来的 selectstart 只有它：菜单里的
   * 「选择」、我们自己放光标都没有这个事件（iPadOS 15.5、18.2 上看过）。事件来的时候还没选上，所以等一下再看。
   */
  onSelectStart() {
    if (this.hidden || this.composing || performance.now() - this.touched <= MENU_MS) return;
    setTimeout(() => {
      const now = this.hidden ? null : this.shown();
      const row = this.rows.find((one) => one.el === document.activeElement);
      if (now && row && now.anchor !== now.focus && Math.abs(now.anchor - now.focus) === row.end - row.start) this.host.selectAll();
    }, 0);
  }

  /** 光标在一行的开头（``by`` 是 -1）、末尾（1）：再往外就是别的行。 */
  atEdge(by) {
    const now = this.shown();
    const row = this.rows.find((one) => one.el === document.activeElement);
    return !!now && !!row && now.anchor === now.focus && now.focus === (by < 0 ? row.start : row.end);
  }

  onKey(event) {
    this.touched = performance.now();
    if (isComposing(event)) return;
    this.settle();
    this.keyed = true;
    if (!this.focused) return;
    if (!this.takeKey(event)) {
      // 光标挪去哪里由浏览器定，几行就不再选中；光标没挪动时浏览器不会说选中变了
      if (this.wide && (/^Page/.test(event.key) || (event.altKey && /^Arrow/.test(event.key)))) this.narrow();
      return;
    }
    event.preventDefault();
    event.stopImmediatePropagation();
  }

  /** 牵涉到别的行的键，做完返回 true；在一行里的留给浏览器。 */
  takeKey({ key, shiftKey, altKey, metaKey, ctrlKey }) {
    if ((key === "Home" || key === "End") && this.wide) {
      const { anchor, focus } = this.sel;
      const index = this.ends()[focus < anchor ? 0 : 1];
      const at = this.rows[index][key === "Home" ? "start" : "end"];
      this.choose(shiftKey ? anchor : at, at, index);
      return true;
    }
    const by = { Backspace: -1, ArrowLeft: -1, ArrowUp: -1, Delete: 1, ArrowRight: 1, ArrowDown: 1 }[key];
    const sel = this.wide ? this.sel : this.shown();
    if (!by || !sel) return false;
    const { anchor, focus } = sel;
    const meta = metaKey || ctrlKey;
    const stop = by < 0 ? 0 : this.x.length; // 整段的头、尾
    const go = (at, near = -1) => this.choose(shiftKey ? anchor : at, at, near);
    if (key === "Backspace" || key === "Delete") {
      if (!this.wide && !this.atEdge(by)) return false;
      if (this.wide || focus !== stop) this.host.remove(by < 0 ? "delete" : "forwardDelete");
      return true;
    }
    if (key === "ArrowUp" || key === "ArrowDown") {
      if (altKey) return false;
      if (meta) go(stop);
      else return this.moveRow(sel, by, shiftKey);
      return true;
    }
    if (!shiftKey && anchor !== focus) {
      if (!this.wide) return false;
      go(by < 0 ? Math.min(anchor, focus) : Math.max(anchor, focus));
      return true;
    }
    const row = this.wide ? this.rows[this.ends()[focus < anchor ? 0 : 1]] : this.rows.find((one) => one.el === document.activeElement);
    if (!this.wide && focus !== (by < 0 ? row.start : row.end)) return false;
    go(meta ? (by < 0 ? row.start : row.end) : step(this.x, focus, by));
    return true;
  }

  /** 上下键：到上一行、下一行里离原来那一列最近的字。最后一行再往下留给 text-tool.js（nextLine）。 */
  moveRow({ anchor, focus }, by, extend) {
    this.sel = { anchor, focus };
    this.near = this.rows.findIndex((one) => one.el === document.activeElement);
    const [first, last] = this.wide ? this.ends() : [this.near, this.near];
    const from = extend ? (focus < anchor ? first : last) : by < 0 ? first : last;
    const next = from + by;
    if (next >= this.rows.length && !extend) return false;
    const spot = extend ? focus : by < 0 ? Math.min(anchor, focus) : Math.max(anchor, focus);
    const column = this.column === null ? this.edge(this.rows[from], Math.min(spot, this.rows[from].end)) : this.column;
    const at = next < 0 ? 0 : next >= this.rows.length ? this.x.length : this.letterAt(this.rows[next], column);
    this.choose(extend ? anchor : at, at, next);
    this.column = column;
    return true;
  }
}
