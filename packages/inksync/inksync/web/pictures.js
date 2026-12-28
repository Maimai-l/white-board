// 白板上的图片：字段，怎么画，和放、缩放、裁剪、旋转的换算。校验和导出在 whiteboard/pictures.py，算法一样。
//
// 一张图片和一笔笔迹一样在 strokes 里，tool 是 "image"：
//   p      看得见的那一块（外框）的左上角和右下角：[x0, y0, 0, x1, y1, 0]
//   src    图片文件的名字，见 picture-files.js
//   size   原图 [宽, 高]，像素，照片自带的旋转已经转正
//   crop   裁掉多少 [左, 上, 右, 下]，原图的像素，按没转过的方向；没裁过不写
//   rot    顺时针转了几个 90 度（1–3）；没转过不写
//
// 原图一直完整，所以裁剪、旋转随时能还原。外框的长宽比总和看得见的那块原图一样，下面的函数都从一个
// 倍数（白板坐标 ÷ 原图像素）算外框，怎么拖都不会变形，来回拖多少次也不会越差越多。
//
// 这些函数都返回新的一份，原来的不动；交给 pad.insertStrokes / updateStrokes 就同步、能撤销。

import { pictureFiles } from "./picture-files.js";
import { spanOf } from "./picture-shrink.js";

export const PICTURE_TOOL = "image";
// 图片还没到、读不出来时画的灰框，和导出（picturepdf.py 的 MISSING）一样
export const MISSING = "#d9d9de";
// 外框每边至少多大（白板坐标）。服务端收 0.5 以上的（pictures.py 的 MIN_SHOWN），坐标存盘时取整到 1/8，这里留出余地
const MIN_SHOWN = 1;
// 看得见的原图每边至少几个像素，和 pictures.py 的一样
const MIN_KEPT = 1;
const TURNS = [
  [1, 0, 0, 1],
  [0, 1, -1, 0],
  [-1, 0, 0, -1],
  [0, -1, 1, 0],
];

export const isPicture = (stroke) => stroke.tool === PICTURE_TOOL;

const cropOf = (stroke) => stroke.crop || [0, 0, 0, 0];
const rotOf = (stroke) => stroke.rot || 0;

/** 看得见的那一块有几个原图像素宽、高，已经转好了。 */
function shownSize(size, crop, rot) {
  const sides = [size[0] - crop[0] - crop[2], size[1] - crop[1] - crop[3]];
  return rot % 2 ? sides.reverse() : sides;
}

export function pictureBox({ p }) {
  return { x0: p[0], y0: p[1], x1: p[3], y1: p[4], r: 0 };
}

/** 一个原图像素现在画成多大（白板坐标）。按长的那边算，零头最小。 */
export function pictureScale(stroke) {
  const [w, h] = shownSize(stroke.size, cropOf(stroke), rotOf(stroke));
  return w >= h ? (stroke.p[3] - stroke.p[0]) / w : (stroke.p[4] - stroke.p[1]) / h;
}

/** 四边（屏幕上的左、上、右、下）各裁掉了多少原图像素。 */
function hiddenSides(stroke) {
  const crop = cropOf(stroke);
  return [0, 1, 2, 3].map((side) => crop[(side - rotOf(stroke) + 4) % 4]);
}

/** 换一种摆法：左上角 (x, y)，倍数 k，屏幕上四边各藏多少，转几下。外框由它们定。 */
function laid(stroke, { x, y, k, hidden, rot = rotOf(stroke) }) {
  // 取到千分之一个像素：裁了再拖回来是整整的 0，不留一点零头
  const crop = [0, 1, 2, 3].map((side) => Math.max(0, Math.round(hidden[(side + rot) % 4] * 1000) / 1000));
  for (const at of [0, 1]) {
    const over = crop[at] + crop[at + 2] + MIN_KEPT - stroke.size[at];
    if (over > 0) crop[crop[at] > crop[at + 2] ? at : at + 2] -= over; // 取整多裁了一点点
  }
  const [w, h] = shownSize(stroke.size, crop, rot);
  const scale = Math.max(k, MIN_SHOWN / Math.min(w, h));
  const next = { ...stroke, p: [x, y, 0, x + w * scale, y + h * scale, 0] };
  delete next.crop;
  delete next.rot;
  for (const key of Object.keys(next)) if (key.startsWith("_")) delete next[key];
  if (crop.some((side) => side > 0)) next.crop = crop;
  if (rot) next.rot = rot;
  return next;
}

// ---------------------------------------------------------------- 放

/**
 * 新放一张：中间在 (cx, cy)，一个像素一个单位，宽超过 ``maxWidth`` 就缩到那么宽。
 * ``file`` 是 pad.pictures.add 给的 {src, width, height}；id 由调用方给（input.newStrokeId）。
 */
export function newPicture(id, file, { cx, cy, maxWidth = Infinity }) {
  const least = MIN_SHOWN / Math.min(file.width, file.height);
  const k = Math.max(least, Math.min(1, maxWidth / file.width));
  const stroke = { id, tool: PICTURE_TOOL, color: "#000000", w: 1, src: file.src, size: [file.width, file.height] };
  return laid(stroke, { x: cx - (file.width * k) / 2, y: cy - (file.height * k) / 2, k, hidden: [0, 0, 0, 0] });
}

/** 原图的大小量错了，换成 ``size``（[宽, 高]）：中间不动，看着一样大，裁剪对不上了，去掉。 */
export function resizedPicture(stroke, size) {
  const { x0, y0, x1, y1 } = pictureBox(stroke);
  const [w, h] = shownSize(size, [0, 0, 0, 0], rotOf(stroke));
  const k = Math.sqrt(((x1 - x0) * (y1 - y0)) / (w * h));
  const [x, y] = [(x0 + x1 - w * k) / 2, (y0 + y1 - h * k) / 2];
  return laid({ ...stroke, size }, { x, y, k, hidden: [0, 0, 0, 0] });
}

// ---------------------------------------------------------------- 拖角、拖边、旋转
//
// 都从手势开始时的那一份算（不要拿上一帧的结果接着算），x、y 是手指现在的位置（白板坐标）。

/** 拖角，按比例缩放，对角不动。``corner``：0 左上、1 右上、2 右下、3 左下。 */
export function dragCorner(stroke, corner, x, y) {
  const { x0, y0, x1, y1 } = pictureBox(stroke);
  const [w, h] = shownSize(stroke.size, cropOf(stroke), rotOf(stroke));
  const right = corner === 1 || corner === 2;
  const down = corner >= 2;
  const dx = right ? x - x0 : x1 - x;
  const dy = down ? y - y0 : y1 - y;
  const k = Math.max((dx * w + dy * h) / (w * w + h * h), MIN_SHOWN / Math.min(w, h));
  return laid(stroke, { x: right ? x0 : x1 - w * k, y: down ? y0 : y1 - h * k, k, hidden: hiddenSides(stroke) });
}

/**
 * 拖边，对面那条边不动。``side``：0 左、1 上、2 右、3 下；``at`` 是这条边拖到的位置（左右边是 x，上下边是 y）。
 *
 * 往里裁掉这一边；往外先露出裁掉的，全露出来以后整张放大填满，另一个方向以现在的中间为准，多出来的裁掉。
 */
export function dragEdge(stroke, side, at) {
  const box = pictureBox(stroke);
  const hidden = hiddenSides(stroke);
  const across = side % 2 === 0; // 左右边：沿 x 方向拖
  const [w, h] = shownSize(stroke.size, cropOf(stroke), rotOf(stroke));
  const [along, other] = across ? [w, h] : [h, w];
  const far = across ? (side === 0 ? box.x1 : box.x0) : side === 1 ? box.y1 : box.y0;
  const length = side < 2 ? far - at : at - far;
  let k = pictureScale(stroke);
  const whole = along + hidden[side];
  // 只有拖过了整张才放大。很薄的图最小的外框（MIN_SHOWN）就比露出来的多，那不算
  const grow = length / k > whole;
  const kept = Math.min(whole, Math.max(length / k, MIN_KEPT, MIN_SHOWN / k));
  hidden[side] = whole - kept;
  let [x, y] = [box.x0, box.y0];
  if (grow) {
    const middle = across ? (box.y0 + box.y1) / 2 : (box.x0 + box.x1) / 2;
    const span = other * k; // 另一个方向的外框不变
    k = Math.min(length / whole, span / MIN_KEPT);
    const cut = (other - span / k) / 2;
    const [before, after] = across ? [1, 3] : [0, 2];
    hidden[before] += cut;
    hidden[after] += cut;
    if (across) y = middle - span / 2;
    else x = middle - span / 2;
  }
  const span = kept * k;
  if (side === 0) x = far - span;
  if (side === 1) y = far - span;
  return laid(stroke, { x, y, k, hidden });
}

/** 顺时针转 ``quarters`` 个 90 度，中间不动，裁剪跟着转。 */
export function turnPicture(stroke, quarters = 1) {
  const { x0, y0, x1, y1 } = pictureBox(stroke);
  const k = pictureScale(stroke);
  const by = ((quarters % 4) + 4) % 4;
  const was = hiddenSides(stroke);
  const hidden = [0, 1, 2, 3].map((side) => was[(side - by + 4) % 4]);
  const [w, h] = shownSize(stroke.size, cropOf(stroke), (rotOf(stroke) + by) % 4);
  const x = (x0 + x1) / 2 - (w * k) / 2;
  const y = (y0 + y1) / 2 - (h * k) / 2;
  return laid(stroke, { x, y, k, hidden, rot: (rotOf(stroke) + by) % 4 });
}

// ---------------------------------------------------------------- 裁剪

/** 整张图（连裁掉的）现在占的地方：裁剪时把它画成半透明的底。 */
export function wholePicture(stroke) {
  const { x0, y0 } = pictureBox(stroke);
  const k = pictureScale(stroke);
  const [left, top] = hiddenSides(stroke);
  return laid(stroke, { x: x0 - left * k, y: y0 - top * k, k, hidden: [0, 0, 0, 0] });
}

/** 裁剪框改成 ``box``（{x0, y0, x1, y1}），图不动；超出图的部分收回到图里。 */
export function cropPicture(stroke, box) {
  const k = pictureScale(stroke);
  const all = pictureBox(wholePicture(stroke));
  const least = Math.max(MIN_KEPT * k, MIN_SHOWN);
  const inside = (value, from, to) => Math.min(Math.max(value, from), to);
  const x0 = inside(box.x0, all.x0, all.x1 - least);
  const y0 = inside(box.y0, all.y0, all.y1 - least);
  const x1 = inside(box.x1, x0 + least, all.x1);
  const y1 = inside(box.y1, y0 + least, all.y1);
  const hidden = [x0 - all.x0, y0 - all.y0, all.x1 - x1, all.y1 - y1].map((side) => side / k);
  return laid(stroke, { x: x0, y: y0, k, hidden });
}

/** 裁剪框不动，挪里面的图；挪到头就停，框里不会露出空的。 */
export function slidePicture(stroke, dx, dy) {
  const { x0, y0 } = pictureBox(stroke);
  const k = pictureScale(stroke);
  const hidden = hiddenSides(stroke);
  for (const [before, after, by] of [[0, 2, dx / k], [1, 3, dy / k]]) {
    const move = Math.min(Math.max(by, -hidden[after]), hidden[before]);
    hidden[before] -= move;
    hidden[after] += move;
  }
  return laid(stroke, { x: x0, y: y0, k, hidden });
}

// ---------------------------------------------------------------- 登记给 kinds.js 的

/**
 * 画一张。``area``（白板坐标，可以没有）是正在补的那一块：只取图上落在里面的部分，整张大图缩放一遍很贵，
 * 翻页时每帧只露出一条边。四周多取几个像素，边上的取样和整张画的一样。
 */
export function drawPicture(ctx, stroke, _blend, area) {
  const { x0, y0, x1, y1 } = pictureBox(stroke);
  const at = ctx.getTransform();
  const pixels = pictureScale(stroke) * Math.hypot(at.a, at.b) * spanOf(...stroke.size);
  const img = pictureFiles.get(stroke.src, pixels);
  if (!img) {
    ctx.fillStyle = MISSING;
    ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    return;
  }
  const rot = rotOf(stroke);
  const [a, b, c, d] = TURNS[rot];
  const [cx, cy] = [(x0 + x1) / 2, (y0 + y1) / 2];
  const [w, h] = rot % 2 ? [y1 - y0, x1 - x0] : [x1 - x0, y1 - y0]; // 转之前的宽高
  const [left, top] = cropOf(stroke);
  const [keptW, keptH] = shownSize(stroke.size, cropOf(stroke), 0);
  // 手上这张图的像素 ÷ 原图的像素；原图的像素 ÷ 白板坐标
  const [sx, sy] = [img.naturalWidth / stroke.size[0], img.naturalHeight / stroke.size[1]];
  const [ux, uy] = [keptW / w, keptH / h];
  let part = { x0: -w / 2, y0: -h / 2, x1: w / 2, y1: h / 2 };
  if (area) {
    // 转回图片自己的方向：旋转矩阵的逆就是它的转置
    const back = [[area.x0, area.y0], [area.x1, area.y1]].map(([x, y]) => [
      a * (x - cx) + b * (y - cy),
      c * (x - cx) + d * (y - cy),
    ]);
    const [px, py] = [3 / (ux * sx), 3 / (uy * sy)];
    part = {
      x0: Math.max(part.x0, Math.min(back[0][0], back[1][0]) - px),
      y0: Math.max(part.y0, Math.min(back[0][1], back[1][1]) - py),
      x1: Math.min(part.x1, Math.max(back[0][0], back[1][0]) + px),
      y1: Math.min(part.y1, Math.max(back[0][1], back[1][1]) + py),
    };
    if (part.x1 <= part.x0 || part.y1 <= part.y0) return;
  }
  ctx.save();
  ctx.transform(a, b, c, d, cx, cy);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(
    img,
    (left + (part.x0 + w / 2) * ux) * sx,
    (top + (part.y0 + h / 2) * uy) * sy,
    (part.x1 - part.x0) * ux * sx,
    (part.y1 - part.y0) * uy * sy,
    part.x0,
    part.y0,
    part.x1 - part.x0,
    part.y1 - part.y0,
  );
  ctx.restore();
}

/**
 * 画在哪里、画原图的哪一块，给导出用：外框、转的方向 ``[a, b, c, d]``（绕外框的中间），``part`` 是原图上的
 * [左, 上, 宽, 高]，按原图的宽高算成 0 到 1。
 */
export function placedPicture(stroke) {
  const [left, top] = cropOf(stroke);
  const [w, h] = shownSize(stroke.size, cropOf(stroke), 0);
  const [wide, high] = stroke.size;
  return { ...pictureBox(stroke), turn: TURNS[rotOf(stroke)], part: [left / wide, top / high, w / wide, h / high] };
}

/** 套索缩放：外框已经按倍数换算好，按图的比例再对齐一次；缩得太小服务端不收，停在最小。 */
export function resizePicture(next) {
  const [w, h] = shownSize(next.size, cropOf(next), rotOf(next));
  const k = Math.max(pictureScale(next), MIN_SHOWN / Math.min(w, h));
  next.p = [next.p[0], next.p[1], 0, next.p[0] + w * k, next.p[1] + h * k, 0];
}
