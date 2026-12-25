// 答题横线（docs/backlog/024-form-field-detection.md「答题横线」）：点的地方有没有横线、字坐在哪一条上，
// 坐在一排横线上的文字框占着哪几条。只做计算，不碰界面；横线由服务端从 PDF 里找（whiteboard/pagerules.py）。
//
// 一排横线上的字是一个文字框：lh 是横线的间隔，框的左右两端就是横线的两端。
//
// 同一个框有两种样子：存下来的头尾没有空行，中间空着的横线是空行；编辑器里的从这一排的第一条线排到最后一条，
// 头尾的空行补齐（withBlankEnds）。所以编辑时框的位置从头到尾不变，字在哪条线上只看它前面有几个换行，
// 浏览器的撤销怎么退都不会错位；要发出去、要和白板上的比，都先换回存下来的样子（withoutBlankEnds）。
import { PAD_X, PAD_Y, baselineAt, rowHeight, textLayout } from "/inksync/text.js";

// 基线在横线上面多少个字号：汉字的底边比基线低一点，正好不压线
const ABOVE = 0.15;
// 间隔是这么多个字号的才一行字一条线：再密字放不下，再稀就各写各的
const TIGHT = 1; // 和 rowHeight 用不用 lh 的界线一样
const LOOSE = 5;
// 横线短于这么多个字的（「1. ____」竖着排了几个）：各是各的空，不连着写
const SHORT = 8;

const round = (value) => Math.round(value * 100) / 100;

/**
 * 点 (x, y) 坐在哪条横线上，没有是 null。``marks``：这一页上原有的字 ``lines`` 和横线 ``rules``
 * （服务端的 page_marks），x、y 从页面左上角量。返回 ``{ left, right, ys, index, gap }``：
 * 横线的两端、这一排每条的 y、点的是第几条、间隔（只对齐这一条时是 null）。
 */
export function ruleAt({ lines, rules }, x, y, fs) {
  let best = null;
  for (const [left, right, ...ys] of rules) {
    if (x < left - 0.5 * fs || x > right + 0.5 * fs) continue;
    const even = ys.length > 1 ? (ys[ys.length - 1] - ys[0]) / (ys.length - 1) : 0;
    const gap = even >= TIGHT * fs && even <= LOOSE * fs && right - left >= SHORT * fs ? round(even) : null;
    const under = gap ? 0.2 * gap : 0.4 * fs; // 点在线的下面一点点也算这条
    const index = ys.findIndex((at) => y <= at + under);
    if (index < 0) continue;
    const above = ys[index] - y;
    const reach = gap ? (index ? gap : Math.max(0.8 * gap, 1.3 * fs)) : 1.6 * fs;
    if (above > reach || (best && Math.abs(above) >= best.above)) continue;
    best = { left, right, ys, index, gap, above: Math.abs(above) };
  }
  if (!best) return null;
  // 点在原有的字上：是在这行字上标注，不是在下面的线上写。排成横线的下划线符号、句点自己也是字，不算
  const line = best.ys[best.index];
  const onWords = lines.some(([x0, x1, base, size]) => (
    x >= x0 && x <= x1 && y >= base - 0.95 * size && y <= base + 0.3 * size && !(line >= base - 0.1 * size && line <= base + 0.45 * size)
  ));
  return onWords ? null : best;
}

/** 坐在横线 ``y`` 上的一行字，框的上边在哪里。 */
export function topOn(y, style) {
  return round(y - ABOVE * style.fs - baselineAt(style));
}

/** 从 ``rule`` 的那条线写起的框：``{ p, lh }``。 */
export function frameOn(rule, fs) {
  const top = topOn(rule.ys[rule.index], { fs, lh: rule.gap });
  return {
    p: [round(rule.left - fs * PAD_X), top, 0, round(rule.right + fs * PAD_X), round(top + rule.gap + 2 * fs * PAD_Y), 0],
    lh: rule.gap,
  };
}

/** 文字框的第一行坐在 ``rule`` 这一排的第几条线上（框的头几行在横线上面时是负的）；不在这一排是 null。 */
export function firstLine(stroke, { left, right, ys, gap }) {
  if (!gap || !stroke.lh || rowHeight(stroke) !== stroke.lh || Math.abs(stroke.lh - gap) > 0.05) return null;
  const pad = stroke.fs * PAD_X;
  if (Math.abs(stroke.p[0] + pad - left) > 1 || Math.abs(stroke.p[3] - pad - right) > 1) return null;
  const at = (stroke.p[1] + baselineAt(stroke) + ABOVE * stroke.fs - ys[0]) / gap;
  return Math.abs(at - Math.round(at)) * gap <= 1.5 ? Math.round(at) : null;
}

/** 框里的字一共排成几行。 */
export const rowsOf = (stroke) => textLayout({ ...stroke, _layout: null }).lines.length;

/** 整个框（字和换行的位置之外）往下挪 ``rows`` 行。 */
function down(stroke, rows) {
  const [x0, y0, , x1, y1] = stroke.p;
  const by = rows * rowHeight(stroke);
  return [x0, round(y0 + by), 0, x1, round(y1 + by), 0];
}

/**
 * 头尾的空行之间是哪一段 ``[从, 到]``。全是空行时没有这一段，用光标 ``caret`` 所在的那一行：字还没写，
 * 但写在哪条线上已经定了。
 */
export function written(x, caret = 0) {
  const to = x.replace(/\n+$/, "").length;
  if (!to) return [Math.min(caret, x.length), Math.min(caret, x.length)];
  return [/^\n*/.exec(x)[0].length, to];
}

/** 编辑器里的样子 → 存下来的样子：去掉头尾的空行，字还在原来那条线上。 */
export function withoutBlankEnds(stroke, caret = 0) {
  const [from, to] = written(stroke.x, caret);
  if (!from && to === stroke.x.length) return stroke;
  const next = { ...stroke, x: stroke.x.slice(from, to), p: down(stroke, from) };
  const inside = (list) => (list || []).map((at) => Math.min(Math.max(at, from), to) - from);
  const bold = inside(stroke.b);
  next.b = bold.filter((_, i) => bold[i - (i % 2)] < bold[i - (i % 2) + 1]);
  if (!next.b.length) delete next.b;
  next.br = inside(stroke.br).filter((at) => at > 0 && at < to - from);
  if (!next.br.length) delete next.br;
  return next;
}

/** 存下来的样子 → 编辑器里的样子：上面补 ``above`` 个空行，下面补 ``below`` 个，字不动。 */
export function withBlankEnds(stroke, above, below) {
  if (!above && !below) return stroke;
  const next = { ...stroke, x: "\n".repeat(above) + stroke.x + "\n".repeat(below), p: down(stroke, -above) };
  for (const key of ["b", "br"]) if (stroke[key]) next[key] = stroke[key].map((at) => at + above);
  return next;
}

/** 换字号：第一行还坐在那条线上，字的左右两端不动。行距留着，字比它还大时先不用（rowHeight），缩回来又照横线的间隔。 */
export function resizedOnLine(stroke, fs) {
  const next = { ...stroke, fs };
  const side = (stroke.fs - fs) * PAD_X;
  const lower = baselineAt(stroke) - baselineAt(next) + ABOVE * (stroke.fs - fs);
  const [x0, y0, , x1, y1] = stroke.p;
  next.p = [x0 + side, y0 + lower, 0, x1 - side, y1 + lower, 0];
  return next;
}
