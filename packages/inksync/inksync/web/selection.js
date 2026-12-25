// 套索选区的纯计算（docs/backlog/017-lasso.md）：圈中哪些笔画、选区外框、平移缩放笔画。
//
// 不碰 DOM、不碰网络，pad.js 的 updateStrokes 用这里算出来的新笔画发 update 操作。
// 笔画格式见 docs/format.md：p 是 [x, y, 压力, …]，遮罩 m 是 [[半径, x0, y0, x1, y1, …], …]。

import { isText, textBBox } from "./text.js";

// 和服务端 models.py 的 MIN_WIDTH、MAX_WIDTH 一致：缩放之后的笔宽要落在服务端认的范围里
export const MIN_WIDTH = 0.5;
export const MAX_WIDTH = 96;
// 和 models.py 的 MIN_FONT_SIZE、MAX_FONT_SIZE 一致
export const MIN_FONT_SIZE = 1;
export const MAX_FONT_SIZE = 4000;
// 和 models.py 的 MIN_LINE_SPACING、MAX_LINE_SPACING 一致
const MIN_LINE_SPACING = 1;
const MAX_LINE_SPACING = 20000;
// 一笔有多少比例的点落在圈里才算选中
export const PICK_FRACTION = 0.5;

/**
 * 算几何用的点列。笔画就是它自己；文字框只存了两个角，这里换成整个框（含往下长出来的部分）的
 * 四角、四边中点和中心，套索圈住框的一半以上才算选中，外框和轮廓也按整个框算。
 */
export function shapeOf(stroke) {
  if (!isText(stroke)) return stroke;
  const b = textBBox(stroke);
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

/** 这一笔有多大比例的点落在套索圈里（0 到 1）。 */
export function insideFraction(stroke, loop) {
  const p = shapeOf(stroke).p || [];
  const count = Math.floor(p.length / 3);
  if (!count || loop.length < 6) return 0;
  let hits = 0;
  for (let i = 0; i < count; i++) {
    if (insideLoop(loop, p[i * 3], p[i * 3 + 1])) hits += 1;
  }
  return hits / count;
}

/** 套索圈中的笔画：一笔有一半以上的点在圈里就算。圈的角少于三个时什么都不选。 */
export function lassoPick(strokes, loop) {
  if (!loop || loop.length < 6) return [];
  return strokes.filter((stroke) => insideFraction(stroke, loop) > PICK_FRACTION - 1e-9);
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
 * 笔宽和遮罩的半径跟着缩放（拉大一块，线也一起变粗），压力不变；笔宽夹在服务端认的范围里。
 */
export function transformStroke(stroke, { dx = 0, dy = 0, scale = 1, ox = 0, oy = 0 } = {}) {
  const mapX = (x) => ox + (x - ox) * scale + dx;
  const mapY = (y) => oy + (y - oy) * scale + dy;
  const p = stroke.p.slice();
  for (let i = 0; i + 1 < p.length; i += 3) {
    p[i] = mapX(p[i]);
    p[i + 1] = mapY(p[i + 1]);
  }
  const next = { ...stroke, p, w: Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, (stroke.w || 3) * scale)) };
  if (isText(stroke)) {
    // 文字框整体缩放：框和字一起变，分行不变（br 原样保留）。字号夹在服务端认的范围里
    next.w = stroke.w;
    next.fs = Math.min(MAX_FONT_SIZE, Math.max(MIN_FONT_SIZE, (stroke.fs || 18) * scale));
    if (stroke.lh) next.lh = Math.min(MAX_LINE_SPACING, Math.max(MIN_LINE_SPACING, stroke.lh * scale));
  }
  dropCache(next);
  if (stroke.m) {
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

// 轮廓最多从这么多个点里求：几千笔的选区每次都把所有点算一遍太慢，均匀抽一部分，轮廓差不出一个笔宽
const HULL_SAMPLES = 6000;
// 每个点按笔宽往外扩成这么多个方向上的点，凸包的角就是圆的
const HULL_DIRS = 8;

/**
 * 一组点的凸包，逆时针（y 朝下时屏幕上看是顺时针也无所谓，只用来画和判断里外）。
 * ``points`` 是 [x0, y0, x1, y1, …]，返回同样的格式。少于三个不同的点时原样返回。
 */
export function convexHull(points) {
  const list = [];
  for (let i = 0; i + 1 < points.length; i += 2) list.push([points[i], points[i + 1]]);
  list.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (list.length < 3) return list.flat();
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [];
  for (const p of list) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (let i = list.length - 1; i >= 0; i--) {
    const p = list[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  lower.pop();
  upper.pop();
  return lower.concat(upper).flat();
}

/** 把多边形的每个角往外扩 ``pad``（各取 HULL_DIRS 个方向）再求凸包：外面留一圈，角是圆的。 */
export function padHull(hull, pad) {
  const out = [];
  for (let i = 0; i + 1 < hull.length; i += 2) {
    for (let k = 0; k < HULL_DIRS; k++) {
      const a = (k / HULL_DIRS) * Math.PI * 2;
      out.push(hull[i] + Math.cos(a) * pad, hull[i + 1] + Math.sin(a) * pad);
    }
  }
  return convexHull(out);
}

/**
 * 选中笔画的轮廓（世界坐标的凸包，算上半个笔宽）：套索选中之后那圈虚线就沿着它画。
 * 没有笔画时返回空数组。
 */
export function selectionHull(strokes) {
  strokes = strokes.map(shapeOf);
  let total = 0;
  for (const stroke of strokes) total += Math.floor((stroke.p || []).length / 3);
  const step = Math.max(1, Math.ceil(total / HULL_SAMPLES));
  const points = [];
  for (const stroke of strokes) {
    const p = stroke.p || [];
    const count = Math.floor(p.length / 3);
    const half = (stroke.w || 0) / 2;
    for (let i = 0; i < count; i += step) points.push(p[i * 3], p[i * 3 + 1], half);
    // 每一笔的最后一个点一定要算上，抽样跳过它的话笔画的头会伸出轮廓
    if (count && (count - 1) % step) points.push(p[(count - 1) * 3], p[(count - 1) * 3 + 1], half);
  }
  const hull = convexHull(points.filter((_, i) => i % 3 !== 2));
  if (!hull.length) return [];
  // 笔宽：各点按自己的半宽扩出去太费，取最粗那一笔的半宽一起扩，轮廓只会宽一点不会压到笔迹
  let half = 0;
  for (let i = 2; i < points.length; i += 3) if (points[i] > half) half = points[i];
  return half > 0 ? padHull(hull, half) : hull;
}
