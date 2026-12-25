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
