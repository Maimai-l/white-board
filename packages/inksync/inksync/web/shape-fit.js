// 形状识别的几何：一笔像不像直线、箭头、圆和椭圆、矩形、三角形、四边形，认出来以后画成什么样。
//
// 纯计算，坐标一律是屏幕像素（``[[x, y], …]``），不碰事件和画布。什么时候调用见 input-shape.js，
// 停顿和直线的门槛在 shape.js。
//
// 原则（docs/backlog/037-shape-recognition-v2.md）：变错比没变糟，拿不准就返回 null，笔迹保持原样。
// 每种封闭图形各算一个最合适的，比笔迹到边的距离，也比边到笔迹的距离，选最贴的；都不够贴就不认。

import { LINE_MIN_PX, isLine } from "./shape.js";

// 封闭图形的长边至少这么长（约 1 厘米）：再小的多半是字母、数字里的圈，0 和椭圆分不出来
export const CLOSED_MIN_PX = 56;
// 一笔画完的箭头，杆子至少这么长：汉字的钩、数字 1 和 7 也是一条线带一个小折
export const ARROW_MIN_PX = 60;
// 只画了一侧倒钩的更像竖钩、斜钩，杆子要更长、更直
const HALF_ARROW_MIN_PX = 90;
// 先画线、再补头：线至少这么长
export const SHAFT_MIN_PX = 40;
// 箭头两撇和杆子的夹角（弧度），两撇的长短：像素上下限和占杆子的比例
const HEAD_ANGLE = 0.5;
const HEAD_MIN_PX = 14;
const HEAD_MAX_PX = 60;
const HEAD_OF_SHAFT = 0.4;
// 笔太粗时小小的头会糊成一团：头至少是线宽的这么多倍，这时最多占杆子的这么多
const HEAD_OF_WIDTH = 2.4;
const WIDE_HEAD_OF_SHAFT = 0.6;
// 接近正的就摆正：直线和箭头、圆的长轴、矩形的边、三角形的底边各差多少度以内
const DEGREE = Math.PI / 180;
const UPRIGHT = { line: 3, ellipse: 10, rect: 8, triangle: 6, quad: 8 };
// 长短轴、长宽差不到这么多就是正圆、正方形
const ROUND = 0.85;
const SQUARE = 0.88;

// 封闭图形要多贴才算，占图形大小（外框对角线）的比例：笔迹到边的平均和最大距离、边到笔迹的最大距离。
// 造出来的笔画里，故意画的图形平均最多 0.018，圈一段字的圈从 0.022 起（tests/js/shape-samples.mjs）
const FIT = { size: CLOSED_MIN_PX, mean: 0.022, score: Infinity, max: 0.075, gap: 0.09 };
// 剪掉头尾以后才像的，要更大、更贴：剪一刀，随手圈的圈和写得大的字也会更像图形。四边形怎么放都能贴得紧，
// 它的分数（见 offer 的 weight）也要在平均距离的门槛以内
const TRIMMED_FIT = { size: 80, mean: FIT.mean, score: FIT.mean, max: 0.05, gap: 0.05 };
// 首尾最多隔这么远还算画成了一圈
const OPENING = 0.22;

// 判之前剪掉头尾多出来的。手画的起笔、收笔常带一小截不属于图形的：起笔先往回钩一下，一圈画完又多画
// 一段，两条边在角上交叉以后冲过头。最多剪这么多，占整笔长度的比例
const HEAD = 0.15;
const TAIL = 0.2;
// 从椭圆上剪下来的一截最多离它这么远，占图形大小的比例。造的笔画里多画一截的
// 最多 0.145，字母 a 的尾巴从 0.167 起
const STRAY = 0.155;
// 线两头的钩：最多占整笔的 ``part``，不超过 ``maxPx``；沿着原路折回来，和线的夹角不到 ``turn`` 弧度，
// 张开的是箭头的倒钩、数字 1 的起笔，不能剪。不到 ``leastPx`` 的不用剪，直线容得下；两头离得比
// ``minPx`` 近的不剪，那是写字
const HOOK = { part: 0.12, maxPx: 80, turn: 0.2, leastPx: 8, minPx: 80 };

const SAMPLES = 96;
const { hypot, PI, abs, max, min, atan2, cos, sin } = Math;

const dist = (p, q) => hypot(p[0] - q[0], p[1] - q[1]);
const mean = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
const last = (list) => list[list.length - 1];

/** 沿笔迹等距取 n 个点，以及笔迹总长。 */
export function resample(points, n) {
  const at = [0];
  for (let i = 1; i < points.length; i++) at.push(at[i - 1] + dist(points[i], points[i - 1]));
  const length = last(at);
  const pts = [];
  let j = 0;
  for (let k = 0; k < n; k++) {
    const want = (length * k) / (n - 1);
    while (j < points.length - 2 && at[j + 1] < want) j++;
    const span = at[j + 1] - at[j];
    const f = span ? min(1, (want - at[j]) / span) : 0;
    const [p, q] = [points[j], points[j + 1]];
    pts.push([p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]);
  }
  return { pts, length };
}

/** 挨得太近的点只是手抖，先隔开；最后一点留着。 */
function thin(points) {
  let at = null;
  const out = points.filter((p) => {
    if (at && dist(p, at) < 2) return false;
    at = p;
    return true;
  });
  if (at !== last(points)) out.push(last(points));
  return out;
}

/** 点 q 到线段 ab 的距离。 */
function toSegment(q, a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const l = dx * dx + dy * dy;
  const t = l ? max(0, min(1, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / l)) : 0;
  return hypot(q[0] - a[0] - t * dx, q[1] - a[1] - t * dy);
}

/** 从 i 到 j 这一段离 a、b 的连线最远多少。 */
function bulge(points, i, j, a, b) {
  let most = 0;
  for (let k = i; k <= j; k++) most = max(most, toSegment(points[k], a, b));
  return most;
}

function areaOf(polygon) {
  let sum = 0;
  polygon.forEach((a, i) => {
    const b = polygon[(i + 1) % polygon.length];
    sum += a[0] * b[1] - b[0] * a[1];
  });
  return abs(sum) / 2;
}

function boundsOf(points) {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [x, y] of points) {
    x0 = min(x0, x);
    y0 = min(y0, y);
    x1 = max(x1, x);
    y1 = max(y1, y);
  }
  return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
}

function lengthOf(points) {
  let length = 0;
  for (let i = 1; i < points.length; i++) length += dist(points[i], points[i - 1]);
  return length;
}

const sizeOf = (points) => {
  const { w, h } = boundsOf(points);
  return hypot(w, h);
};

/** 离得最近的正方向（水平、垂直）；差得比 ``degrees`` 多就原样返回。 */
function upright(angle, degrees) {
  const q = Math.round(angle / (PI / 2)) * (PI / 2);
  return abs(angle - q) < degrees * DEGREE ? q : angle;
}

// ------------------------------------------------------------- 封闭图形

/** 笔迹到图形边的平均、最大距离，以及图形边到笔迹的最大距离（少画一条边也要扣分）。都除以图形大小。 */
function closeness(points, polygon, size) {
  let sum = 0;
  let far = 0;
  for (const q of points) {
    let d = Infinity;
    for (let i = 0; i < polygon.length; i++) d = min(d, toSegment(q, polygon[i], polygon[(i + 1) % polygon.length]));
    sum += d;
    far = max(far, d);
  }
  let gap = 0;
  for (const q of resample([...polygon, polygon[0]], 48).pts) {
    let d = Infinity;
    for (let i = 1; i < points.length; i++) d = min(d, toSegment(q, points[i - 1], points[i]));
    gap = max(gap, d);
  }
  return { mean: sum / points.length / size, max: far / size, gap: gap / size };
}

function hullOf(points) {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const hull = [];
  for (const run of [sorted, [...sorted].reverse()]) {
    const start = hull.length;
    for (const q of run) {
      while (hull.length >= start + 2 && cross(hull[hull.length - 2], last(hull), q) <= 0) hull.pop();
      hull.push(q);
    }
    hull.pop();
  }
  return hull;
}

/** 凸包的重心和惯性矩定出椭圆：重叠、停顿时点多的地方不会把它拽偏。 */
function ellipseOf(hull) {
  let area = 0;
  let cx = 0;
  let cy = 0;
  const each = (f) => hull.forEach((a, i) => f(a, hull[(i + 1) % hull.length]));
  each((a, b) => {
    const k = a[0] * b[1] - b[0] * a[1];
    area += k / 2;
    cx += (a[0] + b[0]) * k;
    cy += (a[1] + b[1]) * k;
  });
  cx /= 6 * area;
  cy /= 6 * area;
  let xx = 0;
  let yy = 0;
  let xy = 0;
  each((p, q) => {
    const [ax, ay, bx, by] = [p[0] - cx, p[1] - cy, q[0] - cx, q[1] - cy];
    const k = ax * by - bx * ay;
    xx += (k * (ax * ax + ax * bx + bx * bx)) / 12;
    yy += (k * (ay * ay + ay * by + by * by)) / 12;
    xy += (k * (ax * by + 2 * ax * ay + 2 * bx * by + bx * ay)) / 24;
  });
  const m = (xx + yy) / 2 / area;
  const d = hypot((xx - yy) / 2, xy) / abs(area);
  const axis = (v) => 2 * Math.sqrt(max(1e-6, v));
  return { type: "ellipse", x: cx, y: cy, a: axis(m + d), b: axis(m - d), r: atan2(2 * xy, xx - yy) / 2 };
}

function ellipsePoints({ x, y, a, b, r }, n) {
  return Array.from({ length: n }, (_, i) => {
    const t = (i / n) * 2 * PI;
    const u = a * cos(t);
    const v = b * sin(t);
    return [x + u * cos(r) - v * sin(r), y + u * sin(r) + v * cos(r)];
  });
}

/** 面积最小的外接矩形，再按每条边附近的点往里收：最外面的点总是偏出去一点。 */
function rectOf(points, hull) {
  const span = (r) => {
    let [u0, u1, v0, v1] = [Infinity, -Infinity, Infinity, -Infinity];
    const c = cos(r);
    const s = sin(r);
    for (const [x, y] of hull) {
      const u = x * c + y * s;
      const v = y * c - x * s;
      u0 = min(u0, u);
      u1 = max(u1, u);
      v0 = min(v0, v);
      v1 = max(v1, v);
    }
    return { r, u0, u1, v0, v1, area: (u1 - u0) * (v1 - v0) };
  };
  let best = span(0);
  for (let k = 1; k < 90; k++) {
    const one = span(k * DEGREE);
    if (one.area < best.area) best = one;
  }
  const c = cos(best.r);
  const s = sin(best.r);
  const near = min(best.u1 - best.u0, best.v1 - best.v0) * 0.12;
  const settle = (values, side) => {
    const close = values.filter((v) => abs(v - side) < near);
    return close.length ? close.reduce((a, b) => a + b) / close.length : side;
  };
  const us = points.map(([x, y]) => x * c + y * s);
  const vs = points.map(([x, y]) => y * c - x * s);
  const [u0, u1, v0, v1] = [settle(us, best.u0), settle(us, best.u1), settle(vs, best.v0), settle(vs, best.v1)];
  const u = (u0 + u1) / 2;
  const v = (v0 + v1) / 2;
  return { type: "rect", x: u * c - v * s, y: u * s + v * c, w: u1 - u0, h: v1 - v0, r: best.r };
}

function rectPoints({ x, y, w, h, r }) {
  return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([i, j]) => {
    const u = (i * w) / 2;
    const v = (j * h) / 2;
    return [x + u * cos(r) - v * sin(r), y + u * sin(r) + v * cos(r)];
  });
}

/** 面积最大的内接三角形。 */
function triangleOf(hull) {
  const n = hull.length;
  let best = null;
  let most = 0;
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const dx = hull[j][0] - hull[i][0];
      const dy = hull[j][1] - hull[i][1];
      for (let k = j + 1; k < n; k++) {
        const area = abs(dx * (hull[k][1] - hull[i][1]) - dy * (hull[k][0] - hull[i][0]));
        if (area <= most) continue;
        most = area;
        best = [hull[i], hull[j], hull[k]];
      }
    }
  }
  return best;
}

/** 面积最大的内接四边形：先定对角线，再在两侧各取最远的点。 */
function quadOf(hull) {
  const n = hull.length;
  let best = null;
  let most = 0;
  for (let i = 0; i < n; i++) {
    for (let j = i + 2; j < n; j++) {
      const dx = hull[j][0] - hull[i][0];
      const dy = hull[j][1] - hull[i][1];
      let [u, v, one, two] = [0, 0, null, null];
      for (const q of hull) {
        const s = dx * (q[1] - hull[i][1]) - dy * (q[0] - hull[i][0]);
        if (s > u) [u, one] = [s, q];
        if (s < v) [v, two] = [s, q];
      }
      if (one && two && u - v > most) {
        most = u - v;
        best = [hull[i], two, hull[j], one];
      }
    }
  }
  return best;
}

/** 四个角都要像角：接近平角的那个其实在一条边上，是三角形。 */
function cornered(quad) {
  return quad.every((b, i) => {
    const a = quad[(i + 3) % 4];
    const c = quad[(i + 1) % 4];
    const turn = abs(atan2(a[1] - b[1], a[0] - b[0]) - atan2(c[1] - b[1], c[0] - b[0]));
    const angle = min(turn, 2 * PI - turn);
    return angle > PI / 9 && angle < PI * 0.83;
  });
}

/** 原样认一次；认不出，剪掉头尾多出来的再认一次。 */
function closedShape(pts, length) {
  if (length > sizeOf(pts) * 5) return null; // 来回涂
  // 起笔往圈里钩得深的，钩尖离收笔最近，要先去掉一小截才对得上
  return closedLoop(pts, FIT) || trimmedLoop(pts) || trimmedLoop(pts, HEAD / 2);
}

/** 剪掉头尾再认。剪下来的一截离椭圆远的不认：那是字母 a、σ 的尾巴，不是多画的一段。多边形的边冲过头可以冲得远。 */
function trimmedLoop(pts, from = 0) {
  const { loop, rest } = trimmed(pts, from);
  const shape = closedLoop(loop, TRIMMED_FIT);
  if (!shape || shape.type !== "ellipse" || !rest.length) return shape;
  return closeness(rest, ellipsePoints(shape, 48), sizeOf(loop)).max > STRAY ? null : shape;
}

/** 收笔又画过起点的那一小段不算。 */
function withoutOverrun(pts) {
  const near = sizeOf(pts) * 0.06;
  for (let i = Math.floor(pts.length * 0.73); i < pts.length; i++) {
    if (dist(pts[i], pts[0]) < near) return pts.slice(0, i + 1);
  }
  return pts;
}

/**
 * 开头一截和末尾一截交叉的，剪到交叉的地方；没有交叉就剪到两截离得最近的地方（一圈多画了
 * 一段，两段并排）。``from``：开头这么大比例的先不要。``loop`` 是留下的一圈，``rest`` 是剪下来的点。
 */
function trimmed(pts, from = 0) {
  const head = Math.floor(SAMPLES * HEAD);
  const tail = Math.ceil(SAMPLES * (1 - TAIL));
  let best = null;
  for (let i = Math.floor(SAMPLES * from); i < head; i++) {
    for (let j = pts.length - 2; j >= tail; j--) {
      const at = crossing(pts[i], pts[i + 1], pts[j], pts[j + 1]);
      if (at) return { loop: [at, ...pts.slice(i + 1, j + 1), at], rest: [...pts.slice(0, i + 1), ...pts.slice(j + 1)] };
      const d = dist(pts[i], pts[j]);
      if (!best || d < best.d) best = { d, i, j };
    }
  }
  return { loop: pts.slice(best.i, best.j + 1), rest: [...pts.slice(0, best.i), ...pts.slice(best.j + 1)] };
}

/** 两条线段相交的点，不相交是 null。 */
function crossing(a, b, c, d) {
  const [ux, uy, vx, vy] = [b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]];
  const k = ux * vy - uy * vx;
  if (!k) return null;
  const t = ((c[0] - a[0]) * vy - (c[1] - a[1]) * vx) / k;
  const u = ((c[0] - a[0]) * uy - (c[1] - a[1]) * ux) / k;
  return t >= 0 && t <= 1 && u >= 0 && u <= 1 ? [a[0] + ux * t, a[1] + uy * t] : null;
}

/** 首尾差不多接上的一圈像什么。 */
function closedLoop(pts, limits) {
  const box = boundsOf(pts);
  const size = sizeOf(pts);
  if (max(box.w, box.h) < limits.size) return null;
  if (dist(pts[0], last(pts)) > size * OPENING) return null;
  const loop = withoutOverrun(pts);
  const hull = hullOf(loop);
  if (hull.length < 3) return null;
  const found = [];
  const offer = (shape, polygon, weight = 1) => {
    const fit = closeness(loop, polygon, size);
    found.push({ shape, fit, score: fit.mean * weight });
  };
  const ellipse = ellipseOf(hull);
  if (ellipse.b > size * 0.08) offer(ellipse, ellipsePoints(ellipse, 48));
  const rect = rectOf(loop, hull);
  if (min(rect.w, rect.h) > size * 0.12) offer(rect, rectPoints(rect));
  const triangle = triangleOf(hull);
  if (areaOf(triangle) > size * size * 0.05) offer({ type: "triangle", pts: triangle }, triangle);
  const quad = quadOf(hull);
  if (quad && areaOf(quad) > max(size * size * 0.08, areaOf(triangle) * 1.3) && cornered(quad)) {
    // 四个角随便放总能贴得更紧，要明显更好才算
    offer({ type: "quad", pts: quad }, quad, 1.45);
  }
  found.sort((a, b) => a.score - b.score);
  let [best] = found;
  if (!best) return null;
  const boxy = found.find(({ shape }) => shape.type === "rect");
  if (best.shape.type === "quad" && boxy && boxy.fit.mean < 0.02 && boxy.fit.max < 0.06) best = boxy;
  if (best.score > limits.score || best.fit.mean > limits.mean) return null;
  if (best.fit.max > limits.max || best.fit.gap > limits.gap) return null;
  return neaten(best.shape);
}

// ----------------------------------------------------------------- 箭头

/** 箭头两撇多长。``width`` 是线宽。 */
function headLength(shaft, drawn, width) {
  const usual = max(HEAD_MIN_PX, min(shaft * HEAD_OF_SHAFT, HEAD_MAX_PX, drawn));
  return max(usual, min(width * HEAD_OF_WIDTH, shaft * WIDE_HEAD_OF_SHAFT));
}

/**
 * 一笔画完的箭头：杆子、尖、折回去画倒钩。尖在第一个急转弯；转得不急的，尖是离起点最远的地方。
 */
function arrowOf(pts, width) {
  const far = pts.map((q) => dist(q, pts[0]));
  const top = max(...far);
  for (let i = 6; i < SAMPLES - 5; i++) {
    if (far[i] < top * 0.7) continue;
    const [a, b, c] = [pts[i - 3], pts[i], pts[i + 3]];
    const dot = (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1]);
    if (dot >= -0.2 * dist(a, b) * dist(b, c)) continue;
    let at = i;
    while (at < SAMPLES - 6 && at < i + 4 && far[at + 1] > far[at]) at++;
    const found = arrowAt(pts, at, 0.3, width);
    if (found) return found;
  }
  let tip = far.findIndex((d) => d > top * 0.96);
  while (tip < SAMPLES - 1 && far[tip + 1] >= far[tip]) tip++; // 画完又回到尖上的，算第一次到
  return arrowAt(pts, tip, 0, width);
}

/** 尖在第 ``tip`` 个点的话像不像箭头。``over``：倒钩最多冲过尖多远（占杆子的比例），0 是不查。 */
function arrowAt(pts, tip, over, width) {
  if (tip < 6 || tip > SAMPLES - 5) return null;
  const from = pts[0];
  const to = pts[tip];
  const shaft = dist(from, to);
  if (shaft < ARROW_MIN_PX) return null;
  const ux = (to[0] - from[0]) / shaft;
  const uy = (to[1] - from[1]) / shaft;
  const side = (q) => (q[0] - to[0]) * uy - (q[1] - to[1]) * ux;
  const back = (q) => (to[0] - q[0]) * ux + (to[1] - q[1]) * uy;
  // 杆子差不多直就行；靠近尖的四成不看，有人先画一侧倒钩再过尖
  for (let i = 0; i < tip; i++) {
    if (back(pts[i]) > shaft * 0.4 && abs(side(pts[i])) > shaft * 0.1) return null;
  }
  // 尖以后要折回来，折得不远也不太近
  const bit = max(min(shaft * 0.06, 14), 8);
  let [left, right, reach, walked, trips, open] = [0, 0, 0, 0, 0, 0];
  let away = false;
  for (let i = tip; i < pts.length; i++) {
    const a = back(pts[i]);
    const s = side(pts[i]);
    const d = hypot(a, s);
    if (over && a < -shaft * over) return null;
    reach = max(reach, a);
    left = min(left, s);
    right = max(right, s);
    if (i > tip) walked += dist(pts[i], pts[i - 1]);
    if (!away && d > bit) {
      away = true;
      trips++;
    } else if (away && d < bit * 0.6) away = false;
    if (d > bit) open = max(open, abs(s) / max(a, 1e-6));
  }
  for (let i = Math.floor(tip / 2); i < tip; i++) {
    if (back(pts[i]) >= shaft * 0.55) continue;
    left = min(left, side(pts[i]));
    right = max(right, side(pts[i]));
  }
  const spread = max(-left, right);
  if (reach < bit || reach > shaft * 0.55 || spread > shaft * 0.5 || walked > shaft * 1.8 || trips > 3) return null;
  // 第一撇要直着出去：字母 b、p 的肚子是弯的
  let end = tip;
  for (let i = tip; i < pts.length && dist(pts[i], to) > dist(pts[end], to) - bit * 0.4; i++) {
    if (dist(pts[i], to) > dist(pts[end], to)) end = i;
  }
  if (bulge(pts, tip, end, to, pts[end]) > max(dist(pts[end], to) * 0.15, 3)) return null;
  const both = min(-left, right) > max(5, min(shaft * 0.05, 8));
  if (!both && trips < 2) {
    // 只有一侧：要张开，要直，回来也要沿原路
    if (shaft < HALF_ARROW_MIN_PX || bulge(pts, 0, tip, from, to) > shaft * 0.07) return null;
    if (reach < 14 || open < 0.25 || open > 3.5 || walked > shaft * 1.2) return null;
    let out = tip;
    for (let i = tip; i < pts.length; i++) if (dist(pts[i], to) > dist(pts[out], to)) out = i;
    if (bulge(pts, tip, out, to, pts[out]) > dist(pts[out], to) * 0.12) return null;
    if (bulge(pts, out, pts.length - 1, to, pts[out]) > shaft * 0.05) return null;
  }
  const arrow = { type: "arrow", a: from, b: to, head: headLength(shaft, hypot(reach, spread), width) };
  if (!both) arrow.half = right > -left ? 1 : -1; // 只画了哪一侧，补另一侧时要知道
  return arrow;
}

/**
 * 先画的一条线 ``shaft``（``{a, b}``）加上后画的头，合成箭头；不像就返回 null。
 *
 * 头是一个 V、一个小三角，或者一撇（``half`` 为 1）。``straight``：线已经变直过，不再摆正。
 */
export function joinArrow(shaft, points, { width = 0, straight = false } = {}) {
  if (points.length < 2) return null;
  const length = dist(shaft.a, shaft.b);
  const { pts, length: drawn } = resample(thin(points), 48);
  if (length < SHAFT_MIN_PX || drawn < 10 || drawn > length * 1.3) return null;
  for (const [from, tip] of [[shaft.a, shaft.b], [shaft.b, shaft.a]]) {
    const head = headAt(pts, drawn, from, tip, length);
    if (!head) continue;
    const arrow = { type: "arrow", a: [...from], b: [...tip], head: headLength(length, head.size, width) };
    if (head.half) arrow.half = head.half;
    return straight ? arrow : neaten(arrow);
  }
  return null;
}

/** 这一笔像不像画在 ``tip`` 这一端的头。返回 ``{size, half}``，``half`` 是一撇在哪一侧。 */
function headAt(pts, drawn, from, tip, length) {
  const ux = (tip[0] - from[0]) / length;
  const uy = (tip[1] - from[1]) / length;
  const back = (q) => (tip[0] - q[0]) * ux + (tip[1] - q[1]) * uy;
  const side = (q) => (q[0] - tip[0]) * uy - (q[1] - tip[1]) * ux;
  // 尖落在线端附近：顺着线可以差得多一点，往旁边偏不行，不然线旁边写的字母 v 也会算上
  const atTip = (q, arm) => abs(back(q)) <= max(16, min(length * 0.2, arm * 0.7)) && abs(side(q)) <= max(8, arm * 0.4);
  // 从 o 到 q 往回张开多少度，带正负：正的在一侧，负的在另一侧
  const opening = (q, o) => atan2(side(q) - side(o), back(q) - back(o));
  const opens = (angle) => abs(angle) > PI / 18 && abs(angle) < PI * 0.42;
  const [start, end] = [pts[0], last(pts)];
  const chord = dist(start, end);

  // 小三角：首尾接上，有一个角朝外。太大的是单独画的三角形
  if (chord < drawn * 0.25 && drawn < length * 1.05) {
    const corners = triangleOf(hullOf(pts));
    const box = boundsOf(pts);
    const size = hypot(box.w, box.h);
    if (!corners || size > max(28, length * 0.45) || closeness(pts, corners, size).mean > 0.05) return null;
    const [front, ...others] = [...corners].sort((p, q) => back(p) - back(q));
    const [one, two] = others.map((q) => opening(q, front));
    const base = mean(...others);
    if (!(opens(one) && opens(two) && one * two < 0)) return null;
    return atTip(front, size) || atTip(base, size) ? { size } : null;
  }

  // V：离首尾连线最远的地方是尖
  let bend = 0;
  let depth = 0;
  pts.forEach((q, i) => {
    const d = toSegment(q, start, end);
    if (d > depth) [depth, bend] = [d, i];
  });
  if (depth > drawn * 0.12) {
    if (bend < 5 || bend > 42) return null;
    const corner = pts[bend];
    const arms = [dist(start, corner), dist(end, corner)];
    const arm = (arms[0] + arms[1]) / 2;
    if (arm > length * 0.65 || min(...arms) < max(...arms) * 0.4 || !atTip(corner, arm)) return null;
    const [one, two] = [opening(start, corner), opening(end, corner)];
    if (!opens(one) || !opens(two) || one * two > 0) return null;
    // 两边是直的：弯的是字母 u、c 和勾
    if (bulge(pts, 0, bend, start, corner) > max(arms[0] * 0.2, 3)) return null;
    if (bulge(pts, bend, 47, corner, end) > max(arms[1] * 0.2, 3)) return null;
    return { size: arm };
  }

  // 一撇：从尖上往回，或者画回尖上
  if (chord < drawn * 0.9 || drawn > length * 0.5) return null;
  const [o, q] = dist(start, tip) <= dist(end, tip) ? [start, end] : [end, start];
  const angle = opening(q, o);
  return atTip(o, drawn) && opens(angle) ? { size: drawn, half: angle > 0 ? 1 : -1 } : null;
}

/** 一笔里带了一侧倒钩的箭头，没有停住：后面再补另一侧时用。 */
export function hookOf(points, width = 0) {
  const q = thin(points);
  if (q.length < 6) return null;
  const { pts } = resample(q, SAMPLES);
  return arrowOf(pts, width);
}

/** 没变直的一笔够不够直，能不能当箭头的杆：返回 ``{a, b}`` 或 null。 */
export function shaftOf(points) {
  return points.length > 1 && isLine(points.flatMap(([x, y]) => [x, y, 0])) ? { a: points[0], b: last(points) } : null;
}

/** 线两头沿原路折回来的小钩剪掉。没有钩就原样返回。 */
function withoutHooks(points) {
  const once = [...withoutHook(points)].reverse();
  return [...withoutHook(once)].reverse();
}

/** 剪掉开头的钩：钩的顶端是这一头伸得最远的点，从起点到它这一截和接下来的线几乎重合。 */
function withoutHook(points) {
  const [start, end] = [points[0], last(points)];
  const chord = dist(start, end);
  if (chord < HOOK.minPx) return points;
  const longest = min(HOOK.maxPx, lengthOf(points) * HOOK.part);
  const ahead = (q) => ((q[0] - start[0]) * (end[0] - start[0]) + (q[1] - start[1]) * (end[1] - start[1])) / chord;
  let top = 0;
  for (let i = 1, walked = 0; i < points.length; i++) {
    walked += dist(points[i], points[i - 1]);
    if (walked > longest) break;
    if (ahead(points[i]) < ahead(points[top])) top = i;
  }
  const tip = points[top];
  const back = dist(start, tip);
  const along = points.find((q, i) => i > top && dist(q, tip) >= back);
  // 钩自己也是直的一下；来回两下的是箭头的两撇
  if (back < HOOK.leastPx || !along || lengthOf(points.slice(0, top + 1)) > back * 1.15) return points;
  const turn = abs(atan2(start[1] - tip[1], start[0] - tip[0]) - atan2(along[1] - tip[1], along[0] - tip[0]));
  return min(turn, 2 * PI - turn) < HOOK.turn ? points.slice(top) : points;
}

// ----------------------------------------------------------------- 识别

/** 一笔认成什么，认不出返回 null。``width`` 是线宽（箭头的头跟着它变大）。 */
export function recognize(points, { width = 0 } = {}) {
  if (points.length < 2) return null;
  const path = thin(points);
  const box = boundsOf(path);
  const size = hypot(box.w, box.h);
  if (path.length < 2 || size < LINE_MIN_PX) return null;
  const { pts, length } = resample(path, SAMPLES);
  if (length > size * 5) return null; // 来回涂，后面的都不用算
  // 先看箭头：只画了一侧倒钩的也很像直线
  const arrow = arrowOf(pts, width);
  const pointed = arrow && dist(pts[0], last(pts)) > size * 0.12;
  if (pointed && !arrow.half) return neaten(arrow);
  // 一侧倒钩的箭头，倒钩贴着线的其实是收笔的小钩
  const bare = withoutHooks(path);
  const unhooked = bare.length < path.length ? shaftOf(bare) : null;
  if (pointed && !unhooked) return neaten(arrow);
  const line = (!pointed && shaftOf(points)) || unhooked;
  if (line) return neaten({ type: "line", a: [...line.a], b: [...line.b] });
  return closedShape(pts, length);
}

/** 接近正的就摆正：水平、垂直、正圆、正方形、底边水平。原地改，返回它自己。 */
function neaten(shape) {
  if (shape.type === "line" || shape.type === "arrow") {
    const { a, b } = shape;
    const r = atan2(b[1] - a[1], b[0] - a[0]);
    const q = upright(r, UPRIGHT.line);
    if (q !== r) shape.b = [a[0] + dist(a, b) * Math.round(cos(q)), a[1] + dist(a, b) * Math.round(sin(q))];
  } else if (shape.type === "ellipse") {
    if (shape.b / shape.a > ROUND) {
      shape.a = shape.b = (shape.a + shape.b) / 2;
      shape.r = 0;
    } else shape.r = upright(shape.r, UPRIGHT.ellipse);
  } else if (shape.type === "rect") {
    shape.r = upright(shape.r, UPRIGHT.rect);
    if (min(shape.w, shape.h) / max(shape.w, shape.h) > SQUARE) shape.w = shape.h = (shape.w + shape.h) / 2;
  } else if (shape.type === "triangle") {
    shape.pts = levelBase(shape.pts);
  } else {
    shape.pts = levelQuad(shape.pts);
  }
  return shape;
}

/** 三角形有一条边接近水平就放平。 */
function levelBase(corners) {
  const pts = corners.map((q) => [...q]);
  for (let i = 0; i < 3; i++) {
    const [a, b] = [pts[i], pts[(i + 1) % 3]];
    if (abs(b[1] - a[1]) >= dist(a, b) * sin(UPRIGHT.triangle * DEGREE)) continue;
    a[1] = b[1] = (a[1] + b[1]) / 2;
    break;
  }
  return pts;
}

/** 四边形：对边差不多平行就摆成平行四边形；对角线差不多横平竖直就摆正（菱形），或者把一条边放平。 */
function levelQuad(p) {
  const center = mean(mean(p[0], p[2]), mean(p[1], p[3]));
  if (dist(mean(p[0], p[2]), mean(p[1], p[3])) > dist(p[0], p[2]) * 0.1) return p;
  let u = [(p[2][0] - p[0][0]) / 2, (p[2][1] - p[0][1]) / 2];
  let v = [(p[3][0] - p[1][0]) / 2, (p[3][1] - p[1][1]) / 2];
  const level = (w) => {
    const r = atan2(w[1], w[0]);
    const q = upright(r, UPRIGHT.quad);
    return q === r ? null : [Math.round(cos(q)) * hypot(...w), Math.round(sin(q)) * hypot(...w)];
  };
  const [uu, vv] = [level(u), level(v)];
  if (uu && vv) [u, v] = [uu, vv];
  else {
    for (const sign of [1, -1]) {
      const side = [u[0] + sign * v[0], u[1] + sign * v[1]];
      const flat = level(side);
      if (!flat) continue;
      const d = [(flat[0] - side[0]) / 2, (flat[1] - side[1]) / 2];
      u = [u[0] + d[0], u[1] + d[1]];
      v = [v[0] + sign * d[0], v[1] + sign * d[1]];
    }
  }
  const at = (w, sign) => [center[0] + sign * w[0], center[1] + sign * w[1]];
  return [at(u, -1), at(v, -1), at(u, 1), at(v, 1)];
}

// ------------------------------------------------------------- 拖动和画法

const isOpen = (shape) => shape.type === "line" || shape.type === "arrow";

function centerOf(shape) {
  if (!shape.pts) return [shape.x, shape.y];
  const n = shape.pts.length;
  return [0, 1].map((k) => shape.pts.reduce((sum, q) => sum + q[k], 0) / n);
}

/** 绕中心放大 k 倍。 */
function scaled(shape, k) {
  if (shape.type === "ellipse") return { ...shape, a: shape.a * k, b: shape.b * k };
  if (shape.type === "rect") return { ...shape, w: shape.w * k, h: shape.h * k };
  const c = centerOf(shape);
  return { ...shape, pts: shape.pts.map((q) => [c[0] + (q[0] - c[0]) * k, c[1] + (q[1] - c[1]) * k]) };
}

/**
 * 认出以后笔不抬接着拖，笔从 ``from`` 到了 ``to``：直线和箭头挪终点，其余绕中心放大缩小。
 * ``level`` 为 false 时不摆正（沿着尺子画的线）。
 */
export function drag(shape, from, to, level = true) {
  if (isOpen(shape)) {
    const moved = { ...shape, b: [shape.b[0] + to[0] - from[0], shape.b[1] + to[1] - from[1]] };
    return level ? neaten(moved) : moved;
  }
  const c = centerOf(shape);
  return scaled(shape, max(0.15, dist(to, c) / (dist(from, c) || 1)));
}

/** 不画到纸外面去（笔记左右两边、固定大小的画布）：直线收回到边上，其余先挪进来，还放不下就缩小。 */
export function keepInside(shape, limits) {
  if (!limits) return shape;
  const { x0, x1, y0, y1 = Infinity } = limits;
  const inside = ([x, y]) => [max(x0, min(x1, x)), max(y0, min(y1, y))];
  if (isOpen(shape)) return { ...shape, a: inside(shape.a), b: inside(shape.b) };
  let box = boundsOf(cornersOf(shape));
  const fit = min(1, (x1 - x0) / box.w, (y1 - y0) / box.h);
  const out = fit < 1 ? scaled(shape, fit) : { ...shape };
  box = boundsOf(cornersOf(out));
  const dx = max(0, x0 - box.x0) + min(0, x1 - box.x1);
  const dy = max(0, y0 - box.y0) + min(0, y1 - box.y1);
  if (!dx && !dy) return out;
  if (out.pts) out.pts = out.pts.map(([x, y]) => [x + dx, y + dy]);
  else [out.x, out.y] = [out.x + dx, out.y + dy];
  return out;
}

/** 折线的转角。直线两个；矩形、三角形、四边形首尾是同一个点；箭头是杆子、一撇、回到尖上、另一撇。 */
function cornersOf(shape) {
  if (shape.type === "line") return [shape.a, shape.b];
  if (shape.type === "arrow") {
    const { a, b } = shape;
    const r = atan2(b[1] - a[1], b[0] - a[0]);
    const head = min(shape.head, dist(a, b) * WIDE_HEAD_OF_SHAFT);
    const barb = (turn) => [b[0] - head * cos(r + turn), b[1] - head * sin(r + turn)];
    return [a, b, barb(HEAD_ANGLE), b, barb(-HEAD_ANGLE)];
  }
  if (shape.type === "ellipse") return extremes(shape).map((t) => around(shape, t));
  const corners = shape.type === "rect" ? rectPoints(shape) : shape.pts;
  return [...corners, corners[0]];
}

const around = ({ x, y, a, b, r }, t) => [
  x + a * cos(t) * cos(r) - b * sin(t) * sin(r),
  y + a * cos(t) * sin(r) + b * sin(t) * cos(r),
];

/** 椭圆最右、最下、最左、最上的点，再回到最右：参数的值，由小到大。 */
function extremes({ a, b, r }) {
  const right = atan2(-b * sin(r), a * cos(r));
  const down = atan2(b * cos(r), a * sin(r));
  const next = right + ((down - right) % PI + PI) % PI;
  return [right, next, right + PI, next + PI, right + 2 * PI];
}

/** 椭圆的点。``sag``：折线离圆弧最多多远。上下左右四个点连着放三个，和转角一样。 */
function ellipseOutline(shape, sag, sharp) {
  const step = 2 * Math.acos(1 - sag / max(shape.a, 2 * sag));
  const stops = extremes(shape);
  const out = [];
  stops.forEach((t, i) => {
    // 平滑会把每个点往里带一点（1:2:1），连放的点不会动：先挪到平滑以后的位置，圆上才没有包
    const [p, q, s] = [t - step, t, t + step].map((v) => around(shape, v));
    const stop = sharp ? q : [0, 1].map((k) => (p[k] + 2 * q[k] + s[k]) / 4);
    out.push(stop);
    if (i + 1 === stops.length) return;
    if (i) out.push(stop, stop);
    const n = max(2, Math.ceil((stops[i + 1] - t) / step));
    for (let k = 1; k < n; k++) out.push(around(shape, t + ((stops[i + 1] - t) * k) / n));
  });
  out[out.length - 1] = out[0];
  return out;
}

/**
 * 图形画成一笔的点（``[[x, y], …]``）。边上的点最多隔 ``step``：橡皮按点切断笔画，隔得太远切不准。
 *
 * 转角连着放三个一样的点，圆的上下左右四处也是：画笔的平滑（stroke.js 的 pathOf）就不会把角削掉。
 * ``flat`` 是扁笔尖的荧光笔，封闭图形的每个点都放两个。荧光笔从这些重复的点认出图形，只涂一层、
 * 用圆笔尖，见 stroke.js 的 drawnShape。
 */
export function outline(shape, { step = 12, flat = false } = {}) {
  const twice = flat && !isOpen(shape);
  const out = shape.type === "ellipse" ? ellipseOutline(shape, step > 12 ? 0.25 : 0.1, twice) : straightEdges(shape, step);
  if (!twice) return out;
  return out.flatMap((q, i) => (i && i + 1 < out.length && q !== out[i - 1] && q !== out[i + 1] ? [q, q] : [q]));
}

function straightEdges(shape, step) {
  const corners = cornersOf(shape);
  const out = [corners[0]];
  for (let i = 1; i < corners.length; i++) {
    const [p, q] = [corners[i - 1], corners[i]];
    // 箭头的杆中间至少留一个点：每个点都写了不止一遍的，画的时候会当成封闭图形，换成圆笔尖（stroke.js 的 drawnShape）
    const n = max(shape.type === "arrow" && i === 1 ? 2 : 1, Math.ceil(dist(p, q) / step));
    for (let k = 1; k < n; k++) out.push([p[0] + ((q[0] - p[0]) * k) / n, p[1] + ((q[1] - p[1]) * k) / n]);
    out.push(q);
    if (i + 1 < corners.length) out.push(q, q);
  }
  return out;
}
