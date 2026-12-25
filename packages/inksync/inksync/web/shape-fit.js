// 形状识别的几何：一笔像不像直线、箭头、圆和椭圆、矩形、三角形、四边形，认出来以后画成什么样。
//
// 纯计算，坐标一律是屏幕像素（``[[x, y], …]``），不碰事件和画布。什么时候调用见 input-shape.js，
// 停顿和直线的门槛在 shape.js。
//
// 原则（docs/backlog/037-shape-recognition-v2.md）：变错比没变糟，拿不准就返回 null，笔迹保持原样。
// 每种封闭图形各算一个最合适的，比笔迹到边的距离，也比边到笔迹的距离，选最贴的；都不够贴就不认。

import { LINE_DETOUR, LINE_MIN_PX, isLine } from "./shape.js";

const DEGREE = Math.PI / 180;
// 封闭图形的长边至少这么长（约 1 厘米）：再小的多半是字母、数字里的圈，0 和椭圆分不出来
export const CLOSED_MIN_PX = 56;
// 一笔画完的箭头，杆子至少这么长：汉字的钩、数字 1 和 7 也是一条线带一个小折
export const ARROW_MIN_PX = 60;
// 只画了一侧倒钩的更像竖钩、斜钩，杆子要更长、更直
const HALF_ARROW_MIN_PX = 90;
// 一笔画完的箭头，杆子最多弯多少（占杆子长度）
const BOWED = 0.15;
// 一笔画完的两撇：和杆子的夹角、最长占杆子多少、短的至少是长的多少、最多弯多少
const BARBS = { closed: 10 * DEGREE, open: 80 * DEGREE, longest: 0.8, even: 0.2, triangle: 0.5, bent: 0.3, loose: 0.55, back: 0.2 };
// 杆子只画到头的底边的箭头：从哪里起找底边，在底边拐多急，杆子最多弯多少，尖上拐多急；两条边和杆子的夹角、短的至少是长的多少、
// 最长占杆子多少、最多弯多少；尖最多偏开杆子多少，两个角离底边多远，画完另一侧还能画多长（占边长）
const CAP = {
  from: 0.35, turn: 40 * DEGREE, bow: 0.1, sharp: 50 * DEGREE, closed: 12 * DEGREE, open: 65 * DEGREE, even: 0.4,
  longest: 0.6, bent: 0.25, aside: 0.4, base: 0.6, after: 1.6,
};
// 两撇都画在同一侧、几乎叠着的：杆子最多弯多少，那一撇占杆子多少、张开多少、最多弯多少，回来时离尖最多差多少，
// 到了尖上还能往前甩多远（后面四个占那一撇的长度）
const RETRACED = { bow: 0.04, shortest: 0.1, longest: 0.45, closed: 13 * DEGREE, open: 54 * DEGREE, bent: 0.15, miss: 0.25, past: 1.6 };
// 一侧倒钩停住就算箭头：杆子至少多长、最多弯多少，倒钩张开多少
const CLEAR_HOOK = { shaft: 150, bow: 0.03, closed: 20 * DEGREE, open: 50 * DEGREE };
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
const UPRIGHT = { line: 3, ellipse: 10, rect: 8, triangle: 6, quad: 8 };
// 角两边各看 ``reach`` 个点（一共 SAMPLES 个），笔迹转过的角度要占多边形这个角的这么多倍。真人画的九成八以上
// 每个角都在 0.6 以上，写得大的 D、j 不到 0.6
const CORNER = { reach: 6, least: 0.6, most: 1.5 };
// 边挪到笔迹中间时，角最多跟着挪这么远，占图形大小的比例
const SETTLE = 0.12;
// 四边形的角歪到什么程度就不是画歪了的矩形：对角一起歪（平行四边形、菱形）平均 ``lean``，或者有一个角歪了 ``most``。
// 真人画的矩形九成五以上歪得比这少，平行四边形和菱形九成五以上比这多
const SKEW = { lean: 12 * DEGREE, most: 22 * DEGREE };
// 摆正以后平均离笔迹最多这么远，占图形大小的比例
const RECT_SHIFT = 0.035;
// 长短轴、长宽差不到这么多就是正圆、正方形
const ROUND = 0.85;
const SQUARE = 0.88;

// 封闭图形要多贴才算，占图形大小（外框对角线）的比例：笔迹到边的平均和最大距离、边到笔迹的最大距离。
// 用公开的真人笔画校准过（tests/js/shape-real.test.mjs）。三角形的角画得圆、圆画得不够圆的多一点，各自放宽；
// 椭圆再放宽，圈一段字的不规则的圈就会变
const TIGHT = { mean: 0.009, max: 0.075, gap: 0.09 };
const FIT = {
  size: CLOSED_MIN_PX,
  score: Infinity,
  rect: TIGHT,
  quad: TIGHT,
  triangle: { mean: 0.017, max: 0.09, gap: 0.11 },
  ellipse: { mean: 0.026, max: 0.09, gap: 0.09 },
};
// 剪掉头尾以后才像的，要更大、更贴：剪一刀，随手圈的圈和写得大的 0、O 也会更像图形。四边形怎么放都能贴得紧，
// 它的分数（见 offer 的 weight）也不能超过 score
const TRIMMED = { mean: 0.009, max: 0.06, gap: 0.06 };
const TRIMMED_FIT = {
  size: 70,
  score: 0.022,
  rect: TRIMMED,
  quad: TRIMMED,
  triangle: { ...TRIMMED, mean: 0.017 },
  ellipse: { ...TRIMMED, mean: 0.022 },
};
// 四边形的平均距离不到椭圆的这么多倍，就不是椭圆。真人画的圆很少低于它
const STRAIGHT_SIDED = 0.6;
// 首尾最多隔这么远还算画成了一圈
const OPENING = 0.22;

// 判之前剪掉头尾多出来的。手画的起笔、收笔常带一小截不属于图形的：起笔先往回钩一下，一圈画完又多画
// 一段，两条边在角上交叉以后冲过头。最多剪这么多，占整笔长度的比例
const HEAD = 0.15;
const TAIL = 0.2;
// 从椭圆上剪下来的一截最多离它这么远，占图形大小的比例。造的笔画里多画一截的
// 最多 0.145，字母 a 的尾巴从 0.167 起
const STRAY = 0.155;
// 剪下来的两截，短的、长的最多多长，占留下那一圈大小的比例。真人画的三角形、方形，两头都冲出去时
// 短的九成九不到 0.14；一笔写的 x、删除号从 0.28 起
const OVERSHOOT = { short: 0.2, long: 0.4 };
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
    // 首尾之间没接上的那一段不算少画，能差多远由 OPENING 管
    gap = max(gap, min(d, toSegment(q, points[0], last(points))));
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

/**
 * 多边形的每条边挪到那一段笔迹的正中间，再求相邻两边的交点。手画的边是弯的、角是圆的，顶点取在笔迹上时，
 * 整条边都在笔迹的一侧，量出来比眼睛看到的歪。挪了以后角跑得太远的（两条边快平行了）不挪。
 */
function settled(polygon, points, size) {
  const n = polygon.length;
  const sides = polygon.map(() => []);
  for (const q of points) {
    let best = 0;
    let near = Infinity;
    for (let i = 0; i < n; i++) {
      const d = toSegment(q, polygon[i], polygon[(i + 1) % n]);
      if (d < near) [near, best] = [d, i];
    }
    sides[best].push(q);
  }
  const lines = sides.map((list, i) => (list.length < 4 ? { at: polygon[i], r: angleOf(polygon[i], polygon[(i + 1) % n]) } : middleLine(list)));
  return polygon.map((corner, i) => {
    const [one, two] = [lines[(i + n - 1) % n], lines[i]];
    const k = sin(two.r - one.r);
    if (abs(k) < 0.15) return corner;
    const t = ((two.at[0] - one.at[0]) * sin(two.r) - (two.at[1] - one.at[1]) * cos(two.r)) / k;
    const moved = [one.at[0] + t * cos(one.r), one.at[1] + t * sin(one.r)];
    return dist(moved, corner) < size * SETTLE ? moved : corner;
  });
}

const angleOf = (a, b) => atan2(b[1] - a[1], b[0] - a[0]);

/** 从 ab 拐到 cd 转过多少，不分左右。 */
function between(a, b, c, d) {
  const turn = abs(angleOf(a, b) - angleOf(c, d));
  return min(turn, 2 * PI - turn);
}

/** 离一串点最近的直线（垂直距离的平方和最小）：经过 ``at``，方向 ``r``。 */
function middleLine(points) {
  const at = [0, 1].map((k) => points.reduce((sum, q) => sum + q[k], 0) / points.length);
  let [xx, yy, xy] = [0, 0, 0];
  for (const [x, y] of points) {
    xx += (x - at[0]) ** 2;
    yy += (y - at[1]) ** 2;
    xy += (x - at[0]) * (y - at[1]);
  }
  return { at, r: atan2(2 * xy, xx - yy) / 2 };
}

const anglesOf = (quad) =>
  quad.map((b, i) => {
    const turn = abs(angleOf(b, quad[(i + 3) % 4]) - angleOf(b, quad[(i + 1) % 4]));
    return min(turn, 2 * PI - turn);
  });

/**
 * 笔迹在多边形的每个角上真的急转了没有。圆弧也能用几个角凑得很贴（字母 D、画得有点方的圆），但它是慢慢转的；
 * 在角上打了个圈的（字母 l、t 的连笔）转得又太多。
 */
function crisp(polygon, loop) {
  const n = polygon.length;
  const ink = (k) => loop[(k + 2 * loop.length) % loop.length];
  return polygon.every((corner, i) => {
    let nearest = 0;
    loop.forEach((q, k) => {
      if (dist(q, corner) < dist(loop[nearest], corner)) nearest = k;
    });
    const want = between(polygon[(i + n - 1) % n], corner, corner, polygon[(i + 1) % n]);
    const turned = [-2, 0, 2].map((shift) => {
      const k = nearest + shift;
      return between(ink(k - CORNER.reach), ink(k - 1), ink(k + 1), ink(k + CORNER.reach));
    });
    return max(...turned) > want * CORNER.least && max(...turned) < want * CORNER.most;
  });
}

/** 四个角都要像角：接近平角的那个其实在一条边上，是三角形。 */
const cornered = (quad) => anglesOf(quad).every((angle) => angle > PI / 9 && angle < PI * 0.83);

/** 是故意画斜的，不是画歪了的矩形。 */
function skewed(quad) {
  const off = anglesOf(quad).map((angle) => angle - PI / 2);
  return abs(off[0] - off[1] + off[2] - off[3]) / 4 > SKEW.lean || max(...off.map(abs)) > SKEW.most;
}

/** 原样认一次；认不出，剪掉头尾多出来的再认一次。 */
function closedShape(pts, length) {
  if (length > sizeOf(pts) * 5) return null; // 来回涂
  // 起笔往圈里钩得深的，钩尖离收笔最近，要先去掉一小截才对得上
  return closedLoop(pts, FIT) || trimmedLoop(pts) || trimmedLoop(pts, HEAD / 2);
}

/**
 * 剪掉头尾再认。剪下来的一截离椭圆远的不认：那是字母 a、σ 的尾巴，不是多画的一段。多边形的边冲过头可以冲得远，
 * 但不能两头都长：那是一笔写的 x、删除号，剪掉两头剩一个三角形。
 */
function trimmedLoop(pts, from = 0) {
  const { loop, ends } = trimmed(pts, from);
  const shape = closedLoop(loop, TRIMMED_FIT);
  if (!shape) return null;
  if (shape.type === "ellipse") return closeness(ends.flat(), ellipsePoints(shape, 48), sizeOf(loop)).max > STRAY ? null : shape;
  const [short, long] = ends.map((end) => lengthOf(end) / sizeOf(loop)).sort((a, b) => a - b);
  return short > OVERSHOOT.short || long > OVERSHOOT.long ? null : shape;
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
 * 一段，两段并排）。``from``：开头这么大比例的先不要。``loop`` 是留下的一圈，``ends`` 是剪下来的头和尾。
 */
function trimmed(pts, from = 0) {
  const head = Math.floor(SAMPLES * HEAD);
  const tail = Math.ceil(SAMPLES * (1 - TAIL));
  let best = null;
  for (let i = Math.floor(SAMPLES * from); i < head; i++) {
    for (let j = pts.length - 2; j >= tail; j--) {
      const at = crossing(pts[i], pts[i + 1], pts[j], pts[j + 1]);
      if (at) return { loop: [at, ...pts.slice(i + 1, j + 1), at], ends: [[...pts.slice(0, i + 1), at], [at, ...pts.slice(j + 1)]] };
      const d = dist(pts[i], pts[j]);
      if (!best || d < best.d) best = { d, i, j };
    }
  }
  return { loop: pts.slice(best.i, best.j + 1), ends: [pts.slice(0, best.i + 1), pts.slice(best.j)] };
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
  const triangle = triangleOf(hull);
  if (areaOf(triangle) > size * size * 0.05) {
    const sides = settled(triangle, loop, size);
    if (crisp(sides, loop)) offer({ type: "triangle", pts: sides }, sides);
  }
  // 角都差不多是直角的，画的是矩形
  const drawn = quadOf(hull);
  const quad = drawn && settled(drawn, loop, size);
  const rect = rectOf(loop, hull);
  const slanted = quad && areaOf(quad) > max(size * size * 0.08, areaOf(triangle) * 1.3) && cornered(quad) && skewed(quad);
  // 四个角随便放总能贴得更紧，要明显更好才算。矩形像不像也拿手画的四条边比：画得有点梯形的，摆正了会离笔迹远一些
  if (slanted && crisp(quad, loop)) offer({ type: "quad", pts: quad }, quad, 1.45);
  else if (!(quad && skewed(quad)) && min(rect.w, rect.h) > size * 0.12) {
    const sides = quad && closeness(loop, rectPoints(rect), size).mean < RECT_SHIFT ? quad : rectPoints(rect);
    if (crisp(sides, loop)) offer(rect, sides);
  }
  found.sort((a, b) => a.score - b.score);
  const [best] = found;
  if (!best) return null;
  // 四条直边比椭圆贴得多，只是有个角画圆了，没算成四边形：是个方框或菱形，不能变成椭圆
  if (best.shape === ellipse && quad && closeness(loop, quad, size).mean < best.fit.mean * STRAIGHT_SIDED) return null;
  const most = limits[best.shape.type];
  if (best.score > limits.score || best.fit.mean > most.mean || best.fit.max > most.max || best.fit.gap > most.gap) return null;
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
  return arrowAt(pts, tip, 0, width) || cappedArrow(pts, width);
}

/** 杆子只画到头的底边：拐到一侧的角，再到尖，再画另一侧，最后可能收回底边。 */
function cappedArrow(pts, width) {
  for (let base = Math.floor(SAMPLES * CAP.from); base < SAMPLES - 12; base++) {
    const [from, end] = [pts[0], pts[base]];
    const shaft = dist(from, end);
    if (shaft < ARROW_MIN_PX) continue;
    if (between(pts[base - 4], end, end, pts[base + 3]) < CAP.turn || bulge(pts, 0, base, from, end) > shaft * CAP.bow) continue;
    const at = against(from, end);
    const head = pts.slice(base);
    const placed = head.map(at);
    let tip = 0;
    placed.forEach(([back], k) => {
      if (back < placed[tip][0]) tip = k;
    });
    // 尖两边各自离杆子最远的一点
    const side = placed[1 + Math.floor(tip / 2)][1] < 0 ? -1 : 1;
    let [one, two] = [0, tip];
    placed.forEach(([, off], k) => {
      if (k <= tip && off * side > placed[one][1] * side) one = k;
      if (k >= tip && off * side < placed[two][1] * side) two = k;
    });
    const point = placed[tip];
    const wide = [(placed[one][1] - point[1]) * side, (point[1] - placed[two][1]) * side];
    const deep = [placed[one][0] - point[0], placed[two][0] - point[0]];
    const arms = [dist(head[one], head[tip]), dist(head[tip], head[two])];
    const size = (arms[0] + arms[1]) / 2;
    // 尖要急转，字母 b 的肚子是圆着过去的
    if (between(head[max(0, tip - 4)], head[tip], head[tip], head[min(head.length - 1, tip + 4)]) < CAP.sharp) continue;
    if (min(...arms) < max(8, max(...arms) * CAP.even) || max(...arms) > shaft * CAP.longest) continue;
    if (abs(point[1]) > size * CAP.aside) continue;
    if ([0, 1].some((k) => atan2(wide[k], deep[k]) < CAP.closed || atan2(wide[k], deep[k]) > CAP.open)) continue;
    if (abs(placed[one][0]) > size * CAP.base || abs(placed[two][0]) > size * CAP.base) continue;
    if (bulge(head, one, tip, head[one], head[tip]) > max(arms[0] * CAP.bent, 3)) continue;
    if (bulge(head, tip, two, head[tip], head[two]) > max(arms[1] * CAP.bent, 3)) continue;
    // 画完另一侧，最多再收回底边
    if (lengthOf(head.slice(two)) > size * CAP.after) continue;
    return { type: "arrow", a: from, b: head[tip], head: headLength(dist(from, head[tip]), size, width) };
  }
  return null;
}

/** 尖在第 ``tip`` 个点的话像不像箭头。``over``：倒钩最多冲过尖多远（占杆子的比例），0 是不查。 */
function arrowAt(pts, tip, over, width) {
  if (tip < 6 || tip > SAMPLES - 5) return null;
  const [from, to] = [pts[0], pts[tip]];
  const shaft = dist(from, to);
  if (shaft < ARROW_MIN_PX) return null;
  const straight = against(from, to);
  // 杆子差不多直就行；靠近尖的四成不看，有人先画一侧倒钩再过尖
  let bow = 0;
  for (let i = 0; i < tip; i++) {
    const [back, side] = straight(pts[i]);
    if (back > shaft * 0.4) bow = max(bow, abs(side));
  }
  if (bow > shaft * BOWED || lengthOf(pts.slice(0, tip + 1)) > shaft * LINE_DETOUR) return null;
  const head = pts.slice(tip);
  if (over && head.some((q) => straight(q)[0] < -shaft * over)) return null;
  const arrow = (size, half) => ({ type: "arrow", a: from, b: to, head: headLength(shaft, size, width), ...(half && { half }) });
  // 杆子弯的，倒钩张开多少要按靠近尖的那一截的方向算
  const size = barbsOf(head, shaft, straight) || barbsOf(head, shaft, against(pts[Math.floor(tip * 0.6)], to));
  if (size) return arrow(size);
  const both = bow <= shaft * RETRACED.bow && retraced(head, shaft, straight);
  if (both) return arrow(both);
  const hook = bow <= shaft * 0.1 && hookSide(pts, tip, shaft, straight);
  return hook ? arrow(hook.size, hook.half) : null;
}

/** 站在尖 ``to`` 上往 ``from`` 看：``[往回多远, 往旁边多远]``，旁边的正负是哪一侧。 */
function against(from, to) {
  const shaft = dist(from, to);
  const [ux, uy] = [(to[0] - from[0]) / shaft, (to[1] - from[1]) / shaft];
  return ([x, y]) => [(to[0] - x) * ux + (to[1] - y) * uy, (x - to[0]) * uy - (y - to[1]) * ux];
}

/**
 * 尖以后画的 ``head`` 是不是左右两撇：画一撇、回到尖上、画另一撇，或者从一撇的末端直接连到另一撇的末端（小三角）。
 * 是就返回两撇有多长，不是返回 0。``at`` 见 against。
 */
function barbsOf(head, shaft, at) {
  const placed = head.map(at);
  let [i, j] = [0, 0];
  placed.forEach(([, side], k) => {
    if (side < placed[i][1]) i = k;
    if (side > placed[j][1]) j = k;
  });
  if (i > j) [i, j] = [j, i];
  const tip = head[0];
  const reach = max(dist(tip, head[i]), dist(tip, head[j]));
  // 两撇之间最往前的一点：画完一撇又回到了尖上
  let again = i;
  for (let k = i; k <= j; k++) if (placed[k][0] < placed[again][0]) again = k;
  const forth = (k) => placed[k][0] - placed[again][0] > dist(head[k], head[again]) * BARBS.back;
  const returned = forth(i) && forth(j) && abs(placed[again][1]) < reach * 0.5;
  // 回来常常对不准尖，第二撇从回来的地方量
  const starts = [0, returned ? again : 0];
  const long = [i, j].map((k, n) => dist(head[starts[n]], head[k]));
  if (max(...long) > shaft * BARBS.longest || min(...long) < max(...long) * BARBS.even) return 0;
  const least = max(3, min(shaft * 0.03, 8));
  for (const [n, k] of [i, j].entries()) {
    const back = placed[k][0] - placed[starts[n]][0];
    const side = abs(placed[k][1] - placed[starts[n]][1]);
    const open = atan2(side, back);
    if (side < least || open < BARBS.closed || open > BARBS.open) return 0;
  }
  const bent = (from, to, most) => bulge(head, from, to, head[from], head[to]) > max(dist(head[from], head[to]) * most, 3);
  // 第一撇要直着出去：字母 b、p 的肚子是弯的
  if (bent(0, i, BARBS.bent)) return 0;
  if (returned) return bent(again, j, BARBS.loose) ? 0 : (long[0] + long[1]) / 2;
  // 没回到尖上就画另一侧的，是一笔画的小三角，最后要收回尖上；不收回来的是 x、删除号、连笔的 t 和 j
  // 字母 b、D 的肚子也收回来，但只鼓在一侧，边是弯的
  if (dist(last(head), tip) > reach * 0.6 || min(...long) < max(...long) * BARBS.triangle) return 0;
  return bent(i, j, BARBS.bent) || bent(j, head.length - 1, BARBS.bent) ? 0 : (long[0] + long[1]) / 2;
}

/**
 * 两撇画在了同一侧：折出去一撇，几乎沿原路折回尖上，可能再甩过尖一截。返回那一撇有多长，不像返回 0。
 * 只折出去不回来的不算，那是字母收笔的钩。
 */
function retraced(head, shaft, at) {
  const tip = head[0];
  const placed = head.map(at);
  let out = 0;
  placed.forEach(([back], k) => {
    if (back > placed[out][0]) out = k;
  });
  const long = dist(tip, head[out]);
  if (long < max(HEAD_MIN_PX, shaft * RETRACED.shortest) || long > shaft * RETRACED.longest) return 0;
  const open = atan2(abs(placed[out][1]), placed[out][0]);
  if (open < RETRACED.closed || open > RETRACED.open) return 0;
  let home = out;
  for (let k = out; k < head.length; k++) if (dist(head[k], tip) < dist(head[home], tip)) home = k;
  if (dist(head[home], tip) > long * RETRACED.miss) return 0;
  if (lengthOf(head.slice(home)) > long * RETRACED.past) return 0;
  const most = max(long * RETRACED.bent, 3);
  return bulge(head, 0, out, tip, head[out]) > most || bulge(head, out, home, head[out], head[home]) > most ? 0 : long;
}

/** 尖以后只往一侧折回来一小截，像画了一侧的倒钩：返回在哪一侧、多长。不像返回 null。 */
function hookSide(pts, tip, shaft, at) {
  if (shaft < HALF_ARROW_MIN_PX || bulge(pts, 0, tip, pts[0], pts[tip]) > shaft * 0.07) return null;
  const to = pts[tip];
  let out = tip;
  for (let i = tip; i < pts.length; i++) if (dist(pts[i], to) > dist(pts[out], to)) out = i;
  const [back, side] = at(pts[out]);
  const open = abs(side) / max(back, 1e-6);
  const long = dist(pts[out], to);
  // 要张开，要直，回来也要沿原路
  if (back < 14 || long > shaft * 0.55 || open < 0.25 || open > 3.5 || lengthOf(pts.slice(tip)) > shaft * 1.2) return null;
  if (bulge(pts, tip, out, to, pts[out]) > long * 0.12) return null;
  if (bulge(pts, out, pts.length - 1, to, pts[out]) > shaft * 0.05) return null;
  return { half: side > 0 ? 1 : -1, size: long };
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
  // 尖落在线端附近：顺着线可以差得多一点，画到线端前面的只要线端还在两撇中间就行；往旁边偏不行，
  // 不然线旁边写的字母 v 也会算上
  const atTip = (q, arm) =>
    back(q) <= max(16, min(length * 0.2, arm * 0.7)) && -back(q) <= max(16, arm * 1.1) && abs(side(q)) <= max(8, arm * 0.4);
  // 从 o 到 q 往回张开多少度，带正负：正的在一侧，负的在另一侧
  const opening = (q, o) => atan2(side(q) - side(o), back(q) - back(o));
  const opens = (angle) => abs(angle) > PI / 18 && abs(angle) < PI * 0.42;
  const [start, end] = [pts[0], last(pts)];
  const chord = dist(start, end);

  // 小三角：首尾接上，有一个角朝外。太大的是单独画的三角形
  if (chord < drawn * 0.25) {
    const size = sizeOf(pts);
    const inner = triangleOf(hullOf(pts));
    const corners = inner && settled(inner, pts, size);
    if (!corners || size > max(28, length * 0.55) || closeness(pts, corners, size).mean > 0.035) return null;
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

/**
 * 只有一侧倒钩就停住的，够不够清楚。字母 L、E、t 和两笔写的 x、T，收笔也是往一侧带一个小钩：写字的大小、杆子不够直、
 * 钩张得太开或者太贴的都不算，留着原样。没停住的不受这个限制，等另一侧画了再合（hookOf）。
 */
function clearHook(pts, { a, b }) {
  const shaft = dist(a, b);
  if (shaft < CLEAR_HOOK.shaft) return false;
  const at = against(a, b);
  const tip = pts.indexOf(b);
  if (bulge(pts, 0, tip, a, b) > shaft * CLEAR_HOOK.bow) return false;
  const [back, side] = at(pts.slice(tip).reduce((far, q) => (dist(q, b) > dist(far, b) ? q : far)));
  const open = atan2(abs(side), back);
  return open > CLEAR_HOOK.closed && open < CLEAR_HOOK.open;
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
  const pointed = arrow && dist(pts[0], last(pts)) > size * 0.12 && (!arrow.half || clearHook(pts, arrow));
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
function ellipseOutline(shape, sag) {
  const step = 2 * Math.acos(1 - sag / max(shape.a, 2 * sag));
  const stops = extremes(shape);
  const out = [];
  stops.forEach((t, i) => {
    const stop = around(shape, t);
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
 * 转角连着放三个一样的点，圆的上下左右四处也是；``flat`` 是扁笔尖的荧光笔，封闭图形的每个点都放两个。
 * stroke.js 的 drawnShape 从这些重复的点认出图形：钢笔、马克笔不再平滑它，角不会被削掉；荧光笔只涂一层、
 * 用圆笔尖。
 */
export function outline(shape, { step = 12, flat = false } = {}) {
  const twice = flat && !isOpen(shape);
  const out = shape.type === "ellipse" ? ellipseOutline(shape, step > 12 ? 0.25 : 0.1) : straightEdges(shape, step);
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
