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

/** 在画布上画字。ctx 已经是世界坐标。 */
export function drawText(ctx, stroke) {
  const text = stroke.x || "";
  if (!text) return;
  const layout = textLayout(stroke);
  const frame = textFrame(stroke);
  const { fs, padX } = layout;
  ctx.save();
  ctx.fillStyle = stroke.color || "#1b1b1f";
  ctx.textBaseline = "alphabetic";
  ctx.textAlign = "left";
  layout.lines.forEach((line, row) => {
    let x = frame.x0 + padX;
    const y = frame.y0 + baselineAt(stroke, row);
    for (const run of runsOf(stroke, line.start, line.end, layout.bold)) {
      const piece = text.slice(run.start, run.end);
      ctx.font = fontFor(fs, run.bold);
      ctx.fillText(piece, x, y);
      x += ctx.measureText(piece).width;
    }
  });
  ctx.restore();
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

let measureBox = null;

/** 一个看不见的、和编辑器同样排版规则的 DOM 元素。 */
function measurer() {
  if (measureBox && measureBox.isConnected) return measureBox;
  measureBox = document.createElement("div");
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

/** 把字填进 el：普通字和粗体分段放进 span，和编辑器里一样。 */
export function fillRuns(el, stroke) {
  const text = stroke.x || "";
  el.textContent = "";
  for (const run of runsOf(stroke, 0, text.length)) {
    const span = document.createElement(run.bold ? "b" : "span");
    if (run.bold) span.style.fontWeight = String(BOLD_WEIGHT);
    span.textContent = text.slice(run.start, run.end);
    el.appendChild(span);
  }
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
  const el = measurer();
  el.style.width = `${Math.max(1, inner * scale)}px`;
  fillRuns(el, stroke);
  const breaks = [];
  const startOf = emojiStarts(text);
  const range = document.createRange();
  let offset = 0;
  let lastTop = null;
  for (const span of el.childNodes) {
    const node = span.firstChild;
    if (!node) continue;
    const length = node.textContent.length;
    for (let i = 0; i < length; i++) {
      const at = offset + i;
      const ch = text[at];
      if (ch === "\n") {
        lastTop = null; // 硬换行后的第一个字不算自动换行
        continue;
      }
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      const rects = range.getClientRects();
      const rect = rects[rects.length - 1] || range.getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) continue;
      // 一个字的框横跨两行时取后一个；行首的空格被吞掉时没有框，跳过
      const top = rect.top;
      if (lastTop !== null && top > lastTop + MEASURE_SIZE * 0.5 && at > 0 && text[at - 1] !== "\n") {
        const start = startOf(at);
        if (start > (breaks[breaks.length - 1] || 0)) breaks.push(start);
      }
      lastTop = top;
    }
    offset += length;
  }
  el.textContent = "";
  return breaks;
}
