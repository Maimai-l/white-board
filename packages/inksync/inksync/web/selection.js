// 套索选区的纯计算（docs/backlog/017-lasso.md）：圈中哪些笔画、选区外框、平移缩放笔画。
//
// 不碰 DOM、不碰网络，pad.js 的 updateStrokes 用这里算出来的新笔画发 update 操作。
// 笔画格式见 docs/format.md：p 是 [x, y, 压力, …]，遮罩 m 是 [[半径, x0, y0, x1, y1, …], …]。

import { kindOf } from "./kinds.js";

// 一笔有多少比例的点落在圈里才算选中
export const PICK_FRACTION = 0.5;

/**
 * 算几何用的点列。笔迹就是它自己；文字框这样只存了两个角的，换成整个外框（含往下长出来的部分）的
 * 四角、四边中点和中心，套索圈住框的一半以上才算选中，外框也按整个框算。
 */
export function shapeOf(stroke) {
  const kind = kindOf(stroke);
  if (kind.traced) return stroke;
  const b = kind.box(stroke);
  const mx = (b.x0 + b.x1) / 2;
  const my = (b.y0 + b.y1) / 2;
  const p = [b.x0, b.y0, 0, mx, b.y0, 0, b.x1, b.y0, 0, b.x1, my, 0, b.x1, b.y1, 0, mx, b.y1, 0, b.x0, b.y1, 0, b.x0, my, 0, mx, my, 0];
  return { p, w: 0 };
}

/** 点 (x, y) 在多边形 ``loop``（[x0, y0, x1, y1, …]）里面吗（射线法）。 */
export function insideLoop(loop, x, y) {
  let inside = false;
  const n = loop.length / 2;
  for (let i = 0, j = n - 1; i < n; j = i++) {
    const xi = loop[i * 2];
    const yi = loop[i * 2 + 1];
    const xj = loop[j * 2];
    const yj = loop[j * 2 + 1];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** 这一笔有多大比例的点落在套索圈里（0 到 1）。这一版不认识的看不见，圈不住。 */
export function insideFraction(stroke, loop) {
  if (kindOf(stroke).unknown) return 0;
  const p = shapeOf(stroke).p || [];
  const count = Math.floor(p.length / 3);
  if (!count || loop.length < 6) return 0;
  let hits = 0;
  for (let i = 0; i < count; i++) {
    if (insideLoop(loop, p[i * 3], p[i * 3 + 1])) hits += 1;
  }
  return hits / count;
}

/** 套索圈中的笔画：一笔有一半以上的点在圈里就算。锁定的圈不中。圈的角少于三个时什么都不选。 */
export function lassoPick(strokes, loop) {
  if (!loop || loop.length < 6) return [];
  return strokes.filter((stroke) => !stroke.lock && insideFraction(stroke, loop) > PICK_FRACTION - 1e-9);
}

/** 选中笔画的外框（世界坐标），算上半个笔宽；没有笔画时返回 null。 */
export function selectionBounds(strokes) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const stroke of strokes.map(shapeOf)) {
    const half = (stroke.w || 0) / 2;
    const p = stroke.p || [];
    for (let i = 0; i + 1 < p.length; i += 3) {
      x0 = Math.min(x0, p[i] - half);
      y0 = Math.min(y0, p[i + 1] - half);
      x1 = Math.max(x1, p[i] + half);
      y1 = Math.max(y1, p[i + 1] + half);
    }
  }
  return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
}

/**
 * 去掉 stroke.js 缓存在笔画对象上的轮廓（``_pts``、``_path``、``_bbox``）：展开复制一笔时它们也跟着
 * 复制过来，点已经挪了，渲染却还用旧的轮廓，笔迹会留在原处。
 */
export function dropCache(stroke) {
  for (const key of Object.keys(stroke)) if (key.startsWith("_")) delete stroke[key];
  return stroke;
}

/**
 * 平移、缩放一笔：先以 (ox, oy) 为中心缩放 ``scale`` 倍，再平移 (dx, dy)。返回新笔画，原笔画不动。
 * 笔宽、字号这些各种内容自己的大小（kinds.js 的 resize）和遮罩的半径跟着缩放，拉大一块，线也一起变粗；压力不变。
 */
export function transformStroke(stroke, { dx = 0, dy = 0, scale = 1, ox = 0, oy = 0 } = {}) {
  const mapX = (x) => ox + (x - ox) * scale + dx;
  const mapY = (y) => oy + (y - oy) * scale + dy;
  const p = stroke.p.slice();
  for (let i = 0; i + 1 < p.length; i += 3) {
    p[i] = mapX(p[i]);
    p[i + 1] = mapY(p[i + 1]);
  }
  const next = { ...stroke, p };
  kindOf(stroke).resize(next, stroke, scale);
  dropCache(next);
  if (stroke.m && kindOf(stroke).erase) {
    next.m = stroke.m.map((chain) => {
      const out = chain.slice();
      out[0] = chain[0] * scale;
      for (let i = 1; i + 1 < out.length; i += 2) {
        out[i] = mapX(chain[i]);
        out[i + 1] = mapY(chain[i + 1]);
      }
      return out;
    });
  }
  return next;
}

/** 笔迹绕 (cx, cy) 顺时针转 90 度，擦掉的地方一起转。写在图片上的字跟着图片转。 */
export function turnStroke(stroke, cx, cy) {
  const turn = (values, from, step) => {
    const out = values.slice();
    for (let i = from; i + 1 < out.length; i += step) [out[i], out[i + 1]] = [cx - (values[i + 1] - cy), cy + (values[i] - cx)];
    return out;
  };
  const next = dropCache({ ...stroke, p: turn(stroke.p, 0, 3) });
  if (stroke.m) next.m = stroke.m.map((chain) => turn(chain, 1, 2));
  return next;
}
