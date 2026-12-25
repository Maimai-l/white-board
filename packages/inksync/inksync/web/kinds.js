// 内容种类登记表（页面）：白板上的一样东西是哪一种，每种怎么画、有多大、怎么挪、存哪几项。
//
// 画布、套索、橡皮、发送和存本机都按 stroke.tool 查这张表。加一种新内容：写它自己的文件，在这里登记一行；
// 服务端在 whiteboard/contentkinds.py 登记。各种内容共同的规矩见 docs/format.md「内容种类」。
//
// 一种内容登记这几项：
//   tools      stroke.tool 是这几个值的归它
//   fields     除了每一种都有的（util.js 的 plainStroke），发送、存本机时还带哪几项，照这个顺序
//   box        外框 {x0, y0, x1, y1, r}（世界坐标）；r 是中心线外面还有多宽，没有中心线的是 0
//   draw       画到画布上：draw(ctx, stroke, blend)，blend 是荧光笔的混色
//   resize     缩放时改自己的字段（点列 p 已经换算好了）：resize(next, stroke, scale)
//   erase      橡皮碰没碰到：erase(stroke, x, y, radius)。不写就是橡皮擦不掉的
//   traced     true：套索、指着和选中的轮廓按点列 p 算（笔迹）；不写就按外框算

import { clamp } from "./util.js";
import { drawInk, inkBox, inkHit } from "./stroke.js";
import { TEXT_TOOL, drawText, textBBox } from "./text.js";

// 每种内容都能有的可选字段。以后「属于哪个组」「是否锁定」加在这里（服务端是 models.py 的 COMMON），
// 发送、存本机、比较都带上；文字框两边都改过时怎么合另外写在 textmerge.js、textmerge.py。
export const COMMON = [];

// 和服务端 models.py 的同名常数一致：缩放之后的笔宽、字号、行距要落在服务端认的范围里
const MIN_WIDTH = 0.5;
const MAX_WIDTH = 96;
const MIN_FONT_SIZE = 1;
const MAX_FONT_SIZE = 4000;
const MIN_LINE_SPACING = 1;
const MAX_LINE_SPACING = 20000;

const byTool = new Map();

export function register(kind) {
  for (const tool of kind.tools) byTool.set(tool, kind);
}

/** 这一笔是哪一种。tool 不认识的当成笔迹。 */
export function kindOf(stroke) {
  return byTool.get(stroke.tool) || byTool.get("pen");
}

const empty = (value) => (Array.isArray(value) ? !value.length : !value && value !== "");

/** 发送、存本机要带的可选字段：``[名字, 值]``，空的不算。数组是抄出来的（橡皮会原地改遮罩）。 */
export function extrasOf(stroke) {
  const out = [];
  for (const key of [...kindOf(stroke).fields, ...COMMON]) {
    const value = stroke[key];
    if (empty(value)) continue;
    out.push([key, Array.isArray(value) ? value.map((v) => (Array.isArray(v) ? v.slice() : v)) : value]);
  }
  return out;
}

function same(a, b) {
  if (a === b || (empty(a) && empty(b))) return true;
  return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, i) => same(value, b[i]));
}

/** 两份的可选字段是不是一样。两份是同一种。 */
export function sameExtras(a, b) {
  return kindOf(a).fields.every((key) => same(a[key], b[key])) && COMMON.every((key) => same(a[key], b[key]));
}

register({
  tools: ["pen", "marker", "highlighter"],
  fields: ["cut", "m"],
  box: inkBox,
  draw: drawInk,
  resize(next, stroke, scale) {
    next.w = clamp((stroke.w || 3) * scale, MIN_WIDTH, MAX_WIDTH);
  },
  erase: inkHit,
  traced: true,
});

register({
  tools: [TEXT_TOOL],
  fields: ["m", "x", "fs", "lh", "b", "br", "aw"],
  box: textBBox,
  draw: drawText,
  // 整体缩放：框和字一起变，分行不变（br 原样保留）
  resize(next, stroke, scale) {
    next.fs = clamp((stroke.fs || 18) * scale, MIN_FONT_SIZE, MAX_FONT_SIZE);
    if (stroke.lh) next.lh = clamp(stroke.lh * scale, MIN_LINE_SPACING, MAX_LINE_SPACING);
  },
});
