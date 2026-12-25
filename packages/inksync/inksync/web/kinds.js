// 内容种类登记表（页面）：白板上的一样东西是哪一种，每种怎么画、有多大、怎么挪、存哪几项。
//
// 画布、套索、橡皮、发送和存本机都按 stroke.tool 查这张表。加一种新内容：写它自己的文件，在这里登记一行；
// 服务端在 whiteboard/contentkinds.py 登记。各种内容共同的规矩见 docs/format.md「内容种类」。
//
// 一种内容登记这几项：
//   tools      stroke.tool 是这几个值的归它
//   fields     除了每一种都有的（util.js 的 plainStroke），发送、存本机时还带哪几项，照这个顺序
//   box        外框 {x0, y0, x1, y1, r}（世界坐标）；r 是中心线外面还有多宽，没有中心线的是 0
//   draw       画到画布上：draw(ctx, stroke, blend, area)，blend 是荧光笔的混色；area 是正在补的那一块
//              （白板坐标，可能没有），只画落在里面的就行，不看它也对
//   under      true：不管什么时候放的，都画在笔迹和文字下面（underlay.js），橡皮擦掉上面的笔迹时补回来
//   resize     缩放时改自己的字段（点列 p 已经换算好了）：resize(next, stroke, scale)
//   erase      橡皮碰没碰到：erase(stroke, x, y, radius)。不写就是橡皮擦不掉的
//   unknown    true：这一版不认识，点不中、圈不住。只有最下面接住不认识的那一种有
//   traced     true：套索、指着和选中的轮廓按点列 p 算（笔迹）；不写就按外框算

import { clamp } from "./util.js";
import { drawInk, inkBox, inkHit } from "./stroke.js";
import { PICTURE_TOOL, drawPicture, pictureBox, resizePicture } from "./pictures.js";
import { TEXT_TOOL, drawText, textBBox } from "./text.js";

// 每种内容都能有的可选字段（服务端是 models.py 的 MARKS）：grp 是组的编号，编号一样的是一组；lock 是 1 表示锁定。
// 发送、存本机、比较都带上。只有 tag 操作改它们，update 不改：一台挪、另一台同时取消分组，谁先到结果都一样。
export const COMMON = ["grp", "lock"];

/** 这一笔的分组和锁定，没有的是 null。 */
export const marksOf = (stroke) => Object.fromEntries(COMMON.map((key) => [key, stroke[key] || null]));

/** 照 ``tag`` 改一笔的分组和锁定（直接改在 ``stroke`` 上）：没给的不动，null 是去掉。 */
export function setMarks(stroke, tag) {
  for (const key of COMMON) {
    if (!(key in tag)) continue;
    if (tag[key]) stroke[key] = tag[key];
    else delete stroke[key];
  }
  return stroke;
}

export const sameMarks = (a, b) => COMMON.every((key) => (a[key] || null) === (b[key] || null));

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

// plainStroke 每一笔都带的，和笔迹自己的：不认识的种类多出来的才是它自己的
const BASIC_FIELDS = new Set(["id", "tool", "color", "w", "p", "n", "dev"]);
const INK_FIELDS = new Set([...BASIC_FIELDS, "cut", "m"]);

/** 一笔里 ``known`` 之外的字段。下划线开头的是页面算出来的缓存，不算。 */
function fieldsBeyond(known, stroke) {
  return Object.keys(stroke).filter((key) => !known.has(key) && !key.startsWith("_") && !COMMON.includes(key));
}

/**
 * 这一笔是哪一种。tool 没有登记的：有自己的字段就是以后的版本写的（UNKNOWN），没有就当成笔迹，
 * 和服务端 models.py 的 sanitize_unknown 一样。
 */
export function kindOf(stroke) {
  return byTool.get(stroke.tool) || (fieldsBeyond(INK_FIELDS, stroke).length ? UNKNOWN : byTool.get("pen"));
}

const empty = (value) => (Array.isArray(value) ? !value.length : !value && value !== "");

/** 把发送、存本机要带的可选字段抄进 out，空的不抄。数组另抄一份（橡皮会原地改遮罩）。 */
export function copyExtras(out, stroke) {
  const kind = kindOf(stroke);
  if (kind.unknown) {
    for (const key of fieldsBeyond(BASIC_FIELDS, stroke)) out[key] = stroke[key]; // 空的也是它自己的，留着
  } else {
    copyFields(out, stroke, kind.fields);
  }
  copyFields(out, stroke, COMMON);
  return out;
}

function copyFields(out, stroke, keys) {
  for (let i = 0; i < keys.length; i++) {
    const value = stroke[keys[i]];
    if (empty(value)) continue;
    out[keys[i]] = Array.isArray(value) ? value.map((v) => (Array.isArray(v) ? v.slice() : v)) : value;
  }
}

function same(a, b) {
  if (a === b || (empty(a) && empty(b))) return true;
  return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((value, i) => same(value, b[i]));
}

/** 逐项一样；空的几种写法（null、false、[]）算不同，字段的先后不算。 */
function identical(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((key) => key in b && identical(a[key], b[key]));
}

/** 两份的可选字段是不是一样。一份丢了自己的字段（1.3.3 存的缓存）就成了另一种，不算一样。 */
export function sameExtras(a, b) {
  if (kindOf(a) !== kindOf(b)) return false;
  if (kindOf(a).unknown) return identical(copyExtras({}, a), copyExtras({}, b));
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
  fields: ["x", "fs", "lh", "b", "br", "aw"],
  box: textBBox,
  draw: drawText,
  // 整体缩放：框和字一起变，分行不变（br 原样保留）
  resize(next, stroke, scale) {
    next.fs = clamp((stroke.fs || 18) * scale, MIN_FONT_SIZE, MAX_FONT_SIZE);
    if (stroke.lh) next.lh = clamp(stroke.lh * scale, MIN_LINE_SPACING, MAX_LINE_SPACING);
  },
});

register({
  tools: [PICTURE_TOOL],
  fields: ["src", "size", "crop", "rot"],
  box: pictureBox,
  draw: drawPicture,
  resize: resizePicture,
  under: true,
});

// 以后的版本才有的内容：不知道怎么画就不画（按笔迹画会是一条斜线），也点不中、擦不掉；字段原样带着，
// 移页、撤销、存本机、发送都不丢，更新的版本再打开时完整。
const UNKNOWN = {
  unknown: true,
  tools: [],
  box({ p }) {
    const [xs, ys] = [0, 1].map((at) => p.filter((_, i) => i % 3 === at));
    const least = (list) => list.reduce((a, b) => Math.min(a, b), Infinity);
    const most = (list) => list.reduce((a, b) => Math.max(a, b), -Infinity);
    return { x0: least(xs), y0: least(ys), x1: most(xs), y1: most(ys), r: 0 };
  },
  draw() {},
  resize() {},
};
