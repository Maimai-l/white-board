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
//
// Mac 和触摸设备不一样的地方（this.desk，docs/backlog/025-mac-ui-excalidraw.md 第 2 步）：
//   * 字号、粗体、颜色、删除在工具下面的选项条上（mac-strip.js），不是框上方的格式条；拿着文字工具还没有框时，
//     选项条上设的是下一个新框；
//   * 打字时只有光标，拖出来的定宽框也不画边；
//   * 选中时只有四角的圆点，拖它字跟着一起放大缩小；拖左右两边改宽度，重新换行；
//   * 选择工具（lasso.js 的 deskDown）也能选中、拖动、点两下改字，选中的框还是这里的 selected。

import { el, isComposing, uid } from "/inksync/util.js";
import {
  BOLD_WEIGHT,
  PAD_X,
  PAD_Y,
  TEXT_FONT,
  baselineAt,
  fillRuns,
  isText,
  measureAuto,
  measureBreaks,
  rowHeight,
  textBBox,
  textLayout,
  textFrame,
  textLines,
  wellFormed,
} from "/inksync/text.js";
import { kindOf } from "/inksync/kinds.js";
import { reportError, reportNote } from "/inksync/report.js";
import { transformStroke } from "/inksync/selection.js";
import { strokeBBox } from "/inksync/stroke.js";
import { mergeBox, mergeText, sameBox } from "/inksync/textmerge.js";
import { SIZE_STEPS, TEXT_COLORS, TextFormatBar } from "./text-format.js";
import { firstLine, frameOn, resizedOnLine, rowsOf, ruleAt, topOn, withBlankEnds, withoutBlankEnds, written } from "./text-rules.js";

const SVG = "http://www.w3.org/2000/svg";
// 移动不到这么多屏幕像素算点了一下
const TAP_PX = 6;
// 新字在屏幕上大约多大（空白处的默认字号，见 contextStyle）
const SCREEN_TEXT_PX = 17;
// 编辑中同步的间隔（毫秒）
const DOUBLE_TAP_MS = 400; // 两下之间不超过这么久算点两下（和系统默认的双击间隔相近）
const DOUBLE_TAP_PX = 24; // 两下落点相距不超过这么远
const KEEP_CLEAR_PX = 16; // 编辑器底边和屏幕键盘之间至少留这么多
const SYNC_MS = 250;
const TEXT_KEY = "whiteboard.text";
// 一个文字框打字打到这么多个为止。只拦这台设备上新打的：几台设备写的合起来超过了照样收（models.py 的 MAX_TEXT_CHARS）
const MAX_TYPED = 20000;
const FULL_NOTICE_MS = 4000; // 说「装不下了」的提示显示多久（毫秒），这期间不再说
// 八个把手：四角、四边（n 上、s 下、w 左、e 右）
const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];
// 把手的命中半径（屏幕像素）：手指粗，鼠标准
const HANDLE_HIT = { mouse: 8, pen: 12, touch: 22 };
// Mac：离左右两边这么近按下是改宽度（屏幕像素）
const SIDE_HIT_PX = 5;
// Mac：拖角缩小时，框的对角线不短于这么多屏幕像素
const MIN_DIAGONAL_PX = 24;
// Mac：缩放、换内容停下这么久，再重算下一个新框的字号
const IDLE_MS = 150;
// 框的右边和换行的地方差不到这么多就是同一处（坐标存两位小数）
const EDGE_EPS = 0.02;
// 页面上原有的一行字，点在哪里算在这一行上：从基线往上、往下多少个字号
const LINE_UP = 0.95;
const LINE_DOWN = 0.3;
// 照旁边的字定字号：同一行左边隔这么多个字以内算近，别的方向要离这么多个字以内（按那些字自己的字号算）
const NEAR_LEFT = 20;
const NEAR_AROUND = 2;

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

/** 四档字号里的一档。「中」就是 base 本身：旁边的字是 10.5 就用 10.5，不凑成 11。 */
const stepped = (base, factor) => (factor === 1 ? base : tidy(base * factor));

/**
 * 点 (x, y) 旁边的字多大。``lines`` 是页面上原有的字，每段 ``[左, 右, 基线, 字号]``（服务端的 text_lines）。
 * 先看同一行左边最近的一段；左边没有、或者隔得远，看离得最近的一段（多半是上面或下面一行）；
 * 旁边也没有，才用同一行左边隔得远的。这一行没有字、附近也没有，返回 null。
 */
function sizeBeside(lines, x, y) {
  let left = null; // 同一行左边最近的
  let around = null; // 哪个方向都算，离得最近的
  for (const [x0, x1, base, size] of lines) {
    const dx = Math.max(x0 - x, 0, x - x1);
    const dy = Math.max(base - LINE_UP * size - y, 0, y - base - LINE_DOWN * size);
    if (!dy && x >= x0) {
      const off = Math.abs(y - (base - 0.35 * size)); // 两段一样近时，取中线离得近的
      if (!left || dx < left.gap || (dx === left.gap && off < left.off)) left = { size, gap: dx, off };
    }
    const gap = Math.hypot(dx, dy);
    if (gap <= NEAR_AROUND * size && (!around || gap < around.gap)) around = { size, gap };
  }
  const best = left && left.gap <= NEAR_LEFT * left.size ? left : around || left;
  return best && best.size;
}

/**
 * 编辑器里最后一个看得见的节点（跳过空的文字和零宽字符），不管套在几层 span、b 里面。
 */
function lastLeaf(root) {
  let node = root.lastChild;
  while (node) {
    if (node.nodeType === 3 && !node.nodeValue.replace(/\u200b/g, "")) {
      node = node.previousSibling || (node.parentNode !== root ? node.parentNode.previousSibling : null);
      continue;
    }
    if (node.nodeType === 1 && node.tagName !== "BR" && node.lastChild) {
      node = node.lastChild;
      continue;
    }
    return node;
  }
  return null;
}

/**
 * 把编辑器里的 DOM 读回字和粗体区间。不同浏览器换行的写法不一样（Chromium 在 pre-wrap 里是
 * "\n"，WebKit 可能是 <br> 或 <div>），这里都认。
 *
 * 最后那一个换行是浏览器垫着让光标所在的空行看得见的，不是字：WebKit 垫的是 <br>，而且放在最后一个
 * span、b 里面；Chromium 在 pre-wrap 里垫的是一个 "\n"（行尾回车之后是 "hello\n\n"）。以前多读出
 * 这一个换行，框就比看到的多一行、底边也拖不上去（用户 2026-12-13 截图）。反过来，打开一个以换行结尾的
 * 框时也要垫上一个（见 open），不然最后那个空行在编辑器里看不见。
 */
export function readEditor(root, visit = null) {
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
        if (visit) visit(text.length, child);
        text += value;
        continue;
      }
      if (child.nodeType !== 1) continue;
      const tag = child.tagName;
      if (tag === "BR") {
        if (visit) visit(text.length, child);
        if (child === placeholder) continue;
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
  const last = lastLeaf(root);
  const placeholder = last && last.nodeType === 1 && last.tagName === "BR" ? last : null;
  walk(root, false);
  setBold(false);
  if (!placeholder && last && last.nodeType === 3 && last.nodeValue.endsWith("\n") && text.endsWith("\n")) {
    text = text.slice(0, -1);
  }
  for (let i = bold.length - 1; i >= 0; i--) bold[i] = Math.min(bold[i], text.length);
  // 相邻的区间并起来
  const merged = [];
  for (let i = 0; i < bold.length; i += 2) {
    if (bold[i] >= bold[i + 1]) continue; // 只剩垫着的那个换行的区间
    if (merged.length && merged[merged.length - 1] === bold[i]) merged[merged.length - 1] = bold[i + 1];
    else merged.push(bold[i], bold[i + 1]);
  }
  return { text: wellFormed(text), bold: merged };
}

export class TextTool {
  constructor(app) {
    this.app = app;
    this.input = app.input;
    this.ui = app.ui;
    this.desk = !app.ui.touchDevice;
    this.active = false;
    this.drag = null;
    this.session = null;
    // Mac：在选项条上给下一个新框选好的字号、颜色；idle 是没有框时选项条显示的样子（null 表示要重算）
    this.next = {};
    this.idle = null;
    this.idleTimer = 0;
    // 页面上原有的字和答题横线（服务端的 page_marks）：{ board, pages: 原件的页 → { lines, rules }，正在取、没取到的是 null }
    this.marks = null;
    // 选中（没在编辑）的文字框 id：显示蓝框、八个把手和格式条
    this.selected = null;
    this.syncTimer = 0;
    this.composing = false;
    this.lastTap = null; // 上一次点在哪个框上、什么时候：判断点两下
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
      this.idleSoon();
      this.renderSelection();
    });
    app.on("change", () => {
      this.idleSoon();
      this.onBoardChange();
      this.renderLocks();
      if (this.selected && !this.app.state.byId.has(this.selected)) this.select(null);
      else this.renderSelection();
    });
    // 别的设备换了白板：没同步完的字先写进原来那块
    app.on("leave", () => this.finish());
    app.on("synced", () => {
      this.onBoardChange();
      // 断线时没取到的页，连上了再取
      if (this.marks) for (const [source, marks] of this.marks.pages) if (!marks) this.marks.pages.delete(source);
      if (this.active) this.loadMarksInView();
    });
    app.on("rebased", ({ id, from, to }) => {
      const session = this.session;
      if (!session || session.id !== id || !session.before) return;
      session.before = stripCache(mergeSeated(from, to, session.before));
      session.rebased = true;
    });
    app.on("merged", ({ ids }) => this.relayout(ids));
    app.on("meta", () => {
      this.next = {};
      this.idle = null;
      this.select(null);
      // 看得到的几页先取：量整份的要是先开始，它们得等一秒多
      if (this.active) this.loadMarksInView();
      if (this.active) this.loadDocSizes();
      this.auditSoon();
    });
    addEventListener("resize", () => {
      this.place();
      this.renderSelection();
      this.keepVisible();
    }, { passive: true });
    // iPad 上屏幕键盘弹出来时可见区域变矮（visualViewport），窗口本身不变
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", () => this.keepVisible(), { passive: true });
    }
    document.addEventListener("selectionchange", () => {
      if (this.session) this.renderSelection();
    });
    this.watchTaps();
  }

  loadPrefs() {
    const prefs = { color: TEXT_COLORS[0].value, step: 1 };
    try {
      const saved = JSON.parse(localStorage.getItem(TEXT_KEY) || "null");
      if (saved && /^#[0-9a-f]{6}$/i.test(saved.color)) prefs.color = saved.color.toLowerCase();
      if (saved && [0, 1, 2, 3].includes(saved.step)) prefs.step = saved.step;
      if (saved && saved.picked === true) prefs.picked = true;
      if (saved && saved.bold === true) prefs.bold = true;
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
    this.editor.style.fontFamily = TEXT_FONT;
    this.frame = el("div", { class: "text-frame", hidden: "" });
    this.locks = el("div", { class: "text-locks" });
    this.selFrame = el("div", { class: "text-selection", hidden: "" }, HANDLES.map((name) => el("i", { class: `text-handle h-${name}` })));
    this.layer = el("div", { class: "text-layer" }, [this.svg, this.locks, this.selFrame, this.frame, this.editor]);
    this.ui.root.prepend(this.layer);
    const actions = {
      size: (fs) => this.applySize(fs),
      step: (delta) => this.stepSize(delta),
      bold: () => this.toggleBold(),
      color: (value) => this.applyColor(value),
      remove: () => (this.session ? this.discard() : this.removeSelected()),
    };
    this.bar = this.desk ? this.ui.textOptions(actions) : new TextFormatBar(this.layer, actions, this.app.role !== "mac");

    const editor = this.editor;
    editor.addEventListener("beforeinput", (event) => {
      if (this.silent) {
        // WebKit 里我们自己插入带换行的字，每个换行也会走到这里：同样不让它包 <div>，粗体也不会断
        if (event.inputType !== "insertParagraph") return;
        event.preventDefault();
        document.execCommand("insertLineBreak");
        return;
      }
      const history = event.inputType === "historyUndo" || event.inputType === "historyRedo";
      if (history && this.ownsUndo) {
        // 菜单里的撤销、iPad 上的手势（⌘Z 在 keydown 里就接走了）
        event.preventDefault();
        this.step(event.inputType === "historyRedo");
        return;
      }
      if (this.spareBlanks(event)) return;
      // 回车：只换行，不让浏览器包一层 <div>
      if (event.inputType === "insertParagraph") {
        event.preventDefault();
        if (!this.fits("\n")) return;
        this.command("insertLineBreak");
      }
      // 只收纯文字：拖进来的、富文本格式都不要
      if (event.inputType === "insertFromDrop") event.preventDefault();
      if (event.inputType === "insertText" && !this.fits(event.data || "")) event.preventDefault();
    });
    editor.addEventListener("paste", (event) => {
      event.preventDefault();
      const pasted = (event.clipboardData && event.clipboardData.getData("text/plain")) || "";
      const text = pasted.replace(/\r\n?/g, "\n");
      const range = text && this.trimmed();
      if (range) select(editor, ...range);
      if (text && this.fits(text)) this.insertRows(text);
    });
    for (const type of ["copy", "cut"]) editor.addEventListener(type, (event) => this.copyWritten(event));
    editor.addEventListener("input", () => this.onInput());
    editor.addEventListener("compositionstart", () => {
      const range = this.trimmed();
      if (range) select(editor, ...range);
      this.composing = true;
    });
    editor.addEventListener("compositionend", (event) => {
      this.composing = false;
      this.trimComposed(event.data || "");
      this.onInput();
    });
    editor.addEventListener("keydown", (event) => {
      if (isComposing(event)) return;
      const meta = event.metaKey || event.ctrlKey;
      if (event.key === "Escape") {
        // Esc：结束编辑，框留在选中的样子（Excalidraw 也是这样）
        event.preventDefault();
        this.finish(true);
      } else if (meta && (event.key === "=" || event.key === "+")) {
        event.preventDefault();
        this.stepSize(1);
      } else if (meta && event.key === "-") {
        event.preventDefault();
        this.stepSize(-1);
      } else if (meta && event.key.toLowerCase() === "b") {
        event.preventDefault();
        this.toggleBold();
      } else if (meta && this.ownsUndo && ["z", "y"].includes(event.key.toLowerCase())) {
        event.preventDefault();
        this.step(event.shiftKey || event.key.toLowerCase() === "y");
      } else if (meta && event.key.toLowerCase() === "a" && this.session && this.session.stroke.lh) {
        event.preventDefault();
        this.selectWritten();
      } else if (!meta && !event.shiftKey && !event.altKey && event.key === "ArrowDown") {
        if (this.nextLine()) event.preventDefault();
      }
    });
    editor.addEventListener("focusout", (event) => {
      // 焦点去了格式条之类自己的东西不算结束；去了别处（点了工具栏、切了窗口里的别的输入框）就结束
      const next = event.relatedTarget;
      if (next && this.layer.contains(next)) return;
      setTimeout(() => {
        if (this.drag && this.drag.mode === "line") return; // 正按在同一排的另一条横线上，松手接着写
        if (this.session && document.activeElement !== this.editor && !this.layer.contains(document.activeElement)) {
          // Mac：点了界面上别的东西，框留在选中的样子（写完才显示框），换成笔、橡皮时再取消
          this.finish(this.desk);
        }
      }, 0);
    });
  }

  // ------------------------------------------------------------------ 开关

  /** 「更多」里的文字工具开关（每台设备自己的）。关掉时收起正在编辑或选中的框；已有的字照常画出来。 */
  setEnabled(on) {
    this.enabled = !!on;
    if (this.enabled) return;
    if (this.active) this.setActive(false);
    else if (this.desk) {
      // 拿着选择工具时关掉：选中、正在改的框也收起来
      this.finish();
      this.select(null);
    }
  }

  /** ``keep``：换成选择工具时，正在改的、选中的那个框留在选中的样子（Mac）。 */
  setActive(on, keep = false) {
    this.active = !!on && this.enabled !== false;
    this.next = {};
    this.idle = null;
    // 看得到的几页先取：量整份的要是先开始，它们得等一秒多
    if (this.active) this.loadMarksInView();
    if (this.active) this.loadDocSizes();
    if (!this.active) {
      this.cancelDrag();
      this.finish(keep);
      if (!keep) this.select(null);
    }
    this.layer.classList.toggle("is-active", this.active);
    this.renderSelection();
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

  /**
   * 新框的字号和颜色从周围已有的东西来，按这个顺序（docs/backlog/023-text-editing.md「默认字号」）：
   *   1. 接着写：从一段已有文字的下面或右边开始（隔不到一行半），字号和颜色都跟它一样；
   *   2. 文档板的页面上：旁边的字的字号（sizeBeside）；附近没有字、扫描页，用这一页正文的字号
   *      （服务端从文字层量，扫描页按行高估）；
   *   3. 手写笔记旁边：附近手写字的高度；
   *   4. 空白的地方：按当前缩放，新字在屏幕上大约 17 点。
   * 2 到 4 是「中」那一档，再乘上次选的档（小、中、大、特大）。
   * 返回 ``{ fs, color }``，color 为 null 时由 defaultColor 决定。
   */
  contextStyle(point, excludeId = null) {
    const follow = this.continuing(point, excludeId);
    if (follow) return { fs: follow.fs, color: follow.color, base: follow.fs };
    const base = this.sizeNear(point) || this.contextBase(point);
    return { fs: stepped(base, SIZE_STEPS[this.prefs.step]), color: null, base };
  }

  /** Mac 选项条上没有框时显示的样子：下一个新框会用的字号、颜色、粗体。 */
  idleState() {
    if (!this.idle) {
      const base = this.contextBase(this.app.viewCenter());
      this.idle = {
        fs: this.next.fs || stepped(base, SIZE_STEPS[this.prefs.step]),
        presets: SIZE_STEPS.map((factor) => stepped(base, factor)),
        color: this.next.color || (this.prefs.picked ? this.prefs.color : TEXT_COLORS[0].value),
        bold: !!this.prefs.bold,
        removable: false,
        idle: true,
      };
    }
    return { ...this.idle, scale: this.scale };
  }

  /** 缩放、平移、内容变了：停下来之后按新的样子重算一次（每一帧都算的话，笔迹多的白板会卡）。 */
  idleSoon() {
    if (!this.active) return;
    clearTimeout(this.idleTimer);
    this.idleTimer = setTimeout(() => {
      if (this.active) this.loadMarksInView();
      if (!this.desk) return;
      this.idle = null;
      if (this.active && !this.session && !this.selected) this.renderSelection();
    }, IDLE_MS);
  }

  /** 不看点在哪一行时「中」那一档的字号：文档板正文、附近手写、按缩放，依次往下找。 */
  contextBase(point) {
    return this.pageSize(point) || this.handwritingSize(point) || tidy(SCREEN_TEXT_PX / this.scale);
  }

  /** 1. 接着写：point 在哪个文字框的正下方（一行半以内）或右边（三个字以内）。 */
  continuing(point, excludeId) {
    const [x, y] = point;
    let best = null;
    let bestD = Infinity;
    for (const stroke of this.app.state.near(x, y, x, y, 400 / this.scale)) {
      if (!isText(stroke) || stroke.id === excludeId || !stroke.x) continue;
      const b = textBBox(stroke);
      const fs = stroke.fs || 18;
      const lh = rowHeight(stroke);
      let d = Infinity;
      if (y >= b.y1 - fs * PAD_Y && y <= b.y1 + 1.5 * lh && x >= b.x0 - 2 * fs && x <= b.x1) d = y - b.y1;
      else if (x >= b.x1 - fs * PAD_X && x <= b.x1 + 3 * fs && y >= b.y0 && y <= b.y1) d = x - b.x1;
      if (d < bestD) {
        best = stroke;
        bestD = d;
      }
    }
    return best;
  }

  /** 2. 文档板的页面上，point 旁边原有的字多大；附近没有字、还没取回来是 null。 */
  sizeNear(point) {
    const page = this.app.docPageNear(point);
    const marks = page && this.marksOn(page);
    if (!marks) return null;
    const sheet = this.sheetOf(page);
    const size = sizeBeside(marks.lines, point[0] - sheet.x, point[1] - sheet.y);
    return size === null ? null : Math.round(size * 2) / 2;
  }

  sheetOf(page) {
    return this.app.state.layers.filter((layer) => layer.sheet)[page.index];
  }

  /** 文档板第 page.index 页是原件的第几页；空白页、图片是 null。 */
  sourceOf(page) {
    const { doc } = this.app.state.meta.data;
    if (doc.type !== "pdf" || page.blank) return null;
    return doc.src ? doc.src[page.index] : page.index;
  }

  /** 这一页上原有的字和横线；空白页、图片什么都没有，还没取回来是 null。 */
  marksOn(page) {
    const source = this.sourceOf(page);
    if (source === null) return { lines: [], rules: [] };
    return (this.marks && this.marks.board === this.app.state.id && this.marks.pages.get(source)) || null;
  }

  /**
   * 屏幕上看得到的页（上、中、下三处）的字和横线先取回来，点下去时就不用等。一页一页地取：几百页的文档
   * 一次全取有几 MB，还要等十几秒。
   */
  loadMarksInView() {
    const { viewW, viewH } = this.app.renderer;
    for (const at of [0.5, 0, 1]) this.loadMarks(this.app.docPageNear(this.app.viewport.toWorld(viewW / 2, viewH * at)));
  }

  async loadMarks(page) {
    const source = page ? this.sourceOf(page) : null;
    if (source === null) return;
    const board = this.app.state.id;
    if (!this.marks || this.marks.board !== board) this.marks = { board, pages: new Map() };
    const { pages } = this.marks;
    if (pages.has(source)) return;
    pages.set(source, null);
    try {
      const response = await fetch(`/api/doc/${encodeURIComponent(board)}/${source}/text`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const { lines = [], rules = [] } = await response.json(); // 旧的服务端不给横线
      pages.set(source, { lines, rules });
      this.onMeasured();
    } catch (err) {
      // 取不到就用整页的字号，写字不受影响；重新连上以后再取
      reportError("text-tool.loadMarks", err);
    }
  }

  /** 页面上的字刚量好：正在打的字换行的地方、刚点出来还没打字的框的字号和位置，可能要跟着变。 */
  onMeasured() {
    const { session } = this;
    if (!session) return;
    const empty = session.clicked && !this.composing && !session.sent && !this.current().x;
    const fs = empty && (session.picked || this.contextStyle(session.clicked).fs);
    const landing = empty && this.landing(session.clicked, fs);
    // 还没打字，但先选了粗体、字号的：点的是横线就照样坐上去
    if (landing && (landing.rule || !session.touched)) {
      const bold = session.touched ? this.boldState(session.stroke) : null;
      if (this.writeOn(landing.rule)) return;
      const { aw, lh, ...stroke } = session.stroke;
      session.seated = !!landing.rule;
      this.put({ ...stroke, fs, ...landing.shape });
      session.auto = !!session.stroke.aw;
      this.startBold();
      if (bold !== null) this.keepBold(bold);
      this.renderSelection();
    } else if (session.touched) {
      if (session.auto) this.onInput();
    } else if (session.before && session.stroke.lh && !this.composing) {
      this.put(this.kept()); // 这时才知道这一排有几条线
    }
  }

  // ------------------------------------------------------------------ 答题横线（text-rules.js）

  /** point 所在那一页的 ``{ sheet, marks }``；不是文档板、还没取回来是 null。 */
  marksNear(point) {
    const page = this.app.docPageNear(point);
    const marks = page && this.marksOn(page);
    return marks ? { sheet: this.sheetOf(page), marks } : null;
  }

  /** 点一下出来的字放在哪里：``rule`` 是坐在哪条横线上（没有是 null），``shape`` 是框的 ``p`` 和 ``lh`` 或 ``aw``。 */
  landing(point, fs) {
    const near = this.marksNear(point);
    const found = near && ruleAt(near.marks, point[0] - near.sheet.x, point[1] - near.sheet.y, fs);
    if (!found) return { rule: null, shape: { p: this.clickedFrame(point, fs), aw: 1 } };
    const { x, y } = near.sheet;
    const rule = { ...found, left: found.left + x, right: found.right + x, ys: found.ys.map((at) => at + y) };
    if (rule.gap) return { rule, shape: frameOn(rule, fs) };
    const p = this.clickedFrame([Math.min(Math.max(point[0], rule.left), rule.right), point[1]], fs);
    const top = topOn(rule.ys[rule.index], { fs });
    return { rule, shape: { p: [p[0], top, 0, p[3], top + p[4] - p[1], 0], aw: 1 } };
  }

  /** 这一排横线上已经有一个文字框：接着它写到 ``rule`` 的那条线，返回 true。点的那条在两个框中间时接上面的。 */
  writeOn(rule) {
    if (!rule || !rule.gap) return false;
    let best = null;
    const reach = [rule.left, rule.ys[0] - rule.gap, rule.right, rule.ys[rule.ys.length - 1] + rule.gap];
    for (const stroke of this.app.state.near(...reach, 0)) {
      const first = isText(stroke) ? firstLine(stroke, rule) : null;
      if (first === null) continue;
      const row = rule.index - first; // 点的是它的第几行
      const away = row < 0 ? 1000 - row : row - rowsOf(stroke);
      if (!best || away < best.away) best = { stroke, row, away };
    }
    if (!best) return false;
    const other = this.lockedBy(best.stroke.id);
    if (other) {
      this.finish();
      this.ui.message(`${other.label} 正在编辑这个文字框`, "info", 2500);
      return true;
    }
    this.open({ ...best.stroke }, best.stroke, null);
    this.goToLine(rule.index);
    return true;
  }

  /** 正在写的框坐在哪一排横线上，第一行是第几条；不在横线上是 null。 */
  ruleUnder(stroke) {
    if (!stroke.lh) return null;
    const middle = [(stroke.p[0] + stroke.p[3]) / 2, stroke.p[1] + baselineAt(stroke)];
    const near = this.marksNear(middle);
    if (!near) return null;
    const { x, y } = near.sheet;
    const local = { ...stroke, p: stroke.p.map((value, i) => value - [x, y, 0][i % 3]) };
    for (const [left, right, ...ys] of near.marks.rules) {
      const first = firstLine(local, { left, right, ys, gap: stroke.lh });
      if (first !== null && ys.length > 1) return { left: left + x, right: right + x, ys: ys.map((at) => at + y), first };
    }
    return null;
  }

  /** 这一排的第 ``index`` 条横线上写着别的文字框。 */
  taken(rule, index, id) {
    const y = rule.ys[index];
    return this.app.state.near(rule.left, y - 1, rule.right, y - 1, 0).some((stroke) => {
      if (!isText(stroke) || stroke.id === id) return false;
      const b = textBBox(stroke);
      return b.x0 < rule.right && b.x1 > rule.left && b.y0 < y - 1 && b.y1 > y - 1;
    });
  }

  /** 坐在一排横线上的框，上面、下面各有几条空线能接着写（碰到别的框为止）：编辑器里补成空行。 */
  blanksAround(stroke) {
    const rule = this.ruleUnder(stroke);
    if (!rule) return [0, 0];
    let above = 0;
    while (above < rule.first && rule.first - above <= rule.ys.length && !this.taken(rule, rule.first - above - 1, stroke.id)) above += 1;
    const end = rule.first + rowsOf(stroke);
    let below = 0;
    while (end + below < rule.ys.length && end + below >= 0 && !this.taken(rule, end + below, stroke.id)) below += 1;
    return [above, below];
  }

  /**
   * 把一个框（存下来的样子）放进编辑器，返回上面补了几个空行。光标在原来的字上不动；``caretOf`` 是字的位置
   * 怎么换算（合并之后）。
   */
  put(stroke, caretOf = (at) => at) {
    const { session } = this;
    const plain = !stroke.lh && !session.stroke.lh;
    const [from, to] = written(session.stroke.x, this.caret());
    const range = selectionIn(this.editor);
    const [above, below] = this.blanksAround(stroke);
    session.stroke = withBlankEnds(stroke, above, below);
    session.rows = rowsEach(session.stroke);
    const { x, b } = session.stroke;
    if (!session.seen || x !== session.seen.x || String(b || "") !== String(session.seen.b || "")) {
      // 别的设备的改动合进来了、补的空行变了：以前记的那几步对不上了
      Object.assign(session, { seen: { x, b }, past: [], future: [] });
    }
    this.fill(session.stroke);
    this.place();
    if (!range) return above;
    if (plain) {
      select(this.editor, ...range.map(caretOf)); // 没有补的空行，开头的空行也是字
      return above;
    }
    const end = above + stroke.x.length;
    const moved = range.map((at) => {
      if (at < from) return Math.max(0, above - (from - at));
      return at > to ? Math.min(session.stroke.x.length, end + at - to) : above + caretOf(at - from);
    });
    select(this.editor, ...moved);
    return above;
  }

  /** 编辑器里光标在第几个字，不在编辑器里是 0。 */
  caret() {
    const range = selectionIn(this.editor);
    return range ? range[0] : 0;
  }

  /** 编辑器里的字现在该存成什么样：横线上的框去掉头尾补的空行。 */
  kept() {
    const now = this.current();
    return now.lh ? withoutBlankEnds(now, this.caret()) : now;
  }

  /** 编辑器里排成的每一行 ``{ start, end }``。 */
  rows() {
    return linesOf(this.current());
  }

  /** 编辑中光标挪到这一排的第 ``index`` 条横线。那里写着别的框、不是这一排的返回 false。 */
  goToLine(index) {
    const { session } = this;
    const rule = this.ruleUnder(session.stroke);
    if (!rule || index < rule.first || index >= rule.ys.length) return false;
    const rows = this.rows();
    const row = index - rule.first;
    const count = row - rows.length + 1; // 删过字的话，最后几条线可能不在编辑器里了
    if (count <= 0) {
      const { end } = rows[row];
      select(this.editor, end, end);
      this.keepVisible();
      return true;
    }
    if (this.taken(rule, index, session.id)) return false;
    if (!this.fits("\n".repeat(count))) return true;
    const last = session.stroke.x.length;
    select(this.editor, last, last);
    this.command("insertText", "\n".repeat(count));
    return true;
  }

  /** 编辑中点了同一排的另一条横线，是第几条；不是返回 null。 */
  lineAt(point) {
    const { session } = this;
    const rule = session && this.ruleUnder(session.stroke);
    const hit = rule && this.landing(point, session.stroke.fs).rule;
    return hit && Math.abs(hit.left - rule.left) < 0.1 && Math.abs(hit.ys[0] - rule.ys[0]) < 0.1 ? { index: hit.index } : null;
  }

  /** 向下键：光标在编辑器的最后一行，这一排下面还有横线就过去。返回 false 时照浏览器的来。 */
  nextLine() {
    const rule = this.session && this.ruleUnder(this.session.stroke);
    const range = rule && selectionIn(this.editor);
    if (!range || range[0] !== range[1]) return false;
    const rows = this.rows();
    const row = rowOf(rows, range[0]);
    return row === rows.length - 1 && this.goToLine(rule.first + row + 1);
  }

  /** 横线上多排出来几行（回车、粘贴、写满了）：光标所在的那一段下面紧接着的空行让出来，再下面的字留在原来的线上。返回有没有多出来。 */
  makeRoom() {
    const { session } = this;
    const before = session.rows;
    session.rows = rowsEach(session.stroke);
    const sum = (rows) => rows.reduce((total, n) => total + n, 0);
    const grown = sum(session.rows) - sum(before);
    if (grown <= 0) return false;
    const range = selectionIn(this.editor);
    const { x } = session.stroke;
    const end = range ? x.indexOf("\n", range[1]) : -1;
    const room = end < 0 ? 0 : Math.min(grown, /^\n*/.exec(x.slice(end + 1))[0].length);
    if (!room) return true;
    const bold = this.boldState(session.stroke);
    select(this.editor, end, end + room);
    this.quiet(() => document.execCommand("delete"));
    select(this.editor, ...range);
    this.keepBold(bold);
    session.stroke = this.current();
    session.rows = rowsEach(session.stroke);
    return true;
  }

  // 横线上的框自己记撤销，不用浏览器的：一次输入还会让掉下面的空行（makeRoom），浏览器把它记成另外一步，
  // WebKit 撤销时干脆不退它，下面的答案就错一条线。每一步记着改之前、改之后编辑器里的样子 { x, b, at }。

  get ownsUndo() {
    return !!(this.session && this.session.stroke.lh);
  }

  /** 编辑器里的字变了，记一步；``edit``：这次输入改的是哪一段（editBetween）。接着上一个字打（删）的算同一步，排满一行另起一步。 */
  remember(edit, wrapped) {
    const { session } = this;
    const { seen, past } = session;
    const { x, b } = session.stroke;
    // 回车以后让掉一个空行，字和原来一样，只有光标下来了：也是一步
    if (!wrapped && x === seen.x && String(b || "") === String(seen.b || "")) return;
    const { from, gone, came } = edit;
    const range = selectionIn(this.editor);
    const to = { x, b, at: range ? range[1] : x.length };
    session.seen = to;
    session.future = [];
    const single = gone.length + came.length === 1 && gone !== "\n" && came !== "\n";
    const kind = single ? (came ? "type" : "erase") : "";
    const last = past[past.length - 1];
    if (last && kind && last.kind === kind && last.to.at === from + gone.length) last.to = to;
    else past.push({ from: { ...seen, at: from + gone.length }, to, kind });
    if (wrapped) this.closeStep();
  }

  /** 接下来打的字另起一步。 */
  closeStep() {
    const { past } = this.session;
    if (past.length) past[past.length - 1].kind = "";
  }

  /** 横线上的框撤销、重做一步。 */
  step(redo) {
    const { session } = this;
    const one = (redo ? session.future : session.past).pop();
    if (!one) return;
    (redo ? session.past : session.future).push(one);
    this.closeStep();
    const { x, b, at } = redo ? one.to : one.from;
    session.stroke = { ...session.stroke, x };
    if (b) session.stroke.b = b;
    else delete session.stroke.b;
    session.seen = { x, b };
    session.rows = rowsEach(session.stroke);
    this.fill(session.stroke);
    select(this.editor, at, at);
    this.place();
    this.onInput();
  }

  /**
   * 横线上的框里选中了一段：编辑器补的头尾空行不算，只留有字的那一段（全是空行就收成光标）。
   * 不用收、不是横线上的框返回 null。
   */
  trimmed() {
    const { stroke } = this.session || {};
    const range = stroke && stroke.lh ? selectionIn(this.editor) : null;
    if (!range || range[0] === range[1]) return null;
    const [from, to] = written(stroke.x, range[0]);
    const start = Math.max(range[0], from);
    const end = Math.min(range[1], to);
    if (start === range[0] && end === range[1]) return null;
    return start < end ? [start, end] : [range[0], range[0]];
  }

  /** 横线上的框全选：只选有字的那一段。 */
  selectWritten() {
    const [from, to] = written(this.session.stroke.x, this.caret());
    if (from < to) select(this.editor, from, to);
  }

  /** 换掉、删掉选中的一段之前：补的空行不能一起没了，不然字会跑到这一排的第一条线上。返回 true 表示这次输入已经做完了。 */
  spareBlanks(event) {
    const range = this.composing ? null : this.trimmed();
    if (!range) return false;
    select(this.editor, ...range);
    if (event.inputType.startsWith("delete")) {
      event.preventDefault();
      if (range[0] < range[1]) this.command("delete");
      return true;
    }
    if (event.inputType !== "insertText" || !event.data) return false;
    event.preventDefault();
    if (this.fits(event.data)) this.command("insertText", event.data);
    return true;
  }

  /** 拷贝、剪切横线上的框：剪贴板里不带补的空行。 */
  copyWritten(event) {
    const range = this.trimmed();
    if (!range || !event.clipboardData) return;
    event.preventDefault();
    if (range[0] === range[1]) return;
    event.clipboardData.setData("text/plain", this.session.stroke.x.slice(...range));
    if (event.type !== "cut") return;
    select(this.editor, ...range);
    this.command("delete");
  }

  /**
   * 在光标处插入 ``text``。横线上的框一行一行地插：光标后面还有补的空行，整段交给浏览器的话，它会把中间几行包进 <div>，
   * 丢掉粗体。没有 ``lh`` 的框整段插，浏览器撤销一次就退掉。
   */
  insertRows(text) {
    if (!this.session.stroke.lh || !text.includes("\n")) {
      this.command("insertText", text);
      return;
    }
    const bold = this.boldState(this.session.stroke);
    this.quiet(() => {
      for (const [i, row] of text.split("\n").entries()) {
        if (i) document.execCommand("insertLineBreak");
        this.keepBold(bold);
        if (row) document.execCommand("insertText", false, row);
      }
    });
    this.onInput();
    this.keepBold(bold);
  }

  /** 做一次编辑，``onInput`` 等做完了再走一次：浏览器不许在 execCommand 引起的事件里再调 execCommand。 */
  command(name, value) {
    const bold = this.session.stroke.lh && this.boldState(this.session.stroke);
    this.quiet(() => document.execCommand(name, false, value));
    this.onInput();
    if (this.session.stroke.lh) this.keepBold(bold);
  }

  quiet(run) {
    const { silent } = this;
    this.silent = true;
    try {
      run();
    } finally {
      this.silent = silent;
    }
  }

  /** 2. 文档板这一页正文的字号（没有、空白页、还没量好都是 null）。 */
  pageSize(point) {
    const page = this.app.docPageNear(point);
    return page ? this.bodyOf(page, "sizes") : null;
  }

  /** 文档板第 page.index 页正文的 ``what``：sizes 是字号，rights 是正文写到离页面左边多远。 */
  bodyOf(page, what) {
    const known = this.docSizes && this.docSizes.board === this.app.state.id ? this.docSizes[what] : null;
    const value = known ? known[page.index] : null;
    return Number.isFinite(value) && value > 0 ? value : null;
  }

  /** 先把文档板每页正文的字号、右边缘取回来（选文字工具、选中文字框、换白板时），打字时就不用等。 */
  async loadDocSizes() {
    const board = this.app.state.id;
    const doc = this.app.state.meta && this.app.state.meta.data && this.app.state.meta.data.doc;
    if (!board || !doc || (this.docSizes && this.docSizes.board === board && this.docSizes.pages === doc.pages)) return;
    this.docSizes = { board, pages: doc.pages, sizes: null, rights: null };
    try {
      const response = await fetch(`/api/doc/${encodeURIComponent(board)}/text-sizes`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const { sizes, rights } = await response.json();
      if (this.docSizes && this.docSizes.board === board) {
        this.docSizes.sizes = Array.isArray(sizes) ? sizes : null;
        this.docSizes.rights = Array.isArray(rights) ? rights : null;
        this.onMeasured();
      }
      this.idleSoon();
    } catch (err) {
      // 量不到就按缩放定字号，写字不受影响；记下来方便查
      reportError("text-tool.loadDocSizes", err);
    }
  }

  // ------------------------------------------------------------------ 写到哪里换行

  /**
   * 从白板上 (x, y) 开始写、字号 fs 的字，最右写到哪个 x（docs/backlog/040-text-wrap-on-pages.md）。
   * 有正文的页写到正文的右边缘，和旁边的字对齐；点在正文右边（剩下不到两个字）、页上没有正文、笔记，
   * 写到纸边，留半个字。四向延伸的白板没有边，返回 null。
   */
  rightEdge([x, y], fs) {
    const { limits } = this.app.state;
    const page = this.app.docPageNear([x, y]);
    const sheet = page ? this.sheetOf(page) : null;
    const paper = sheet ? sheet.x + sheet.width : limits ? limits.x1 : Infinity;
    if (!Number.isFinite(paper)) return null;
    const edge = paper - fs / 2;
    const right = page ? this.bodyOf(page, "rights") : null;
    const body = right === null ? edge : Math.min(sheet.x + right, edge);
    return body - x >= 2 * fs ? body : edge;
  }

  /** 自动宽度的框最右到哪里（比最后一个字多一截留白），没有边的白板是 null。 */
  frameEdge(stroke) {
    const { p, fs } = stroke;
    const right = this.rightEdge([p[0] + fs * PAD_X, p[1] + fs], fs);
    return right === null ? null : right + fs * PAD_X;
  }

  /**
   * 这个框是不是点一下打出来的：宽度跟着字走，到了右边换行。换过行的存成定宽的框（``p``、``br``，旧版本照样画得对），
   * 所以按形状认：右边正好在换行的地方，也没有拖得比字高。挪过、拖过大小的就是普通的定宽框。
   */
  isAuto(stroke) {
    if (stroke.aw) return true;
    if (stroke.lh) return false; // 答题横线上的框和横线一样宽
    const edge = this.frameEdge(stroke);
    return edge !== null && Math.abs(stroke.p[3] - edge) < EDGE_EPS && stroke.p[4] <= bottomOf(stroke) + EDGE_EPS;
  }

  /** 点一下打出来的字现在的框：一行放得下就和字一样宽，放不下就到右边为止，剩下不到两个字宽时往左挪。 */
  fit(stroke) {
    const next = withBreaks({ ...stroke, aw: 1 });
    const edge = this.frameEdge(next);
    if (edge === null || next.p[3] <= edge + EDGE_EPS) return next;
    delete next.aw;
    next.p = [Math.min(next.p[0], edge - narrowest(next.fs)), next.p[1], 0, edge, next.p[4], 0];
    return next;
  }

  /** 量好再存。``auto``：这是点一下打出来的字，先看放不放得下。 */
  laidOut(stroke, auto) {
    if (!auto) return withBreaks(stroke);
    const next = this.fit(stroke);
    if (next.aw) return next;
    const wrapped = withBreaks(next);
    wrapped.p[4] = bottomOf(wrapped);
    return wrapped;
  }

  /**
   * 3. 附近手写字的高度：point 周围一块地方里的笔画，去掉横线、长线和小点，剩下的高度取中位数。
   * 至少三笔才算（一两笔可能是画的图）。
   */
  handwritingSize(point) {
    const unit = SCREEN_TEXT_PX / this.scale;
    const [x, y] = point;
    const heights = [];
    for (const stroke of this.app.state.near(x - 12 * unit, y - 3 * unit, x + 12 * unit, y + 3 * unit, 0)) {
      if (!kindOf(stroke).traced || stroke.tool === "highlighter") continue;
      const b = strokeBBox(stroke);
      const w = b.x1 - b.x0;
      const h = b.y1 - b.y0;
      if (h < 0.3 * unit || h > 4 * unit || w > 6 * h) continue;
      heights.push(h);
    }
    if (heights.length < 3) return null;
    heights.sort((a, b) => a - b);
    return tidy(heights[Math.floor(heights.length / 2)]);
  }

  /**
   * 新框的颜色：自己选过颜色就用选过的；没选过时看底下：深色（深色幻灯片、照片暗处）用白字，否则黑字。
   */
  defaultColor(point) {
    if (this.prefs.picked) return this.prefs.color;
    return this.darkUnder(point) ? "#ffffff" : TEXT_COLORS[0].value;
  }

  /** point 底下的画面是不是深色：在画布上取几点算亮度。 */
  darkUnder(point) {
    try {
      const canvas = this.app.renderer.base;
      const ctx = canvas.getContext("2d");
      const [sx, sy] = this.app.viewport.toScreen(point[0], point[1]);
      const ratio = canvas.width / Math.max(1, this.app.renderer.viewW);
      let sum = 0;
      let count = 0;
      for (const dx of [-20, 0, 20]) {
        for (const dy of [-8, 0, 8]) {
          const px = Math.round((sx + dx) * ratio);
          const py = Math.round((sy + dy) * ratio);
          if (px < 0 || py < 0 || px >= canvas.width || py >= canvas.height) continue;
          const [r, g, b] = ctx.getImageData(px, py, 1, 1).data;
          sum += (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
          count += 1;
        }
      }
      return count > 0 && sum / count < 0.42;
    } catch (err) {
      // 忽略：读不到画面（例如画布被跨域图片污染）就按浅色底，用黑字
      return false;
    }
  }

  // ------------------------------------------------------------------ 画没画出来

  /** 白板载入、画完第一帧之后查一次文字框画没画出来（auditDrawn）。 */
  auditSoon() {
    const board = this.app.state.id;
    let frames = 0;
    const wait = () => {
      if (this.app.state.id !== board) return;
      const r = this.app.renderer;
      if ((r.fullDirty || r.dirty) && frames++ < 120) {
        requestAnimationFrame(wait);
        return;
      }
      this.auditDrawn();
    };
    requestAnimationFrame(wait);
  }

  /**
   * 屏幕上的文字框有没有真的画在画布上：在框里数和字同色的像素。有没画出来的就记进 Mac 的日志，
   * 带上那几个框的数据。用户 2026-12-13 报 iPad（iPadOS 15）上先有的文字框不显示，Chromium 和
   * 桌面 WebKit 里都重现不出来，只能靠真机上的这条记录。返回没画出来的框的 id。
   */
  auditDrawn() {
    const texts = this.app.state.strokes.filter(isText);
    if (!texts.length) return [];
    const r = this.app.renderer;
    const missing = [];
    let inView = 0;
    try {
      const canvas = r.base;
      const ctx = canvas.getContext("2d");
      const ratio = canvas.width / Math.max(1, r.viewW);
      for (const stroke of texts) {
        if (!(stroke.x || "").trim()) continue;
        const box = textBBox(stroke);
        const [ax, ay] = this.app.viewport.toScreen(box.x0, box.y0);
        const [bx, by] = this.app.viewport.toScreen(box.x1, box.y1);
        const x0 = Math.round(ax * ratio);
        const y0 = Math.round(ay * ratio);
        const x1 = Math.round(bx * ratio);
        const y1 = Math.round(by * ratio);
        // 只查整个在屏幕上的框：露出一角的框，露出的那一条里可能本来就没有字
        if (x0 < 0 || y0 < 0 || x1 > canvas.width || y1 > canvas.height || x1 - x0 < 4 || y1 - y0 < 4) continue;
        inView += 1;
        const want = parseInt((stroke.color || "#1b1b1f").slice(1), 16);
        const [wr, wg, wb] = [(want >> 16) & 255, (want >> 8) & 255, want & 255];
        const data = ctx.getImageData(x0, y0, x1 - x0, y1 - y0).data;
        let hits = 0;
        for (let i = 0; i < data.length && hits < 3; i += 4) {
          if (Math.abs(data[i] - wr) + Math.abs(data[i + 1] - wg) + Math.abs(data[i + 2] - wb) < 60) hits += 1;
        }
        if (hits < 3) missing.push(stroke);
      }
    } catch (err) {
      reportError("text-tool.auditDrawn 读不了画布", { message: String(err && err.message ? err.message : err) });
      return [];
    }
    if (missing.length) {
      reportNote("载入白板后有文字框没画出来", {
        board: this.app.state.id,
        texts: texts.length,
        inView,
        missing: missing.length,
        hidden: r.hidden ? r.hidden.size : 0,
        boxes: missing.slice(0, 3).map((s) => ({
          id: s.id,
          len: (s.x || "").length,
          fs: s.fs,
          p: s.p,
          color: s.color,
          aw: s.aw || 0,
          br: (s.br || []).length,
          layout: s._layout ? s._layout.lines.length : null,
          hid: r.hidden.has(s.id),
        })),
      });
    }
    return missing.map((s) => s.id);
  }

  // ------------------------------------------------------------------ 指针

  onDown(event) {
    // 关掉文字工具时输入层可能还留着这个接管（「更多」里的开关不走换工具）：不是文字工具就不接
    if (!this.active || !this.canEdit()) return false;
    // 手指（没开手指书写）：拖动照常平移白板，点一下由 watchTaps 处理
    if (event.pointerType === "touch" && !this.input.fingerDraw) return false;
    const from = [event.clientX, event.clientY];
    const type = event.pointerType;
    const line = this.lineAt(this.toWorld(...from));
    if (line) {
      this.drag = { mode: "line", from, type, line };
      return true;
    }
    if (this.session) {
      // 编辑中点了编辑器外面：先结束这次编辑，这一下不新建
      this.finish();
      this.drag = { mode: "none", from, type };
      return true;
    }
    const at = this.toWorld(from[0], from[1]);
    if (this.press(event, this.textAt(at[0], at[1]))) return true;
    if (this.selected) {
      // 选着一个框时点空白处：只是取消选中，不新建
      this.select(null);
      this.drag = { mode: "none", from, type };
      return true;
    }
    this.drag = { mode: "create", from, start: at, end: at, type, moved: false };
    return true;
  }

  /**
   * 按在选中框的把手上（改大小），或者按在文字框 ``hit`` 上：点一下选中，点两下改字，拖动是挪框。
   * 都不是就返回 false。Mac 的选择工具也走这里（lasso.js 的 deskDown）。
   */
  press(event, hit) {
    if (this.enabled === false) return false;
    const from = [event.clientX, event.clientY];
    const type = event.pointerType;
    const selected = this.selectedStroke();
    const handle = selected ? this.handleAt(from[0], from[1], type) : null;
    if (handle) {
      this.drag = { mode: "resize", handle, from, type, moved: false, original: stripCache(selected) };
      return true;
    }
    const at = this.toWorld(from[0], from[1]);
    // 选中的框里压着别的东西：拖的还是选中的这个框
    const target = this.desk && selected && !(hit && isText(hit)) && this.contains(selected, at) ? selected : hit;
    if (!target || !isText(target)) return false;
    this.drag = { mode: "press", from, type, start: at, moved: false, original: stripCache(target) };
    if (this.desk && !this.lockedBy(target.id)) this.select(target.id);
    return true;
  }

  contains(stroke, [x, y]) {
    const b = textBBox(stroke);
    return x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1;
  }

  onMove(event) {
    const drag = this.drag;
    if (!drag || drag.mode === "none" || drag.mode === "line") return;
    const at = [event.clientX, event.clientY];
    if (Math.hypot(at[0] - drag.from[0], at[1] - drag.from[1]) >= TAP_PX) drag.moved = true;
    if (!drag.moved) return;
    const world = this.toWorld(at[0], at[1]);
    if (drag.mode === "create") {
      drag.end = world;
      this.renderDraft();
      return;
    }
    if (drag.mode === "press") {
      if (this.lockedBy(drag.original.id)) return; // 别的设备正在改的框不让挪
      drag.mode = "move";
      this.select(drag.original.id);
    }
    if (drag.mode === "move") {
      const dx = world[0] - drag.start[0];
      const dy = world[1] - drag.start[1];
      drag.next = moved(drag.original, dx, dy);
    } else if (drag.mode === "resize") {
      const corner = drag.handle.length === 2;
      if (this.desk && this.lockedBy(drag.original.id)) return;
      if (this.desk && corner) drag.next = scaled(drag.original, drag.handle, world, MIN_DIAGONAL_PX / this.scale);
      else drag.next = resized(drag.original, drag.handle, world);
    }
    this.preview(drag.next);
  }

  onEnd(event) {
    const drag = this.drag;
    this.drag = null;
    this.hideDraft();
    if (!drag || drag.mode === "none") return;
    if (drag.mode === "line") {
      this.writeLine(drag.line);
      return;
    }
    if (drag.mode === "create") {
      if (!drag.moved) this.tap(drag.from[0], drag.from[1]);
      else this.create(drag.start, drag.end);
      return;
    }
    if (drag.mode === "press") {
      this.tap(drag.from[0], drag.from[1]);
      return;
    }
    if (this.desk && !drag.moved && this.contains(drag.original, this.toWorld(...drag.from))) {
      // 点在框的边上，没有拖：和点在字上一样
      this.tap(drag.from[0], drag.from[1]);
      return;
    }
    this.lastTap = null; // 拖过之后再点一下不算点两下
    if (!drag.moved || !drag.next) return;
    // 松手：先把本机的放回原样，再整个换成新的（发 update、记一步撤销）
    this.app.state.update([{ ...drag.original }]);
    // 整个放大缩小的定宽框分行不变，不用重新量（量出来差一点点，行就断在别处了）
    const same = !drag.next.aw && drag.next.fs !== drag.original.fs;
    this.app.updateStrokes([same ? stripCache(drag.next) : withBreaks(drag.next)]);
    this.select(drag.original.id);
  }

  /** 拖动、改大小的过程中只改本机（不发、不记撤销），松手时一次发出去。 */
  preview(stroke) {
    if (!stroke) return;
    this.app.state.update([{ ...stroke }]);
    this.app.renderer.requestFull();
    this.renderSelection();
  }

  /** 编辑中点了同一排的另一条横线（lineAt）：接着写，过不去就结束编辑。 */
  writeLine({ index }) {
    if (!this.session) return;
    this.editor.focus({ preventScroll: true });
    if (!this.goToLine(index)) this.finish();
  }

  /**
   * 点了一下。点在文字框上：第一下选中（显示边框、把手和格式条，可以拖），同一个框很快再点一下
   * 才改字，和 Keynote、Excalidraw 一样。点在空白处：放一个新框（选着框时只取消选中）。
   * 别的设备正在改的框不让进。
   */
  tap(clientX, clientY) {
    const point = this.toWorld(clientX, clientY);
    const hit = this.textAt(point[0], point[1]);
    const last = this.lastTap;
    const now = performance.now();
    this.lastTap = null;
    if (!hit) {
      // 拿着别的工具时手指点空白处只取消选中，不新建框
      if (this.selected) this.select(null);
      else if (this.active) this.create(point, null);
      return;
    }
    const twice =
      last && last.id === hit.id && now - last.at < DOUBLE_TAP_MS && Math.hypot(clientX - last.x, clientY - last.y) < DOUBLE_TAP_PX;
    if (!twice) {
      this.select(hit.id);
      this.lastTap = { id: hit.id, at: now, x: clientX, y: clientY };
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
   * 没有第二根手指，就当点了一下。拿着任何工具都算（用户 2026-12-21：手指至少要能选中文字框、删掉它），
   * 只是拿着别的工具时点空白处不新建框。
   */
  watchTaps() {
    let tap = null;
    addEventListener(
      "pointerdown",
      (event) => {
        if (!this.input.stage.contains(event.target)) return;
        if (event.pointerType !== "touch") {
          // 拿着别的工具用笔或鼠标在白板上落下：手指选中的框到此为止，这一下照常写字
          // （Mac 的选择工具自己管选中了什么，见 lasso.js 的 deskDown）
          const picking = this.desk && this.app.lasso.active;
          if (!this.active && !picking && this.selected && !this.session) this.select(null);
          return;
        }
        if (this.input.fingerDraw || this.enabled === false) return;
        if (!this.active && this.app.lasso && this.app.lasso.hits(event.clientX, event.clientY, "touch")) return;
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
        if (!quick || this.input.fingerDraw || this.enabled === false || !this.canEdit()) return;
        const line = this.lineAt(this.toWorld(x, y));
        if (line) this.writeLine(line);
        else if (this.session) this.finish();
        else this.tap(x, y);
      },
      true
    );
    addEventListener("pointercancel", () => (tap = null), true);
  }

  cancelDrag() {
    const drag = this.drag;
    this.drag = null;
    this.hideDraft();
    if (drag && drag.original && drag.next) {
      this.app.state.update([{ ...drag.original }]);
      this.app.renderer.requestFull();
      this.renderSelection();
    }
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
   * 新建文字框。``end`` 为空（点了一下）或拖得太小：在点的地方放一个默认宽度、一行高的框；
   * 点在答题横线上就坐在线上，这一排已经写着的接着写。
   * 拖出来的框比一行字还矮：字缩小到放得下；框再大字也不变大。
   */
  create(start, end) {
    const style = this.contextStyle(start);
    const picked = this.next.fs || null;
    // Mac：刚在选项条上选好的，比跟着旁边的字走更要紧；只管这一个框
    if (this.next.fs) style.fs = this.next.fs;
    if (this.next.color) style.color = this.next.color;
    this.next = {};
    this.idle = null;
    let fs = style.fs;
    let landing;
    const clicked = !end || Math.abs(end[0] - start[0]) < narrowest(fs);
    if (clicked) {
      // 点一下（或拖得太小）：自动宽度的字，像 Excalidraw 一样只有光标没有框，字往右长，
      // 按回车或者写到页面右边（fit）才换行
      landing = this.landing(start, fs);
      if (this.writeOn(landing.rule)) return;
    } else {
      const [x0, x1] = [Math.min(start[0], end[0]), Math.max(start[0], end[0])];
      const [y0, y1] = [Math.min(start[1], end[1]), Math.max(start[1], end[1])];
      const room = (y1 - y0) / (rowHeight({ fs: 1 }) + 2 * PAD_Y);
      if (room < fs) fs = tidy(Math.max(1, room));
      landing = { rule: null, shape: { p: [x0, y0, 0, x1, y1, 0] } };
    }
    const stroke = {
      id: uid(12),
      tool: "text",
      color: style.color || this.defaultColor(start),
      w: 1,
      x: "",
      fs,
      dev: this.app.role,
      ...landing.shape,
    };
    this.open(stroke, null, null);
    if (!clicked) return;
    // 这一页的字还没取回来：先照整页的字号开始，取回来再换（onMeasured）
    Object.assign(this.session, { clicked: start, picked, seated: !!landing.rule });
    this.loadMarks(this.app.docPageNear(start));
  }

  /** 点一下出来的空框（``p``）：光标落在点的地方，第一行字的左边和中间对着这一点。 */
  clickedFrame([x, y], fs) {
    const height = rowHeight({ fs }) + 2 * fs * PAD_Y;
    const y0 = y - height / 2;
    let x0 = x - fs * PAD_X;
    const edge = this.frameEdge({ p: [x0, y0], fs });
    if (edge !== null) x0 = Math.min(x0, edge - narrowest(fs)); // 太靠右：往左挪到放得下两个字
    return [x0, y0, 0, x0 + 2 * fs * PAD_X + 1, y0 + height, 0];
  }

  /** 编辑已有的文字框，光标放在点的地方。 */
  edit(stroke, clientPoint) {
    this.open({ ...stroke }, { ...stroke }, clientPoint);
  }

  open(stroke, before, clientPoint) {
    this.finish();
    this.select(null);
    this.session = {
      id: stroke.id,
      stroke,
      before: before ? stripCache(before) : null,
      sent: !!before,
      base: before ? stripCache(before) : null, // 编辑器里的字是从白板上这个样子改出来的，见 rebase
      auto: this.isAuto(stroke), // 宽度跟着字走，到页面右边换行
      rows: [], // 每一段（回车分开的）排成几行，见 makeRoom
      seen: null, // 上一次输入之后编辑器里的字和粗体；past、future：能撤销、重做的（只有横线上的框用），见 remember
      past: [],
      future: [],
      touched: false, // 改过没有：以前写出页面的字，只是点进来看看不重新排
    };
    this.loadDocSizes();
    this.app.renderer.setHidden([stroke.id]);
    const editor = this.editor;
    editor.hidden = false;
    const above = this.put(stroke);
    editor.focus({ preventScroll: true });
    this.placeCaret(clientPoint, above + stroke.x.length);
    this.startBold();
    this.renderSelection();
    this.keepVisible();
    this.app.emit("textediting", { id: stroke.id });
  }

  /** Mac：选项条上先选了粗体，新框从粗体写起。 */
  startBold() {
    const { before, stroke } = this.session;
    if (this.desk && !before && this.prefs.bold && !this.boldState(stroke)) this.quiet(() => document.execCommand("bold"));
  }

  /** 重新选了光标以后，接下来打的字还照原来的粗细：浏览器把「接着打粗体」记在光标上，一挪就没了。 */
  keepBold(bold) {
    if (bold !== this.boldState(this.session.stroke)) this.quiet(() => document.execCommand("bold"));
  }

  fill(stroke) {
    fillRuns(this.editor, stroke);
    // 以换行结尾的字：最后一个空行要垫一个 <br> 才看得见（readEditor 读的时候不算它）
    if ((stroke.x || "").endsWith("\n")) this.editor.append(document.createElement("br"));
  }

  /** 光标放在点的地方；没有就放在字的后面，``end`` 是第几个字。 */
  placeCaret(clientPoint, end) {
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
    if (!range && this.session.stroke.lh) {
      select(this.editor, end, end); // 横线上的框，字的后面还有空着的线
      return;
    }
    if (!range) {
      range = document.createRange();
      range.selectNodeContents(this.editor);
      range.collapse(false);
    }
    selection.removeAllRanges();
    selection.addRange(range);
  }

  /**
   * 正在编辑的字别被屏幕键盘（或者变矮的窗口）挡住：编辑器的底边低于可见区域时把白板往上推，
   * 推到底边露出来为止，但不把顶边推出去。字多了往下长时也走这里。
   */
  keepVisible() {
    if (!this.session || this.editor.hidden) return;
    const view = window.visualViewport;
    const top = view ? view.offsetTop : 0;
    const height = view ? view.height : window.innerHeight;
    const rect = this.rowsOnScreen(true);
    const overflow = rect.bottom - (top + height - KEEP_CLEAR_PX);
    if (overflow <= 0) return;
    const room = rect.top - (top + KEEP_CLEAR_PX);
    const shift = Math.min(overflow, Math.max(0, room));
    if (shift <= 0) return;
    this.app.viewport.panBy(0, -shift);
    this.app.renderer.requestFull();
    this.place();
    this.renderSelection();
  }

  /** 正在写的那几行在屏幕上从哪到哪。横线上的编辑器盖着一整排，只算写着字的和光标所在的行；``caret``：只要光标那一行。 */
  rowsOnScreen(caret = false) {
    const rect = this.editor.getBoundingClientRect();
    const { stroke } = this.session;
    if (!stroke.lh) return rect;
    const at = this.caret();
    const [from, to] = written(stroke.x, at);
    const rows = this.rows();
    const spots = (caret ? [at] : [from, to, at]).map((spot) => rowOf(rows, spot));
    const y = (row) => rect.top + (stroke.fs * PAD_Y + row * rowHeight(stroke)) * this.scale;
    return { left: rect.left, top: y(Math.min(...spots)), bottom: y(Math.max(...spots) + 1) };
  }

  /** 编辑器摆到框的位置：排版用世界单位，整体按当前缩放变换。 */
  place() {
    const session = this.session;
    if (!session) return;
    const stroke = session.stroke;
    const frame = textFrame(stroke);
    const fs = stroke.fs;
    const root = this.layer.getBoundingClientRect();
    // 浏览器把一行里的基线凑成整数，差的这一点挪回来：横线上的字写完不跳
    const nudge = stroke.lh || session.seated ? baselineAt(stroke) - fs * PAD_Y - shownBaseline(stroke) : 0;
    const [left, top] = this.toClient(frame.x0, frame.y0 + nudge);
    const style = this.editor.style;
    // 自动宽度：编辑器跟着字变宽，不换行；定宽的框：宽度是框的宽度，字在里面换行
    style.width = stroke.aw ? "max-content" : `${frame.x1 - frame.x0}px`;
    style.minWidth = stroke.aw ? `${2 * fs * PAD_X + 2}px` : "";
    style.whiteSpace = stroke.aw ? "pre" : "pre-wrap";
    style.minHeight = session.auto ? "" : `${frame.y1 - frame.y0}px`;
    style.fontSize = `${fs}px`;
    style.lineHeight = `${rowHeight(stroke)}px`;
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
    if (this.desk || session.auto || session.stroke.lh) {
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

  /** 在光标处放进 ``added`` 还装不装得下；装不下就说一声，一个字都不放（只放一半的话看不出少了什么）。 */
  fits(added) {
    const { text } = readEditor(this.editor);
    if (text.length + added.length <= MAX_TYPED) return true;
    const [from, to] = selectionIn(this.editor) || [0, 0];
    const count = (part) => Array.from(part).length;
    if (count(text) - count(text.slice(from, to)) + count(added) <= MAX_TYPED) return true;
    if (!this.fullNotice) {
      this.fullNotice = setTimeout(() => (this.fullNotice = 0), FULL_NOTICE_MS);
      this.ui.message(`文字框最多可输入 ${MAX_TYPED} 个字`, "info", FULL_NOTICE_MS);
    }
    return false;
  }

  /** 输入法选好的字拦不住，装不下时把刚选的这些拿掉。 */
  trimComposed(word) {
    const at = selectionIn(this.editor);
    if (!word || !at || this.fits("")) return;
    select(this.editor, at[0] - word.length, at[0]);
    document.execCommand("delete");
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
    if (!session || this.silent) return;
    session.touched = true;
    session.stroke = this.current();
    if (session.stroke.lh && !this.composing) {
      const edit = editBetween(session.seen.x, session.stroke.x, this.caret());
      this.remember(edit, this.makeRoom());
    }
    if (session.auto) {
      // 组字时也跟着排：在这次按键画出来之前就换好行，字不会先冲出页面再跳回来
      session.stroke = this.fit(session.stroke);
      this.place();
    } else {
      this.placeFrame();
    }
    this.renderSelection();
    this.keepVisible();
    if (this.composing) return; // 拼音还没选字：只在本机显示
    if (this.syncTimer) return;
    this.syncTimer = setTimeout(() => {
      this.syncTimer = 0;
      this.sync();
    }, SYNC_MS);
  }

  /** 把编辑中的字发出去（不记撤销）。空的新框还没发过，就先不发。 */
  sync() {
    this.rebase();
    const session = this.session;
    if (!session || this.composing) return;
    const stroke = this.laidOut(this.kept(), session.auto);
    if (!stroke.x && !session.sent) return;
    const first = !session.sent;
    session.sent = true;
    if (!stroke.lh) session.stroke = stroke;
    session.base = stroke;
    this.app.previewStrokes([stroke]);
    if (first) this.app.emit("textediting", { id: stroke.id }); // 新框发出去了：报给别的设备
  }

  /** 刚打的字不等 ``SYNC_MS``，马上发（页面可能要没了）。还在编辑。 */
  flush() {
    if (!this.syncTimer) return;
    clearTimeout(this.syncTimer);
    this.syncTimer = 0;
    this.sync();
  }

  /** 结束编辑：空的删掉；改了的记一步撤销。``keepSelected``：结束后框留在选中的样子（按 Esc）。 */
  finish(keepSelected = false) {
    const session = this.session;
    if (!session) return;
    clearTimeout(this.syncTimer);
    this.syncTimer = 0;
    this.composing = false;
    this.rebase();
    let final = session.stroke;
    try {
      final = this.laidOut(this.kept(), session.auto && session.touched);
    } catch (err) {
      reportError("text-tool.read", err);
    }
    this.session = null;
    try {
      const exists = this.app.state.byId.has(session.id);
      if (session.before && !session.touched) {
        // 只是点进来看看：什么都不发
      } else if (!final.x) {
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
      this.select(keepSelected && this.app.state.byId.has(session.id) ? session.id : null);
    }
  }

  /** Mac 选项条上的删除，正在打字：连框一起扔掉（以前就有的框记一步撤销）。 */
  discard() {
    if (!this.session) return;
    this.editor.textContent = "";
    this.session.touched = true; // 没打过字也要删，不能当成只是点进来看看
    this.finish();
  }

  /**
   * 正在编辑的框，白板上的那份变了（断线期间别人改过，连上之后合进来的）：把变了的地方并进编辑器。
   * 光标留在原来那个字的后面；正在选字的拼音先不动，选完再并。
   */
  rebase() {
    const session = this.session;
    const now = session && session.base ? this.app.state.byId.get(session.id) : null;
    if (!now || this.composing || sameBox(session.base, now)) return;
    const mine = this.kept();
    const { base } = session;
    const next = mergeSeated(base, now, mine);
    // 撤销只退回这台写的
    if (session.before && !session.rebased) session.before = stripCache(mergeSeated(base, now, session.before));
    session.rebased = false;
    // 别人拖过大小的，照他拖的宽度换行
    const width = ({ p }) => p[3] - p[0];
    const kept = Math.abs(width(base) - width(now)) < EDGE_EPS || this.isAuto(now);
    session.auto = !!next.aw || (session.auto && kept);
    session.base = stripCache(now);
    const touched = !sameBox(next, now);
    const keys = next.lh || mine.lh ? ["x", "fs", "lh"] : ["x"]; // 横线上的框，字号变了补的空行也会变
    const same = keys.every((key) => (next[key] || "") === (mine[key] || "")) && String(next.b || "") === String(mine.b || "");
    if (same) {
      // 字没变，只是挪了地方、换了颜色：编辑器里的字不重填，浏览器的撤销还能用
      const shown = this.current();
      session.stroke = { ...next, x: shown.x, p: shown.p.map((value, i) => value + next.p[i] - mine.p[i]) };
      if (shown.b) session.stroke.b = shown.b;
      this.place();
    } else this.put(next, mergeText(base, now, mine).caret);
    this.renderSelection();
    if (touched) this.onInput();
  }

  /**
   * 合并出来的字，框的大小、换行的位置要量过字才知道，服务端量不了：由改它的这台量好再发一次。
   */
  relayout(ids) {
    const fixed = [];
    for (const id of ids) {
      const stroke = this.app.state.byId.get(id);
      if (!stroke || !isText(stroke) || (this.session && this.session.id === id)) continue;
      const next = withBreaks(stroke);
      if (sameBox(next, stroke) && String(next.br || "") === String(stroke.br || "")) continue;
      fixed.push(this.laidOut(stroke, this.isAuto(stroke)));
    }
    if (fixed.length) this.app.previewStrokes(fixed);
  }

  /** 收起编辑器，不写回任何东西。 */
  closeEditor() {
    clearTimeout(this.syncTimer);
    this.syncTimer = 0;
    this.session = null;
    this.editor.hidden = true;
    this.editor.textContent = "";
    this.frame.hidden = true;
    this.app.renderer.setHidden([]);
    this.app.emit("textediting", { id: null });
  }

  /**
   * 白板变了。别的设备删掉了正在编辑的框：不再编辑，也不把它加回来；还有没发出去的字时留着，当成新框再发。
   */
  onBoardChange() {
    const session = this.session;
    if (!session || !session.sent) return;
    if (this.app.state.byId.has(session.id)) this.rebase();
    else if (session.base && this.kept().x === (session.base.x || "")) this.closeEditor();
    else this.onInput();
  }

  /**
   * 选中文字框（没在编辑）时的键：⌫ 删除、回车改字、Esc 取消选中、⌘B 粗体、⌘+ ⌘− 改字号。
   * 处理了返回 true，白板的快捷键就不再管这一下。
   */
  onKey(event) {
    const stroke = this.selectedStroke();
    if (!stroke || this.session) return false;
    const meta = event.metaKey || event.ctrlKey;
    if (event.key === "Backspace" || event.key === "Delete") {
      event.preventDefault();
      this.removeSelected();
      return true;
    }
    const clip = meta && !event.shiftKey && !event.altKey ? { x: "cut", c: "copy", d: "duplicate" }[event.key.toLowerCase()] : null;
    if (clip) {
      event.preventDefault();
      this.clipboardAction(clip, stroke);
      return true;
    }
    if (event.key === "Enter" && !meta) {
      event.preventDefault();
      if (!this.lockedBy(stroke.id)) this.edit(stroke, null);
      return true;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      this.select(null);
      return true;
    }
    if (meta && event.key.toLowerCase() === "b") {
      event.preventDefault();
      this.toggleBold();
      return true;
    }
    if (meta && (event.key === "=" || event.key === "+")) {
      event.preventDefault();
      this.stepSize(1);
      return true;
    }
    if (meta && event.key === "-") {
      event.preventDefault();
      this.stepSize(-1);
      return true;
    }
    return false;
  }

  // ------------------------------------------------------------------ 删除、右键

  /** 删除选中的框（格式条上的垃圾桶、⌫、右键的删除）。别的设备正在改的框不删。 */
  removeSelected() {
    const stroke = this.selectedStroke();
    if (!stroke || this.lockedBy(stroke.id)) return;
    this.select(null);
    this.app.deleteStrokes([stroke.id]);
  }

  /** 剪切、拷贝、复制一个框：和套索共用剪贴板，套索拷的笔迹和这里拷的字粘贴时一样。 */
  clipboardAction(action, stroke) {
    const lasso = this.app.lasso;
    if (!lasso) return;
    if (lasso.missing) {
      this.ui.message("无法拷贝", "close", 3000); // 剪贴板在套索那里：剪切也不做，不然字就没了
      return;
    }
    if (action === "copy" || action === "cut") lasso.copyStrokes([stroke]);
    if (action === "cut") {
      if (this.lockedBy(stroke.id)) return;
      this.select(null);
      this.app.deleteStrokes([stroke.id]);
    }
    if (action === "duplicate") {
      const ids = lasso.duplicateStrokes([stroke]);
      if (ids.length && (this.active || (this.desk && lasso.active))) this.select(ids[0]);
    }
  }

  /**
   * Mac 上右键点一个文字框：编辑文字、剪切、拷贝、复制、删除。用什么工具都能点（用户 2026-12-17：
   * 对文字右键没有反应）；关掉了文字工具时不管。返回 null 表示这里没有字。
   */
  contextItems(clientX, clientY) {
    if (this.enabled === false || !this.canEdit()) return null;
    const stroke = this.textAt(...this.toWorld(clientX, clientY));
    if (!stroke) return null;
    const locked = !!this.lockedBy(stroke.id);
    const pick = () => {
      // Mac 的选择工具自己就能选中、改字，不用换成文字工具
      if (!(this.desk && this.app.lasso.active)) this.app.ui.tools.select("text");
      this.select(stroke.id);
    };
    return [
      { label: "编辑文字", shortcut: "↩", disabled: locked, onSelect: () => (pick(), this.edit(stroke, null)) },
      "-",
      { label: "剪切", shortcut: "⌘X", disabled: locked, onSelect: () => this.clipboardAction("cut", stroke) },
      { label: "拷贝", shortcut: "⌘C", onSelect: () => this.clipboardAction("copy", stroke) },
      { label: "复制", shortcut: "⌘D", onSelect: () => this.clipboardAction("duplicate", stroke) },
      "-",
      { label: "删除", shortcut: "⌫", disabled: locked, onSelect: () => (this.select(stroke.id), this.removeSelected()) },
    ];
  }

  // ------------------------------------------------------------------ 选中

  selectedStroke() {
    return this.selected ? this.app.state.byId.get(this.selected) || null : null;
  }

  select(id) {
    this.selected = id || null;
    if (this.selected) this.loadDocSizes();
    if (!this.selected) this.bar.closeMenu();
    // 同一时间只有一处选中：文字框的细框，或者选择工具的选区
    else if (this.desk && this.app.lasso.selection) this.app.lasso.clear();
    this.renderSelection();
  }

  /** 屏幕上 (clientX, clientY) 落在选中框的哪个把手上，没有就是 null。 */
  handleAt(clientX, clientY, type) {
    const stroke = this.selectedStroke();
    if (!stroke) return null;
    const b = textBBox(stroke);
    const [x0, y0] = this.toClient(b.x0, b.y0);
    const [x1, y1] = this.toClient(b.x1, b.y1);
    const mx = (x0 + x1) / 2;
    const my = (y0 + y1) / 2;
    if (this.desk && type !== "touch") return deskHandle(clientX, clientY, x0, y0, x1, y1, HANDLE_HIT[type] || HANDLE_HIT.mouse);
    const spots = { nw: [x0, y0], n: [mx, y0], ne: [x1, y0], e: [x1, my], se: [x1, y1], s: [mx, y1], sw: [x0, y1], w: [x0, my] };
    const reach = HANDLE_HIT[type] || HANDLE_HIT.mouse;
    let best = null;
    let bestD = Infinity;
    for (const [name, [x, y]] of Object.entries(spots)) {
      const d = Math.hypot(clientX - x, clientY - y);
      if (d <= reach && d < bestD) {
        best = name;
        bestD = d;
      }
    }
    return best;
  }

  /** 蓝框、把手（选中时）和格式条（选中或编辑时）摆到位。 */
  renderSelection() {
    const root = this.layer.getBoundingClientRect();
    const stroke = this.session ? null : this.selectedStroke();
    if (stroke) {
      const b = textBBox(stroke);
      const [x0, y0] = this.toClient(b.x0, b.y0);
      const [x1, y1] = this.toClient(b.x1, b.y1);
      Object.assign(this.selFrame.style, {
        left: `${x0 - root.left}px`,
        top: `${y0 - root.top}px`,
        width: `${x1 - x0}px`,
        height: `${y1 - y0}px`,
      });
      this.selFrame.hidden = false;
    } else {
      this.selFrame.hidden = true;
    }
    const target = this.session ? this.session.stroke : stroke;
    // 拿着别的工具时手指也能选中框（watchTaps），格式条照样出来，删除按钮在上面
    if (!target) {
      // Mac：拿着文字工具还没有框，选项条上是下一个新框的样子
      if (this.desk && this.active) this.bar.show(null, this.idleState());
      else this.bar.hide();
      return;
    }
    let rect;
    if (this.session) {
      const r = this.rowsOnScreen();
      rect = { left: r.left - root.left, top: r.top - root.top, bottom: r.bottom - root.top };
    } else {
      const b = textBBox(target);
      const [x0, y0] = this.toClient(b.x0, b.y0);
      const [, y1] = this.toClient(b.x1, b.y1);
      rect = { left: x0 - root.left, top: y0 - root.top, bottom: y1 - root.top };
    }
    this.bar.show(rect, {
      fs: target.fs,
      presets: this.presets(),
      scale: this.scale,
      color: target.color,
      bold: this.boldState(target),
      removable: (this.desk || !this.session) && !this.lockedBy(target.id),
    });
  }

  /** 粗体按钮亮不亮：编辑中看光标处（或选中的字），选中的框看是不是整段都是粗体。 */
  boldState(stroke) {
    if (this.session) {
      try {
        return document.queryCommandState("bold");
      } catch (err) {
        // 忽略：浏览器不支持查询时按钮显示成没按下，粗体照样能切换
        return false;
      }
    }
    const b = stroke.b || [];
    return !!stroke.x && b.length === 2 && b[0] === 0 && b[1] === stroke.x.length;
  }

  // ------------------------------------------------------------------ 格式

  /** 字号菜单里的四档（世界单位）：中那一档是这个框所在的地方新建框会用的字号。 */
  presets() {
    const target = this.session ? this.kept() : this.selectedStroke();
    // 没有框时和 idleState 一样看整页；有框时看第一行字开头的地方，和点下去时一样
    const point = target ? [target.p[0] + target.fs * PAD_X, target.p[1] + baselineAt(target) - 0.35 * target.fs] : this.app.viewCenter();
    const base = (target && this.sizeNear(point)) || this.contextBase(point);
    return SIZE_STEPS.map((factor) => stepped(base, factor));
  }

  /** 改整个框：编辑中改编辑器里的那份（结束编辑时一起记撤销），选中时直接改（记一步撤销）。 */
  changeBox(patch) {
    if (this.session) {
      const { stroke, seated } = this.session;
      if (patch.fs) this.session.picked = patch.fs;
      if (patch.fs && stroke.lh) this.put({ ...resizedOnLine(this.kept(), patch.fs), ...patch });
      else this.session.stroke = { ...(patch.fs && seated ? resizedOnLine(stroke, patch.fs) : stroke), ...patch };
      this.place();
      this.onInput();
      return;
    }
    const stroke = this.selectedStroke();
    if (!stroke || this.lockedBy(stroke.id)) return;
    const from = patch.fs && stroke.lh ? resizedOnLine(stroke, patch.fs) : stroke;
    this.app.updateStrokes([this.laidOut({ ...stripCache(from), ...patch }, !!patch.fs && this.isAuto(stroke))]);
    this.renderSelection();
  }

  applySize(fs) {
    const step = this.presets().findIndex((size) => Math.abs(size - fs) < 0.01);
    if (step >= 0) {
      this.prefs.step = step;
      this.savePrefs();
    }
    if (this.setNext({ fs })) return;
    this.changeBox({ fs });
  }

  /** Mac 上没有框时改的是下一个新框。返回 false 表示有框，该改框。 */
  setNext(patch) {
    if (!this.desk || !this.active || this.session || this.selectedStroke()) return false;
    Object.assign(this.next, patch);
    this.idle = null;
    this.renderSelection();
    return true;
  }

  /** 放大、缩小一档：跳到比现在大（小）的下一档；已经是最大（小）的就按 1.25 倍再走。 */
  stepSize(delta) {
    const target = this.session ? this.session.stroke : this.selectedStroke() || (this.desk && this.active ? this.idleState() : null);
    if (!target) return;
    const fs = target.fs;
    const presets = this.presets();
    let next = delta > 0 ? presets.find((size) => size > fs + 0.01) : [...presets].reverse().find((size) => size < fs - 0.01);
    if (next === undefined) next = tidy(delta > 0 ? fs * 1.25 : fs / 1.25);
    this.applySize(Math.max(1, next));
  }

  applyColor(value) {
    this.prefs.color = value;
    this.prefs.picked = true;
    this.savePrefs();
    if (this.setNext({ color: value })) return;
    this.changeBox({ color: value });
  }

  /** 粗体：编辑中只管选中的字（没选字时管接下来打的字）；选中的框整段切换。 */
  toggleBold() {
    if (this.session) {
      this.closeStep();
      document.execCommand("bold");
      this.onInput();
      return;
    }
    const stroke = this.selectedStroke();
    if (!stroke && this.desk && this.active) {
      this.prefs.bold = !this.prefs.bold;
      this.savePrefs();
      this.setNext({});
      return;
    }
    if (!stroke || !stroke.x) return;
    const all = this.boldState(stroke);
    const patch = all ? { b: undefined } : { b: [0, stroke.x.length] };
    const next = { ...stripCache(stroke), ...patch };
    if (!next.b) delete next.b;
    if (this.lockedBy(stroke.id)) return;
    this.app.updateStrokes([this.laidOut(next, this.isAuto(stroke))]);
    this.renderSelection();
  }
}

/** 选中的一段在字里的起止位置；光标不在编辑器里时返回 null。 */
function selectionIn(root) {
  const selection = getSelection();
  if (!selection.rangeCount) return null;
  const range = selection.getRangeAt(0);
  if (!root.contains(range.startContainer) || !root.contains(range.endContainer)) return null;
  return [[range.startContainer, range.startOffset], [range.endContainer, range.endOffset]].map(([node, offset]) => {
    const head = document.createRange();
    head.setStart(root, 0);
    head.setEnd(node, offset);
    const copy = document.createElement("div");
    copy.append(head.cloneContents(), "\u0001"); // 垫在后面：末尾的换行不会被当成占位的
    return readEditor(copy).text.indexOf("\u0001");
  });
}

/** 选中编辑器里 [start, end) 这一段。位置和 readEditor 一样数：换行有 ``\n``、``<br>``、浏览器另起的 ``<div>`` 几种写法。 */
function select(root, start, end) {
  const range = document.createRange();
  range.selectNodeContents(root);
  range.collapse(false);
  let from = null;
  let to = null;
  readEditor(root, (at, node) => {
    const text = node.nodeType === 3;
    const spot = (offset) => (text ? [node, offset - at] : [node.parentNode, [...node.parentNode.childNodes].indexOf(node)]);
    const last = at + (text ? node.nodeValue.length : 0);
    if (!from && start >= at && start <= last) from = spot(start);
    if (!to && end >= at && end <= last) to = spot(end);
  });
  if (from) range.setStart(...from);
  if (to) range.setEnd(...to);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

const shownBaselines = new Map();

/** 这个字号、行距的一行字，编辑器里的基线离行的上边多远（量出来的）。 */
function shownBaseline(stroke) {
  const key = `${stroke.fs}/${rowHeight(stroke)}`;
  if (!shownBaselines.has(key)) {
    // 没有内容的 inline-block 底边坐在基线上
    const mark = el("span", { style: { display: "inline-block" } });
    const row = el("div", { text: "国", style: { position: "fixed", visibility: "hidden", fontFamily: TEXT_FONT } });
    Object.assign(row.style, { fontSize: `${stroke.fs}px`, lineHeight: `${rowHeight(stroke)}px` });
    row.append(mark);
    document.body.append(row);
    shownBaselines.set(key, mark.getBoundingClientRect().bottom - row.getBoundingClientRect().top);
    row.remove();
  }
  return shownBaselines.get(key);
}

/**
 * ``was`` 改成了 ``now``，改的是哪一段：从第 ``from`` 个字起，``gone`` 换成了 ``came``。``at``：改完光标在哪里，
 * 一样的字挨在一起时靠它分清改的是哪一个。
 */
function editBetween(was, now, at) {
  let tail = 0;
  while (tail < now.length - at && tail < was.length && was[was.length - 1 - tail] === now[now.length - 1 - tail]) tail += 1;
  const most = Math.min(was.length, now.length) - tail;
  let from = 0;
  while (from < most && was[from] === now[from]) from += 1;
  return { from, gone: was.slice(from, was.length - tail), came: now.slice(from, now.length - tail) };
}

/** 第 ``at`` 个字在 ``rows`` 的第几行。 */
function rowOf(rows, at) {
  return rows.filter(({ start }) => start <= at).length - 1;
}

let measured = { key: "", lines: [] };

/** 排成的每一行 ``{ start, end }``。按一次键要问好几遍，字多的时候量一遍要十几毫秒，所以记着上一次的。 */
function linesOf(stroke) {
  const key = JSON.stringify([stroke.x, stroke.b, stroke.fs, stroke.aw, stroke.p[3] - stroke.p[0]]);
  if (measured.key !== key) measured = { key, lines: textLines(withBreaks(stroke)) };
  return measured.lines;
}

/** 每一段（回车分开的）排成几行。 */
function rowsEach(stroke) {
  const rows = [0];
  for (const { start } of linesOf(stroke)) {
    if (start && stroke.x[start - 1] === "\n") rows.push(0);
    rows[rows.length - 1] += 1;
  }
  return rows;
}

/** 框最窄多宽：放得下两个字。 */
function narrowest(fs) {
  return 2 * fs + 2 * fs * PAD_X;
}

/** 字写到哪里（世界坐标的 y），不管框拖得有多高。 */
function bottomOf(stroke) {
  const [x0, y0, , x1] = stroke.p;
  return textLayout({ ...stripCache(stroke), p: [x0, y0, 0, x1, y0, 0] }).bottom;
}

/** 平移一个文字框。 */
function moved(stroke, dx, dy) {
  const p = stroke.p;
  return { ...stroke, p: [p[0] + dx, p[1] + dy, 0, p[3] + dx, p[4] + dy, 0] };
}

/**
 * 拖把手改大小（方案 B：像改窗口大小，字号不变）。左右边和四角改宽度，按新宽度换行；上下边和四角
 * 改高度，但不能比字还矮。对边、对角不动。自动宽度的字拖过把手就变成定宽的框。
 */
function resized(stroke, handle, [px, py]) {
  const fs = stroke.fs || 18;
  const b = textBBox(stroke);
  let { x0, y0, x1, y1 } = b;
  const minWidth = narrowest(fs);
  if (handle.includes("w")) x0 = Math.min(px, x1 - minWidth);
  if (handle.includes("e")) x1 = Math.max(px, x0 + minWidth);
  if (handle.includes("n")) y0 = py;
  if (handle.includes("s")) y1 = py;
  // 拖过把手的字就有了自己的大小：自动宽度的变成定宽的框
  let next = { ...stroke, p: [x0, y0, 0, x1, Math.max(y1, y0 + 1), 0] };
  delete next.aw;
  next = withBreaks(next);
  // 不能比字还矮：按新宽度排好之后字要多高，框至少这么高（往上拖上边时上边让开）
  const need = textLayout({ ...next, p: [x0, 0, 0, x1, 1, 0] }).bottom;
  if (y1 - y0 < need) {
    if (handle.includes("n")) y0 = y1 - need;
    else y1 = y0 + need;
  }
  next.p = [x0, y0, 0, x1, y1, 0];
  return next;
}

/** Mac：屏幕上 (x, y) 在选中框的哪个角（拖它放大缩小）或左右哪条边上（拖它改宽度）。上下两边照常是挪框。 */
function deskHandle(x, y, x0, y0, x1, y1, reach) {
  const corners = { nw: [x0, y0], ne: [x1, y0], sw: [x0, y1], se: [x1, y1] };
  let best = null;
  let bestD = reach;
  for (const [name, [cx, cy]] of Object.entries(corners)) {
    const d = Math.hypot(x - cx, y - cy);
    if (d <= bestD) {
      best = name;
      bestD = d;
    }
  }
  if (best || y < y0 || y > y1) return best;
  // 框很窄时两边的范围会盖住整个框，那就没法点它、拖它了：最多各占四分之一
  const side = Math.min(SIDE_HIT_PX, (x1 - x0) / 4);
  if (x >= x0 - SIDE_HIT_PX && x <= x0 + side) return "w";
  if (x <= x1 + SIDE_HIT_PX && x >= x1 - side) return "e";
  return null;
}

/** Mac：拖一个角，框和字一起按比例放大缩小，对角不动，分行不变。 */
function scaled(stroke, handle, [px, py], minDiagonal) {
  const b = textBBox(stroke);
  const ox = handle.includes("w") ? b.x1 : b.x0;
  const oy = handle.includes("n") ? b.y1 : b.y0;
  const vx = (handle.includes("w") ? b.x0 : b.x1) - ox;
  const vy = (handle.includes("n") ? b.y0 : b.y1) - oy;
  const length = Math.hypot(vx, vy) || 1;
  // 投影到对角线上：不变形
  const factor = ((px - ox) * vx + (py - oy) * vy) / (length * length);
  return transformStroke(stroke, { scale: Math.max(factor, minDiagonal / length, 1 / (stroke.fs || 18)), ox, oy });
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

/**
 * 合并正在编辑的框。横线上的框，上面几条线写没写字会改它的高低（withoutBlankEnds），这不是有人挪了它：
 * 白板上的挪到哪里（前面插了一页），这台写的就跟到哪里，高低差照样加上。
 */
function mergeSeated(base, now, mine) {
  if (!base.lh || !mine.lh) return mergeBox(base, now, mine);
  const next = mergeBox(base, now, { ...mine, p: base.p });
  next.p = next.p.map((value, i) => value + mine.p[i] - base.p[i]);
  return next;
}

function changed(a, b) {
  if (a.p.some((value, i) => Math.abs(value - b.p[i]) >= EDGE_EPS)) return true;
  const keys = ["x", "fs", "lh", "color", "b", "br"];
  return keys.some((key) => JSON.stringify(a[key]) !== JSON.stringify(b[key]));
}
