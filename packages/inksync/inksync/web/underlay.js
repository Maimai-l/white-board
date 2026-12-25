// 笔迹下面的内容（kinds.js 里 under 的，现在只有图片）：先后，和只画在自己那一页上。
//
// 层叠只有一套规矩，整屏重画、补一块、离屏导出、缩略图都走这里，PDF、PNG 导出的 whiteboard/contentkinds.py
// 的 layered 和它一样：纸和页图 → 图片，按放的先后 → 笔迹和文字，按写的先后。

import { kindOf } from "./kinds.js";
import { drawStroke, strokeBBox } from "./stroke.js";

/** 分成笔迹下面的和其余的，各自先后不变。绝大多数白板没有图片，这时不另抄一份。 */
export function splitUnder(strokes) {
  const under = strokes.filter((stroke) => kindOf(stroke).under);
  return [under, under.length ? strokes.filter((stroke) => !kindOf(stroke).under) : strokes];
}

/**
 * 中间的高度 ``y`` 算哪一页：落在页间空隙里的归最近的一页，和导出一样（docs.group_by_page）。
 * ``boxes`` 是各页的 {y, h, …}，返回第几个。
 */
export function sheetAt(boxes, y) {
  let best = 0;
  let nearest = Infinity;
  boxes.forEach((box, index) => {
    const away = Math.max(box.y - y, y - box.y - box.h, 0);
    if (away < nearest) [best, nearest] = [index, away];
  });
  return best;
}

/**
 * 画笔迹下面的这些。``ctx`` 已经是白板坐标。``sheets`` 是各页的 {x, y, w, h}（没有分页是空的）：图片横在页缝上时
 * 只画在自己那一页里，伸出去的不画。``area`` 是正在补的那一块，见 pictures.js 的 drawPicture。
 */
export function drawUnder(ctx, strokes, sheets, area = null) {
  for (const stroke of strokes) {
    if (!sheets.length) {
      drawStroke(ctx, stroke, "source-over", area);
      continue;
    }
    const box = strokeBBox(stroke);
    const sheet = sheets[sheetAt(sheets, (box.y0 + box.y1) / 2)];
    ctx.save();
    ctx.beginPath();
    ctx.rect(sheet.x, sheet.y, sheet.w, sheet.h);
    ctx.clip();
    drawStroke(ctx, stroke, "source-over", area);
    ctx.restore();
  }
}

/**
 * 橡皮擦过的地方补背景时用的另一张画布：纸和图片先在这里叠好，再一次贴过去。直接在擦过的形状里先画白纸、再画
 * 图片的话，形状的边是半透明的，两层各盖一半，白纸透出来，图片上留一圈浅色的边。
 */
export class Spare {
  /**
   * ``ctx`` 已经裁成擦过的形状；``rect`` 是它的外框（画布像素 [x, y, 宽, 高]）；``paint(ctx)`` 照平常画，和原来的
   * 画布同一个坐标。``opaque`` 为 false（透明背景的导出）时先把原来的清掉。
   */
  fill(ctx, rect, paint, opaque = true) {
    const { width, height } = ctx.canvas;
    const x = Math.max(0, Math.floor(rect[0]));
    const y = Math.max(0, Math.floor(rect[1]));
    const w = Math.min(width, Math.ceil(rect[0] + rect[2])) - x;
    const h = Math.min(height, Math.ceil(rect[1] + rect[3])) - y;
    if (w <= 0 || h <= 0) return;
    if (!this.canvas) this.canvas = document.createElement("canvas");
    if (this.canvas.width !== width || this.canvas.height !== height) Object.assign(this.canvas, { width, height });
    const spare = this.canvas.getContext("2d");
    spare.save();
    spare.setTransform(1, 0, 0, 1, 0, 0);
    spare.clearRect(x, y, w, h);
    spare.beginPath();
    spare.rect(x, y, w, h);
    spare.clip();
    paint(spare);
    spare.restore();
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (!opaque) ctx.clearRect(x, y, w, h);
    ctx.drawImage(this.canvas, x, y, w, h, x, y, w, h);
    ctx.restore();
  }
}
