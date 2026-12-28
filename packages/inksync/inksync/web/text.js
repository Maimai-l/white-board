// 文字框：排版、在画布上画、包围盒。
//
// 文字框是一笔 tool 为 "text" 的笔画（docs/format.md「文字框」）：p 是框的左上角和右下角，
// x 是字，fs 是字号（世界单位），lh 是行距（世界单位，没有就是 LINE_HEIGHT 倍字号），b 是粗体区间，
// br 是自动换行的位置。
//
// 换行位置以 br 为准：编辑器结束编辑、改框宽时由那台设备用 DOM 量出来（measureBreaks），
// 跟着笔画一起同步、存盘、导出。别的设备照着 br 分行，所以各设备和导出的 PDF 分行一样，
// 不会因为各自的字体宽度略有不同而一台换行、一台不换。没有 br 的（老数据、接口写入的）
// 在这里量一次。

export const TEXT_TOOL = "text";
// 字体：苹果设备上是苹方（英文也用苹方的字形，不用系统的 SF：导出 PDF 时 Mac 照着嵌入苹方，
// 中英文都和屏幕上一样；SF 是可变字体，嵌不进 PDF）。Windows、Linux 的浏览器用各自的中文字体。
// 顺序必须和 whiteboard/textpdf.py 的 TEXT_FAMILIES 一致。
export const TEXT_FONT =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", sans-serif';
export const LINE_HEIGHT = 1.4; // 没有自己的行距时，行高 = 字号 × 1.4。要行高用 rowHeight，不直接乘它
export const PAD_X = 0.4; // 框内左右留白 = 字号 × 0.4
export const PAD_Y = 0.3; // 框内上下留白 = 字号 × 0.3
export const BOLD_WEIGHT = 600;
const MEASURE_SIZE = 100; // 量换行时统一放大到 100px 量，避开浏览器的最小字号和取整
const TRACKED = 50; // 量字距时排几个字：字多了，浏览器的取整摊得开

export function isText(stroke) {
  return !!stroke && stroke.tool === TEXT_TOOL;
}

export function fontFor(size, bold) {
  return `${bold ? BOLD_WEIGHT : 400} ${size}px ${TEXT_FONT}`;
}

/** 一行占多高（世界单位）：框自己的行距；没有，或者比字号还小（放不下一行字），就按字号。 */
export function rowHeight(stroke) {
  const fs = stroke.fs || 18;
  return stroke.lh >= fs ? stroke.lh : fs * LINE_HEIGHT;
}

/** 第 row 行（从 0 数）的基线离框的上边多远。行高多出来的部分上下平分，和 CSS 的 line-height 一样。 */
export function baselineAt(stroke, row = 0) {
  const fs = stroke.fs || 18;
  const height = rowHeight(stroke);
  return fs * PAD_Y + row * height + (height - fs * LINE_HEIGHT) / 2 + baselineRatio(false) * fs;
}

/** 框的四边（世界坐标），不含为装下字而往下长出来的部分。 */
export function textFrame(stroke) {
  const p = stroke.p;
  return { x0: p[0], y0: p[1], x1: p[3], y1: p[4] };
}

// 接在前一个字后面、和它合成一个表情的字：零宽连接符、变体选择符、键帽、肤色、地区旗的标记
const JOINS_BEFORE = /^[\u200d\ufe00-\ufe0f\u20e3\u{1f3fb}-\u{1f3ff}\u{e0020}-\u{e007f}]/u;
const AFTER_JOINER = /^[\u2190-\u2bff\u{1f000}-\u{1faff}]/u; // 零宽连接符后面能连上的图形
const FLAG_LETTER = /^[\u{1f1e6}-\u{1f1ff}]/u; // 两个一对是一面国旗

/**
 * 把字从头走一遍，返回函数：字里的位置（UTF-16）落在一个表情中间时，换成这个表情前面的位置，
 * 切开的半个表情画出来是方框。导出按同样的规则（whiteboard/textpdf.py 的 _emoji_starts）。
 */
function emojiStarts(text) {
  if (!/[\u200d\u20e3\ud800-\udfff\ufe00-\ufe0f]/.test(text)) return (i) => i;
  const starts = new Int32Array(text.length + 1);
  let start = 0;
  let flags = 0; // 前面挨着几个国旗字母
  let before = "";
  for (let i = 0; i < text.length; ) {
    const char = String.fromCodePoint(text.codePointAt(i));
    const flag = FLAG_LETTER.test(char);
    const joined =
      JOINS_BEFORE.test(char) || (before === "\u200d" ? AFTER_JOINER.test(char) : flag && flags % 2 === 1);
    if (!joined || before === "\n") start = i;
    starts.fill(start, i, i + char.length);
    flags = flag ? flags + 1 : 0;
    before = char;
    i += char.length;
  }
  starts[text.length] = text.length;
  return (i) => starts[Math.min(Math.max(i, 0), text.length)];
}

/** 粗体的区间 [起, 止, ...]，表情不切开。 */
export function boldRanges(stroke) {
  const ranges = stroke.b || [];
  return ranges.length ? ranges.map(emojiStarts(stroke.x || "")) : ranges;
}

/**
 * 把 [start, end) 按粗细切成几段：[{start, end, bold}]。一行一行切同一个框时，``ranges`` 只算一次
 * 传进来：换行和粗体区间都很多时，每行重算会卡住。
 */
export function runsOf(stroke, start, end, ranges = boldRanges(stroke)) {
  const runs = [];
  const add = (to, bold) => {
    const last = runs[runs.length - 1];
    const from = last ? last.end : start;
    if (to <= from) return;
    if (last && last.bold === bold) last.end = to;
    else runs.push({ start: from, end: to, bold });
  };
  // 二分找第一个止在 start 之后的区间
  let low = 0;
  let high = ranges.length >> 1;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (ranges[2 * middle + 1] > start) high = middle;
    else low = middle + 1;
  }
  for (let k = 2 * low; k + 1 < ranges.length && ranges[k] < end; k += 2) {
    add(ranges[k], false);
    add(Math.min(ranges[k + 1], end), true);
  }
  add(end, false);
  return runs;
}

function validBreaks(stroke) {
  const br = stroke.br;
  const text = stroke.x || "";
  if (!Array.isArray(br) || !br.length) return null;
  let last = 0;
  for (const b of br) {
    if (!Number.isInteger(b) || b <= last || b >= text.length) return null;
    last = b;
  }
  return br;
}

/**
 * 分行：返回 [{start, end}]，end 不含行尾的换行符。硬换行（\n）和 br 都算。
 * 空字也有一行，光标要有地方放。
 */
export function textLines(stroke) {
  const text = stroke.x || "";
  // 自动宽度的字只在换行符处换行
  const soft = stroke.aw ? [] : validBreaks(stroke) || (canMeasure() ? measureBreaks(stroke) : []);
  const cuts = new Set(soft.length ? soft.map(emojiStarts(text)) : soft);
  const lines = [];
  let start = 0;
  for (let i = 0; i <= text.length; i++) {
    if (i === text.length) {
      lines.push({ start, end: i });
      break;
    }
    if (text[i] === "\n") {
      lines.push({ start, end: i });
      start = i + 1;
      continue;
    }
    if (cuts.has(i) && i > start) {
      lines.push({ start, end: i });
      start = i;
    }
  }
  return lines;
}

/** 排版结果（按笔画对象缓存；笔画更新时整个对象会换掉）。 */
export function textLayout(stroke) {
  if (stroke._layout) return stroke._layout;
  const fs = stroke.fs || 18;
  const lines = textLines(stroke);
  const lineHeight = rowHeight(stroke);
  const frame = textFrame(stroke);
  const contentHeight = lines.length * lineHeight + 2 * fs * PAD_Y;
  const layout = {
    lines,
    bold: boldRanges(stroke),
    fs,
    lineHeight,
    padX: fs * PAD_X,
    padY: fs * PAD_Y,
    // 框至少和拖出来的一样高；字多了往下长，不裁字
    bottom: Math.max(frame.y1, frame.y0 + contentHeight),
  };
  stroke._layout = layout;
  return layout;
}

export function textBBox(stroke) {
  const frame = textFrame(stroke);
  const layout = textLayout(stroke);
  return { x0: frame.x0, y0: frame.y0, x1: frame.x1, y1: layout.bottom, r: 0 };
}

let metricsCtx = null;
function measureCtx() {
  if (metricsCtx) return metricsCtx;
  if (typeof OffscreenCanvas !== "undefined") metricsCtx = new OffscreenCanvas(1, 1).getContext("2d");
  else if (typeof document !== "undefined") metricsCtx = document.createElement("canvas").getContext("2d");
  return metricsCtx;
}

/**
 * 行高是 LINE_HEIGHT 时基线在行内的位置（相对一行的顶边，按字号的比例）。和 CSS 一样：行高多出来的部分
 * 上下平分，字体的上伸部分之下是基线。编辑器（DOM）和画布这样对齐，切换时字不跳。
 */
const baselineCache = new Map();
export function baselineRatio(bold = false) {
  const key = bold ? 1 : 0;
  if (baselineCache.has(key)) return baselineCache.get(key);
  let ratio = 0.5 * LINE_HEIGHT + 0.35; // 量不到时的估计
  const ctx = measureCtx();
  if (ctx) {
    ctx.font = fontFor(MEASURE_SIZE, bold);
    const m = ctx.measureText("国Ag");
    const ascent = m.fontBoundingBoxAscent;
    const descent = m.fontBoundingBoxDescent;
    if (Number.isFinite(ascent) && Number.isFinite(descent) && ascent > 0) {
      ratio = ((LINE_HEIGHT * MEASURE_SIZE - (ascent + descent)) / 2 + ascent) / MEASURE_SIZE;
    }
  }
  baselineCache.set(key, ratio);
  return ratio;
}

const trackingCache = new Map();
/**
 * 编辑器里的字距（em）。macOS 15 起的苹方字号越小、字距越松（16 号的字宽 2%），而换行是按 MEASURE_SIZE 量的：
 * 不把多出来的收回去，打字时换行的地方就和存下来、画出来的不一样。别的字体各个字号一样宽，是 0。
 * 粗体单独量：Mac 应用的窗口（WebKit）里只有粗体的字距会变，Chrome 里两种都变。
 */
export function trackingAt(fs, bold = false) {
  const key = `${fs}/${bold}`;
  if (!trackingCache.has(key)) {
    if (!canMeasure()) return 0;
    const el = measurer();
    const wide = (size) => {
      el.style.fontSize = `${size}px`;
      return el.getBoundingClientRect().width / size;
    };
    el.style.width = "max-content";
    const text = "国".repeat(TRACKED);
    fillRuns(el, { x: text, b: bold ? [0, TRACKED] : [] });
    const looser = (wide(fs) - wide(MEASURE_SIZE)) / TRACKED;
    el.style.fontSize = `${MEASURE_SIZE}px`;
    el.textContent = "";
    trackingCache.set(key, Math.abs(looser) < 0.001 ? 0 : -looser); // 差不到千分之一的是取整
  }
  return trackingCache.get(key);
}

/** 在画布上画字。ctx 已经是世界坐标。 */
export function drawText(ctx, stroke) {
  const text = stroke.x || "";
  if (!text) return;
  const layout = textLayout(stroke);
  const frame = textFrame(stroke);
  const { fs, padX } = layout;
  const zoom = fs / MEASURE_SIZE; // 和量换行时用同一个字号，再缩放：字距随字号变的字体（trackingAt）也一样宽
  ctx.save();
  ctx.fillStyle = stroke.color || "#1b1b1f";
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "left";
  layout.lines.forEach((line, row) => {
    ctx.save();
    ctx.translate(frame.x0 + padX, frame.y0 + baselineAt(stroke, row));
    ctx.scale(zoom, zoom);
    let x = 0;
    for (const run of runsOf(stroke, line.start, line.end, layout.bold)) {
      const piece = text.slice(run.start, run.end);
      ctx.font = fontFor(MEASURE_SIZE, run.bold);
      ctx.fillText(piece, x, 0);
      x += ctx.measureText(piece).width;
    }
    ctx.restore();
  });
  ctx.restore();
}

/**
 * 每一段字画在哪里，给导出用（和 drawText 一样排）：``{x, y, zoom, bold, text, width}``。(x, y) 是这段字的左端
 * 和基线（白板坐标）；按 ``MEASURE_SIZE`` 号字排好再缩放 ``zoom`` 倍，``width`` 是缩放前的宽。
 */
export function placedRuns(stroke) {
  const text = stroke.x || "";
  const ctx = text && measureCtx();
  if (!ctx) return [];
  const { lines, bold, fs, padX } = textLayout(stroke);
  const frame = textFrame(stroke);
  const zoom = fs / MEASURE_SIZE;
  return lines.flatMap((line, row) => {
    let x = frame.x0 + padX;
    return runsOf(stroke, line.start, line.end, bold).map((run) => {
      ctx.font = fontFor(MEASURE_SIZE, run.bold);
      const piece = text.slice(run.start, run.end);
      const { width } = ctx.measureText(piece);
      const placed = { x, y: frame.y0 + baselineAt(stroke, row), zoom, bold: !!run.bold, text: piece, width };
      x += width * zoom;
      return placed;
    });
  });
}

/** 点 (x, y) 是不是落在文字框上（框加上长出来的部分）。 */
export function textHit(stroke, x, y, slop = 0) {
  const box = textBBox(stroke);
  return x >= box.x0 - slop && x <= box.x1 + slop && y >= box.y0 - slop && y <= box.y1 + slop;
}

// ------------------------------------------------------------------ 量换行

function canMeasure() {
  return typeof document !== "undefined" && !!document.body;
}

const measureBoxes = [];

/** 一个看不见的、和编辑器同样排版规则的 DOM 元素。量很长的字要两个：``which`` 是 0 的放整段，1 的放其中几行。 */
function measurer(which = 0) {
  if (measureBoxes[which] && measureBoxes[which].isConnected) return measureBoxes[which];
  const measureBox = document.createElement("div");
  measureBoxes[which] = measureBox;
  measureBox.setAttribute("aria-hidden", "true");
  Object.assign(measureBox.style, {
    position: "fixed",
    left: "-100000px",
    top: "0",
    visibility: "hidden",
    pointerEvents: "none",
    whiteSpace: "pre-wrap",
    overflowWrap: "break-word",
    wordBreak: "normal",
    lineBreak: "strict",
    fontFamily: TEXT_FONT,
    fontSize: `${MEASURE_SIZE}px`,
    lineHeight: String(LINE_HEIGHT),
    padding: "0",
    margin: "0",
    border: "0",
    fontKerning: "normal",
  });
  document.body.appendChild(measureBox);
  return measureBox;
}

/**
 * 自动宽度的字排出来有多宽、多高（世界单位，含留白）：最长的一行决定宽度。
 * 量不了（没有 DOM）时返回 null。
 */
export function measureAuto(stroke) {
  if (!canMeasure()) return null;
  const fs = stroke.fs || 18;
  const scale = MEASURE_SIZE / fs;
  const el = measurer();
  el.style.width = "max-content";
  el.style.whiteSpace = "pre";
  fillRuns(el, stroke.x ? stroke : { ...stroke, x: "\u200b" });
  const width = el.getBoundingClientRect().width / scale;
  el.style.whiteSpace = "pre-wrap";
  el.textContent = "";
  const lines = (stroke.x || "").split("\n").length;
  return { width: width + 2 * fs * PAD_X, height: lines * rowHeight(stroke) + 2 * fs * PAD_Y };
}

/** 半个表情存不成 UTF-8，服务端收下时换成「�」（models.sanitize_text）。这里先换好，两边的字才一样。长度不变。 */
export const wellFormed = (text) => (
  text.replace(/[\ud800-\udbff][\udc00-\udfff]|[\ud800-\udfff]/g, (char) => (char.length === 2 ? char : "\ufffd"))
);

/** 把字（``[start, end)`` 这一段，不写就是全部）填进 el：普通字和粗体分段放进 span，和编辑器里一样。 */
export function fillRuns(el, stroke, start = 0, end = (stroke.x || "").length, ranges = boldRanges(stroke)) {
  const text = stroke.x || "";
  el.textContent = "";
  for (const run of runsOf(stroke, start, end, ranges)) {
    const span = document.createElement(run.bold ? "b" : "span");
    if (run.bold) span.style.fontWeight = String(BOLD_WEIGHT);
    span.textContent = text.slice(run.start, run.end);
    el.appendChild(span);
  }
}

// 上边差出这么多才算另一行：一行高 MEASURE_SIZE * LINE_HEIGHT，同一行里粗体和普通字的上边会差一点
const ROW_STEP = MEASURE_SIZE * 0.5;
const PIECE_ROWS = 24; // 很长的字一次取出大约这么多行来量
const PIECE_LEAST = 200; // 一次至少取这么多个字
const MAYBE_NO_WIDTH = /[\p{M}\p{Cf}]|(?![\n\t])\p{Cc}/u; // 可能没有宽度的字：组合记号、零宽连接符、控制字符

/**
 * 填进 ``el`` 排好的一段字，从 ``text`` 的第 ``from`` 个开始；下面的位置都从 ``text`` 的开头数。
 *
 * 问浏览器一个字在哪里，它要把那个 DOM 节点的每一行看一遍：节点越长，问一次越慢。
 */
class LaidText {
  constructor(el, text, from) {
    this.text = text;
    this.range = document.createRange();
    this.nodes = [];
    this.starts = [];
    this.end = from;
    this.guess = 1; // 一行大概几个字：猜得准就少问几次
    for (const span of el.childNodes) {
      const node = span.firstChild;
      if (!node) continue;
      this.nodes.push(node);
      this.starts.push(this.end);
      this.end += node.length;
    }
  }

  /** 第 ``at`` 个字的上边；没有框的（行首被吞掉的空格）是 null。一个字的框横跨两行时取后一个。 */
  top(at) {
    let low = 0;
    let high = this.nodes.length - 1;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if (this.starts[middle] <= at) low = middle;
      else high = middle - 1;
    }
    const i = at - this.starts[low];
    this.range.setStart(this.nodes[low], i);
    this.range.setEnd(this.nodes[low], i + 1);
    const rects = this.range.getClientRects();
    const rect = rects[rects.length - 1] || this.range.getBoundingClientRect();
    return !rect || (!rect.width && !rect.height) ? null : rect.top;
  }

  /** ``[at, end)`` 里第一个有框的字 ``{ at, top }``；没有就是 null。 */
  firstSeen(at, end) {
    for (; at < end; at++) {
      const top = this.top(at);
      if (top !== null) return { at, top };
    }
    return null;
  }

  /** 从 ``from`` 开始的那一行。``end``：最近的换行符在哪里；``seen``：第一个有框的字，空行是 null。 */
  rowAt(from) {
    const newline = this.text.indexOf("\n", from);
    const end = newline < 0 || newline > this.end ? this.end : newline;
    return { from, end, seen: this.firstSeen(from, end), soft: false };
  }

  /** ``row`` 的下一行，``soft`` 说明是自动换的行；没有了返回 null。 */
  nextRow({ from, end, seen: head }) {
    if (head) {
      let same = head.at; // 这个字还在这一行
      let below = end; // 从这里起不在这一行了
      let seen = null;
      const isBelow = (at) => {
        const first = this.firstSeen(at, end);
        if (first && first.top <= head.top + ROW_STEP) {
          same = first.at;
          return false;
        }
        below = at;
        seen = first;
        return true;
      };
      // 往后的字只会往下走：先看猜的地方，再从那里往回或往后一步比一步大地找，最后对半找
      const guess = Math.min(from + this.guess, end - 1);
      const back = guess > same && isBelow(guess);
      for (let step = 1; below - same > step; step *= 2) {
        if (isBelow(back ? below - step : same + step) !== back) break;
      }
      while (below - same > 1) isBelow((same + below) >> 1);
      if (seen) {
        this.guess = below - from;
        return { from: below, end, seen, soft: true };
      }
    }
    return end < this.end ? this.rowAt(end + 1) : null;
  }

  /** ``row`` 是不是从上边在 ``top`` 的那一行开头：它的第一个字在这一行，前一个字不在。 */
  startsRow({ from, seen }, top) {
    const inRow = (at) => Math.abs((this.top(at) ?? -Infinity) - top) < ROW_STEP;
    return inRow(seen.at) && !inRow(from - 1);
  }

  /** 每一行的上边和左右两头。一个节点只问一次，很长也快；但看不出一行是从哪个字开始的。 */
  outline() {
    const rows = [];
    for (const node of this.nodes) {
      this.range.selectNodeContents(node);
      for (const { top, left, right, width, height } of this.range.getClientRects()) {
        if (!width && !height) continue;
        const last = rows[rows.length - 1];
        if (!last || top > last.top + ROW_STEP) rows.push({ top, left, right });
        else {
          last.left = Math.min(last.left, left);
          last.right = Math.max(last.right, right);
        }
      }
    }
    return rows;
  }
}

/** ``rows`` 开头有几行和 ``all`` 从第 ``k`` 行起的一样：离第一行一样远，左右两头也一样。 */
function rowsAlike(rows, all, k) {
  const near = (a, b) => Math.abs(a - b) < 0.5;
  const differs = rows.findIndex((row, i) => {
    const same = all[k + i];
    return !(
      same &&
      near(row.top - rows[0].top, same.top - all[k].top) &&
      near(row.left, same.left) &&
      near(row.right, same.right)
    );
  });
  return differs < 0 ? rows.length : differs;
}

/**
 * 量出自动换行的位置（不含硬换行）：返回 x 里的位置，每个位置是新一行的第一个字。
 * 用 DOM 排版量，规则和编辑器一致（中文按字断，英文按词断，标点不出现在行首）。
 */
export function measureBreaks(stroke, width) {
  const text = stroke.x || "";
  if (!text || !canMeasure()) return [];
  const fs = stroke.fs || 18;
  const frame = textFrame(stroke);
  const inner = (width !== undefined ? width : frame.x1 - frame.x0) - 2 * fs * PAD_X;
  const scale = MEASURE_SIZE / fs;
  const ranges = boldRanges(stroke);
  /** 把 [start, end) 排好。``which`` 不同的两段可以同时在。 */
  const lay = (which, start, end) => {
    const el = measurer(which);
    el.style.width = `${Math.max(1, inner * scale)}px`;
    fillRuns(el, stroke, start, end, ranges);
    return new LaidText(el, text, start);
  };
  const breaks = [];
  const startOf = emojiStarts(text);
  const add = ({ seen, soft }) => {
    if (!soft) return; // 硬换行后的第一个字不算自动换行
    const start = startOf(seen.at);
    if (start > (breaks[breaks.length - 1] || 0)) breaks.push(start);
  };
  const whole = lay(0, 0, text.length);
  if (text.length > PIECE_LEAST) readInPieces(whole, (start, end) => lay(1, start, end), startOf, add);
  else for (let row = whole.rowAt(0); row; row = whole.nextRow(row)) add(row);
  measureBoxes.forEach((el) => (el.textContent = ""));
  return breaks;
}

/**
 * 很长的字，每一行交给 ``add``。以整段排出来的 ``whole`` 为准，可是在整段里问每个字太慢：从已经知道的一行起取出
 * 二十几行用 ``lay`` 另外排一遍，在那里面问。取出来的看不到前面的字，偶尔会断在别处，所以每一行都和整段里的那一行
 * 核对过才算数；对不上就回整段里问这一行，再接着取。
 */
function readInPieces(whole, lay, startOf, add) {
  const { length } = whole.text;
  const all = whole.outline();
  const average = Math.ceil(length / (all.length || 1));
  const usual = Math.max(PIECE_LEAST, PIECE_ROWS * average);
  let size = usual;
  let from = 0; // 前面的都量好了，这里是一行的开头
  let k = 0; // 这一行是 all 的第几行
  while (from < length) {
    const to = startOf(Math.min(from + size, length)); // 不切开表情：剩下的一半会排成另外一个字
    const piece = lay(from, to);
    piece.guess = average;
    const rows = piece.outline();
    const alike = rowsAlike(rows, all, k);
    const sure = []; // 核对过的行
    let line = 0; // row 是 rows 的第几行
    let row = to > from ? piece.rowAt(from) : null;
    while (row && (row = piece.nextRow(row))) {
      if (!row.seen) continue; // 空行没有字可以认，不从这里接着量
      while (rows[line].top + ROW_STEP < row.seen.top) line += 1;
      if (line >= alike) break;
      sure.push({ ...row, line });
    }
    // 两边的行一样长，断的地方也可能差一个没有宽度的字：有这种字的行、还有最后一行，再到整段里看是不是从这个字开始
    const wrong = sure.findIndex((each, i) => {
      const nearby = whole.text.slice(i ? sure[i - 1].from : from, each.from + 2);
      return (i === sure.length - 1 || MAYBE_NO_WIDTH.test(nearby)) && !whole.startsRow(each, all[k + each.line].top);
    });
    if (wrong >= 0) sure.length = wrong;
    const finished = wrong < 0 && to === length && alike === rows.length && k + alike === all.length;
    if (sure.length) {
      const last = sure[sure.length - 1];
      sure.forEach(add);
      if (finished) return;
      from = last.from;
      k += last.line;
      size = usual;
      continue;
    }
    if (finished) return;
    if (wrong < 0 && to < length && alike >= rows.length - 1) {
      size *= 2; // 取出来的不够两行；后面还有字没取出来，最后一行在哪里断还不知道
      continue;
    }
    size = usual;
    whole.guess = average;
    row = whole.nextRow(whole.rowAt(from));
    while (row && !row.seen) row = whole.nextRow(row);
    if (!row) return;
    add(row);
    from = row.from;
    while (all[k].top + ROW_STEP < row.seen.top) k += 1;
  }
}
