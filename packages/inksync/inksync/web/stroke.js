// 笔画几何：把采样点变成可填充的轮廓。
//
// 两种笔尖，都照着苹果的 PencilKit 对过（tools/pencilkit，docs/backlog/039-sharp-turns.md）：
//
// * 钢笔和马克笔是圆的：一条笔画是一条闭合轮廓（strokeOutline），一次 fill；
// * 荧光笔是竖着拿的扁笔尖：笔尖沿路径扫过的地方就是墨（strokeSweep），横着画宽、竖着画细，
//   往回折的地方叠第二层，颜色更深。
//
// 形状在世界坐标里生成并缓存成 Path2D，缩放和平移时直接复用。

import { kindOf } from "./kinds.js";
import { TAU, clamp } from "./util.js";
import { getStrokeOutlinePoints, getStrokePoints } from "./vendor/perfect-freehand.js";

export const TOOLS = {
  pen: { alpha: 1, scale: 1 },
  marker: { alpha: 1, scale: 2.6 },
  highlighter: { alpha: 0.8, scale: 6 },
};

// 荧光笔最少的浓度，给黑色这样的深颜色用，见 inkAlpha
const HIGHLIGHT_MIN_ALPHA = 0.3;

/**
 * 这一笔的不透明度，两位小数。
 *
 * 荧光笔不把字盖淡（inkBlend），浅颜色浓到 0.8 黑字照样是黑的。深颜色涂在字上，字和涂的颜色
 * 就分不开了，所以颜色越深越淡，黑色降到 0.3。
 */
export function inkAlpha(stroke) {
  const { alpha } = TOOLS[stroke.tool] || TOOLS.pen;
  if (stroke.tool !== "highlighter") return alpha;
  const channel = (at) => parseInt(stroke.color.slice(at, at + 2), 16) || 0;
  const luma = (0.299 * channel(1) + 0.587 * channel(3) + 0.114 * channel(5)) / 255;
  const light = clamp((luma - 0.15) / 0.3, 0, 1);
  return Math.floor((HIGHLIGHT_MIN_ALPHA + (alpha - HIGHLIGHT_MIN_ALPHA) * light) * 100 + 0.5) / 100;
}

/**
 * 这一笔怎么和底下的东西混在一起。
 *
 * 荧光笔取两者里深的那个：黑字还是黑的，同一种颜色叠几层越来越接近笔的本色，和苹果的一样。用相乘
 * 的话黑字也不变，但黄色叠两层就成了橙色。深色纸（``dark``）上反过来，取浅的那个。
 */
export function inkBlend(stroke, dark) {
  if (stroke.tool !== "highlighter") return "source-over";
  return dark ? "lighten" : "darken";
}

// 压感通道的膝点。iPad Safari 报的 `event.pressure` 不是铺满 0～1 的：真机录像里
// 一整段手写都挤在 0.007～0.125（中位数 0.028），也就是说有用的量程只有八分之一。
// 所以先把读数按膝点展开再算粗细，`KNEE` 取 0.05——正好让「放松写字」的 0.028 落在
// 0.38 左右，往上还留着加力的余量。
const PEN_KNEE = 0.05;

// 展开之后的曲线。`FLOOR` 是压感趋零时还剩多少（不能真收到 0，中途一次低读数会
// 把线掐断），`FLOOR + (1 - FLOOR) = 1` 保证「用满力就是设定的线宽」——这一条和
// 以前一样，线宽滑块的含义没变。指数 1.2 是按「0.028 仍然画出设定线宽的 0.45 倍」
// 定的，所以这次改动不会让已经写好的字整体变粗或变细，只是把粗细的动态范围拉开：
// 真机常用的 0.023～0.080 一段，以前是 0.448～0.497（差 11%），现在是 0.41～0.67
// （差 63%）。
const PEN_FLOOR = 0.2;
const PEN_GAMMA = 1.2;

/**
 * 压感读数展开成 0～1 的「力度」。
 *
 * 顺带说明为什么没有直接照搬 atrament：它的 `#getWeightWithPressure` 以 0.5 为轴，
 * 0.5 以下是 `weight * 2p`。这支笔报的是 0.028，照它算出来是设定线宽的 5.6%，
 * 一条头发丝。那条曲线假设设备把 0～1 用满，而 iPad Safari 并没有。
 */
export function penForce(pressure) {
  const p = clamp(pressure, 0, 1);
  return (p * (1 + PEN_KNEE)) / (p + PEN_KNEE);
}

/** 单点半径：钢笔跟随压感，马克笔等宽。荧光笔是扁笔尖，这里是它长边的一半。 */
export function strokeRadius(tool, width, pressure) {
  const half = Math.max(0.3, width / 2);
  if (tool !== "pen") return half;
  const force = penForce(pressure);
  return half * (PEN_FLOOR + (1 - PEN_FLOOR) * Math.pow(force, PEN_GAMMA));
}

/**
 * 反解：想让笔迹粗到设定线宽的 `factor` 倍，压感通道该存什么值。
 *
 * 鼠标、手指和不带压感的笔都没有压感读数，它们的粗细是另外算出来的（走得快就细），
 * 但文件里每个点只有一个压感字段，所以得把想要的粗细折回压感值再存。这样
 * `strokeRadius` 始终只是「压感 → 粗细」一个函数，导出 PDF 和重新打开文件都对得上。
 */
export function pressureForFactor(factor) {
  const f = clamp(factor, PEN_FLOOR, 1);
  const force = Math.pow((f - PEN_FLOOR) / (1 - PEN_FLOOR), 1 / PEN_GAMMA);
  return clamp((force * PEN_KNEE) / (1 + PEN_KNEE - force), 0, 1);
}

// 按下去之后墨不马上变细：力度降下来，粗细要走这么远（世界单位）才跟到差 1/e。抬笔前力度总要一路掉到零，
// 笔这时几乎不动，跟着变细的话每一笔的末尾都先细一截、鼓个球，粗笔还会裂开一道白缝（用户 2026-12-29）。
// PencilKit 收到同样的输入也是这样：抬笔时掉下去的力度不画，粗细停在抬笔之前（docs/backlog/039-sharp-turns.md）。
// 按走过的距离算，不按点数，外壳的密点和网页一帧一个点画出来一样。
const WIDTH_HOLD = 40;
// 末尾力度掉到粗细不到应有的 LIFTED、而且离停笔的地方不到半径的 LIFT_REACH 的点，是笔已经离开时打的小勾，不画
const LIFTED = 0.75;
const LIFT_REACH = 0.5;

/** 每个采样点实际画多粗（半径）：变粗马上跟，变细要走出一段才跟，见 WIDTH_HOLD。 */
export function heldRadii(tool, width, flat) {
  const out = [];
  let held = 0;
  for (let i = 0; i + 2 < flat.length; i += 3) {
    const raw = strokeRadius(tool, width, flat[i + 2]);
    if (raw < held) {
      const dx = flat[i] - flat[i - 3];
      const dy = flat[i + 1] - flat[i - 2];
      held = raw + (held - raw) * Math.exp(-Math.sqrt(dx * dx + dy * dy) / WIDTH_HOLD);
    } else held = raw;
    out.push(held);
  }
  return out;
}

/** 去掉末尾抬笔时的小勾之后还剩几个点。``radii`` 见 heldRadii。 */
function pressedCount(tool, width, flat, radii) {
  let count = radii.length;
  while (count > 2 && strokeRadius(tool, width, flat[count * 3 - 1]) < radii[count - 1] * LIFTED) count -= 1;
  const x = flat[count * 3 - 3];
  const y = flat[count * 3 - 2];
  const reach = (radii[count - 1] || 0) * LIFT_REACH;
  for (let i = count * 3; i < flat.length; i += 3) {
    const dx = flat[i] - x;
    const dy = flat[i + 1] - y;
    // 真的带出去一段的（撇、挑）整段留着
    if (dx * dx + dy * dy > reach * reach) return radii.length;
  }
  return count;
}

// 起笔处先丢掉多长一段（世界单位），挡落笔时一两个像素的抖动。不能按笔宽算：13 宽的笔要走满
// 13 个单位才开始出墨，写小字时每个笔画的头都被吞掉一截。
const START_NOISE = 1;
// 荧光笔平滑时一个点最多挪这么远（世界单位）。手抖和读数的误差比这小；快写时采样点隔得很远，不拦着的话
// 弯会被削掉一大截
const MAX_NUDGE = 0.5;

// perfect-freehand 的两个参数：两侧轮廓点最少隔开笔宽的多少（它默认 0.5，急弯的外侧会缺一块），
// 路径跟着采样点走得多紧（就是它的默认值）。
const OUTLINE_SMOOTHING = 0.15;
const OUTLINE_STREAMLINE = 0.5;
// 送进 perfect-freehand 之前先把坐标放大这么多倍，出来再缩回去。它里面有一个写死的常数
// END_NOISE_THRESHOLD = 3：末端 3 个单位之内的轮廓点一律跳过，用来掐掉抬笔前的抖动。白板上 3 个单位
// 差不多是 13 宽的笔的半个半径，笔画末尾会先细一下再鼓个球；放大之后它相当于 0.3 个单位。其余参数
// 都是长度，一起放大，形状不变。
const INK_SCALE = 10;
// 形状识别画的图形（drawnShape）：点就在线上，不再平滑；前后两段方向的点积比这小就是转角，补一个圆。
// 手写的不能这样，采样稀的时候弯会断成一节一节
const DRAWN_CORNER = 0.7;

/**
 * 荧光笔走过的路径（``[x, y]``）：起笔的抖动去掉，每个点和前后两个点取加权平均（1:2:1）。
 *
 * 前后对称地取，路径才不会往弯的内侧偏。
 */
function pathOf(flat) {
  const raw = [];
  for (let i = 0; i + 2 < flat.length; i += 3) {
    const x = flat[i];
    const y = flat[i + 1];
    if (raw.length === 1 && i + 5 < flat.length) {
      const dx = x - raw[0][0];
      const dy = y - raw[0][1];
      if (dx * dx + dy * dy < START_NOISE * START_NOISE) continue;
    }
    raw.push([x, y]);
  }
  return raw.map((b, i) => {
    if (i === 0 || i + 1 === raw.length) return b;
    const a = raw[i - 1];
    const c = raw[i + 1];
    const dx = (a[0] - 2 * b[0] + c[0]) / 4;
    const dy = (a[1] - 2 * b[1] + c[1]) / 4;
    const k = Math.min(1, MAX_NUDGE / (Math.sqrt(dx * dx + dy * dy) || 1));
    return [b[0] + dx * k, b[1] + dy * k];
  });
}

/**
 * 墨的中心线，``[x, y, 半径]`` 首尾相接。橡皮和指针按它判断碰没碰到，不能按采样点连成的折线：路径平滑过，
 * 写得快时墨离采样点能有七八个单位，点在墨上却擦不掉。
 *
 * 轮廓连成穿过中点的曲线（quadPath），中心线也一样：每一段取两点的中点，和曲线上离这个点最近的地方。
 * 图形（``drawn``）的转角是尖的，照着点走。
 */
function midOf(points, size, drawn) {
  const at = ({ point: [x, y], pressure }) => [x / INK_SCALE, y / INK_SCALE, Math.max(0.35, pressure * size)];
  const mid = at(points[0]);
  for (let i = 1; i < points.length; i++) {
    const a = at(points[i - 1]);
    const b = at(points[i]);
    mid.push((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, Math.max(a[2], b[2]));
    if (drawn || i + 1 === points.length) mid.push(...b);
    else {
      const c = at(points[i + 1]);
      mid.push((a[0] + 6 * b[0] + c[0]) / 8, (a[1] + 6 * b[1] + c[1]) / 8, b[2]);
    }
  }
  return mid;
}

/**
 * 笔画的轮廓点列（钢笔和马克笔），结果缓存在 ``stroke._pts`` 上，它的 ``mid`` 是墨的中心线（见 midOf）。
 *
 * 由 perfect-freehand 算（vendor/perfect-freehand.js，改过的地方写在那个文件开头）。发现它画得不对，
 * 改那个文件和 ``whiteboard/freehand.py``，不要在这里另写一套：1.3.3 换成过自己写的，用录下来的密笔画
 * 看着没问题，iPad 网页一帧只报一个点，写出来的弯都成了折线（用户 2026-12-25）。
 *
 * 路径交给 streamline 平滑（形状识别画的图形不平滑，见 DRAWN_CORNER），粗细见 heldRadii。``cut`` 的两位是像素橡皮切出来的平口。
 */
export function strokeOutline(stroke) {
  if (stroke._pts) return stroke._pts;
  const flat = stroke.p;
  if (flat.length < 3) return []; // 对端刚落笔，点还没到
  const size = Math.max(stroke.w, 0.6);
  const { one: drawn } = drawnShape(flat);
  const cut = stroke.cut | 0;
  const radii = heldRadii(stroke.tool, stroke.w, flat);
  const count = cut & 2 ? radii.length : pressedCount(stroke.tool, stroke.w, flat, radii);
  const input = [];
  for (let i = 0; i < count * 3; i += 3) {
    // thinning 为 1 时半径正好是 size × 压感，所以把想要的半径折成那个压感
    const pressure = radii[i / 3] / size;
    // 图形的转角是几个一样的点（drawnShape），库里两点间的方向要有长度，只留一个
    if (drawn && i && flat[i] === flat[i - 3] && flat[i + 1] === flat[i - 2]) continue;
    input.push([flat[i] * INK_SCALE, flat[i + 1] * INK_SCALE, pressure]);
  }
  // 两步分开调：getStroke 拿笔宽当起笔处丢掉的长度，见 START_NOISE
  const points = getStrokePoints(input, {
    size: START_NOISE * INK_SCALE,
    streamline: drawn ? 0 : OUTLINE_STREAMLINE,
    last: true,
  });
  const out = getStrokeOutlinePoints(points, {
    size: size * INK_SCALE,
    thinning: 1,
    smoothing: OUTLINE_SMOOTHING,
    corner: drawn ? DRAWN_CORNER : 0,
    simulatePressure: false,
    last: true,
    start: { cap: !(cut & 1) },
    end: { cap: !(cut & 2) },
  });
  for (const q of out) {
    q[0] /= INK_SCALE;
    q[1] /= INK_SCALE;
  }
  out.mid = midOf(points, size, drawn);
  return (stroke._pts = out);
}

/**
 * 把轮廓点列画成闭合路径：二次贝塞尔穿过相邻两点的中点，顶点当控制点。
 *
 * 路径上的点隔得远时（笔走得快），连出来的是曲线，不是看得出来的折线。
 */
function quadPath(path, pts) {
  const len = pts.length;
  if (len < 4) return;
  path.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < len - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    path.quadraticCurveTo(a[0], a[1], (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
  }
  path.closePath();
}

// ------------------------------------------------------- 荧光笔的扁笔尖
//
// 尺寸照 PencilKit 的 marker 量的：笔尖竖着，长是线宽 w，厚是长的 0.26 倍，四角略圆；方向固定，
// 不跟着笔的方位角转（在模拟器里转方位角，它记下来的方向也不变）。
//
// 笔尖是凸的，从一个点挪到下一个点扫过的地方是两个笔尖的凸包，整条笔画就是这些凸包的并集：同向绕的
// 子路径用 nonzero 填充正好是并集，没有缝也没有洞。

const NIB_THICKNESS = 0.26;
const NIB_CORNER = 0.07;
// 封闭图形用的圆笔尖，半径是 w 的多少：粗细在扁笔尖横着画和竖着画的中间
const EVEN_NIB = 0.25;
// 圆上看得出折线，抽稀的容差小一些
const EVEN_TOLERANCE = 1 / 1000;
// 扫过的路径抽稀到差 w 的多少：每个点都要画一个凸包，挨得太近的点只是白费
const SWEEP_TOLERANCE = 1 / 250;
// 半径为 1 的四分之一圆弧上的四个点（0°、30°、60°、90°）
const HALF_SQRT3 = Math.sqrt(3) / 2;
const QUARTER = [[1, 0], [HALF_SQRT3, 0.5], [0.5, HALF_SQRT3], [0, 1]];
// 圆笔尖是二十四边形，也分四份：0°、15°、…、75°
const COS15 = (Math.sqrt(6) + Math.sqrt(2)) / 4;
const SIN15 = (Math.sqrt(6) - Math.sqrt(2)) / 4;
const HALF_SQRT2 = Math.sqrt(2) / 2;
const ROUND = [[1, 0], [COS15, SIN15], [HALF_SQRT3, 0.5], [HALF_SQRT2, HALF_SQRT2], [0.5, HALF_SQRT3], [SIN15, COS15]];

/**
 * 是不是形状识别画出来的一笔（shape-fit.js 的 outline），从点上就看得出来：力度处处一样，而且有的点
 * 连着出现。手写的点隔开一定距离才记，不会这样。用点来认，文件格式和协议都不用改，擦掉一截剩下的
 * 部分也还认得出。
 *
 * - ``one``：转角是连着三个一样的点。只涂一层：接头、转角、箭头的尖都压在自己身上，叠深了是一块块脏斑。
 * - ``even``：除了两头，每个点都至少连着出现两次，是封闭图形。用圆笔尖画：扁笔尖画出来的圆上下粗、
 *   左右细，像一只眼睛。
 */
function drawnShape(flat) {
  const n = (flat.length / 3) | 0;
  const same = (i, j) => flat[i * 3] === flat[j * 3] && flat[i * 3 + 1] === flat[j * 3 + 1];
  let one = false;
  let even = n > 3;
  let moved = false; // 所有点都一样的是手点的一个点，不是图形
  for (let i = 1; i < n; i++) {
    if (flat[i * 3 + 2] !== flat[2]) return { one: false, even: false };
    if (!moved) moved = !same(i, 0);
    if (i > 1 && !one) one = same(i, i - 1) && same(i, i - 2);
    if (even && i + 1 < n) even = same(i, i - 1) || same(i, i + 1);
  }
  return { one: moved && (one || even), even: moved && even };
}

/** 笔尖的形状：以笔尖中心为原点的凸多边形，绕一圈。``even`` 是圆的，见 drawnShape。 */
function nibOf(width, even = false) {
  const w = Math.max(width, 0.6);
  if (even) {
    const r = w * EVEN_NIB;
    return [
      ...ROUND.map(([x, y]) => [r * x, r * y]),
      ...ROUND.map(([x, y]) => [-r * y, r * x]),
      ...ROUND.map(([x, y]) => [-r * x, -r * y]),
      ...ROUND.map(([x, y]) => [r * y, -r * x]),
    ];
  }
  const r = w * NIB_CORNER;
  const cx = (w * NIB_THICKNESS) / 2 - r;
  const cy = w / 2 - r;
  const out = [];
  for (const [x, y] of QUARTER) out.push([cx + r * x, cy + r * y]);
  for (const [x, y] of QUARTER) out.push([-cx - r * y, cy + r * x]);
  for (const [x, y] of QUARTER) out.push([-cx - r * x, -cy - r * y]);
  for (const [x, y] of QUARTER) out.push([cx + r * y, -cy - r * x]);
  return out;
}

/** 笔尖从 a 挪到 b 扫过的凸多边形：朝着走的方向的边取 b 那一份，其余取 a 那一份。 */
function sweepNib(nib, a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const n = nib.length;
  const ahead = (i) => {
    const p = nib[i % n];
    const q = nib[(i + 1) % n];
    return (q[1] - p[1]) * dx - (q[0] - p[0]) * dy > 0;
  };
  const out = [];
  let before = ahead(n - 1);
  for (let i = 0; i < n; i++) {
    const after = ahead(i);
    const [x, y] = nib[i];
    if (before) out.push([b[0] + x, b[1] + y]);
    if (!before || !after) out.push([a[0] + x, a[1] + y]);
    if (!before && after) out.push([b[0] + x, b[1] + y]);
    before = after;
  }
  return out;
}

/** 凸多边形只留 ``(p - at)·dir >= 0`` 的那一半。 */
function clipHalf(poly, at, dir) {
  const side = (p) => (p[0] - at[0]) * dir[0] + (p[1] - at[1]) * dir[1];
  const out = [];
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i];
    const q = poly[(i + 1) % poly.length];
    const sp = side(p);
    const sq = side(q);
    if (sp >= 0) out.push(p);
    if (sp >= 0 !== sq >= 0) {
      const t = sp / (sp - sq);
      out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]);
    }
  }
  return out;
}

/** 折线换成穿过相邻两点中点的曲线（和钢笔的轮廓一样），再切成看不出来的短直线。采样点隔得远时才看得出差别。 */
function bend(pts, tol) {
  if (pts.length < 3) return pts;
  const out = [pts[0]];
  let [fx, fy] = pts[0];
  for (let i = 1; i + 1 < pts.length; i++) {
    const [cx, cy] = pts[i];
    const tx = (cx + pts[i + 1][0]) / 2;
    const ty = (cy + pts[i + 1][1]) / 2;
    const ex = fx - 2 * cx + tx;
    const ey = fy - 2 * cy + ty;
    let steps = 1;
    while (steps < 32 && Math.sqrt(ex * ex + ey * ey) > 4 * tol * steps * steps) steps += 1;
    for (let k = 1; k <= steps; k++) {
      const t = k / steps;
      const u = 1 - t;
      out.push([u * u * fx + 2 * u * t * cx + t * t * tx, u * u * fy + 2 * u * t * cy + t * t * ty]);
    }
    fx = tx;
    fy = ty;
  }
  out.push(pts[pts.length - 1]);
  return out;
}

/** 按 Ramer–Douglas–Peucker 抽稀，容差 tol。不开方：要和 inkpdf.py 算得一位不差。 */
function thinPath(pts, tol) {
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop();
    const [ax, ay] = pts[a];
    const dx = pts[b][0] - ax;
    const dy = pts[b][1] - ay;
    const span = dx * dx + dy * dy;
    let best = tol * tol;
    let far = -1;
    for (let i = a + 1; i < b; i++) {
      const px = pts[i][0] - ax;
      const py = pts[i][1] - ay;
      const t = span > 0 ? clamp((px * dx + py * dy) / span, 0, 1) : 0;
      const ex = px - dx * t;
      const ey = py - dy * t;
      const d = ex * ex + ey * ey;
      // 一段匀称的弯上常有两个点离弦一样远：不加这一点点余量，留哪个全看浮点误差，两种语言会选得不一样
      if (d > best * (1 + 1e-6)) {
        best = d;
        far = i;
      }
    }
    if (far < 0) continue;
    keep[far] = 1;
    stack.push([a, far], [far, b]);
  }
  return pts.filter((_, i) => keep[i]);
}

/**
 * 路径在哪里往回折，切成几段，每段叠一层。
 *
 * 扁笔尖竖着，左右方向一反过来就会压在刚画过的地方上，真的荧光笔那里颜色更深。只看左右：竖着画的
 * 一笔本来就细，上下来回时新旧两层几乎重合，也算折返。往回走不到 ``slack`` 的不算，那是手抖。
 */
function foldRuns(pts, slack) {
  const runs = [];
  for (const axis of [0, 1]) {
    // 先按左右切；整条笔画左右没走出笔尖的厚度，就是竖着画的，按上下切
    const values = pts.map((p) => p[axis]);
    // 不用 Math.max(...values)：点多到几万个时，参数太多会抛错
    const reach = (pick) => values.reduce((a, b) => pick(a, b));
    if (axis === 0 && reach(Math.max) - reach(Math.min) <= slack) continue;
    let start = 0;
    let far = 0;
    let heading = 0;
    for (let i = 1; i < pts.length; i++) {
      const moved = values[i] - values[far];
      if (heading === 0) {
        if (Math.abs(values[i] - values[start]) > slack) {
          heading = Math.sign(values[i] - values[start]);
          far = i;
        }
      } else if (moved * heading >= 0) far = i;
      else if (-moved * heading > slack) {
        runs.push(pts.slice(start, far + 1));
        start = far;
        heading = -heading;
        far = i;
      }
    }
    runs.push(pts.slice(start));
    break;
  }
  return runs;
}

/**
 * 荧光笔的一笔：几层，每层是一串凸多边形，结果缓存在 ``stroke._pts`` 上。
 *
 * ``whiteboard/inkpdf.py`` 的 ``sweep`` 是同一套算法，两边对着同一份标准样例测。
 */
export function strokeSweep(stroke) {
  if (stroke._pts) return stroke._pts;
  if (stroke.p.length < 3) return []; // 对端刚落笔，点还没到
  const w = Math.max(stroke.w, 0.6);
  const { one, even } = drawnShape(stroke.p);
  const nib = nibOf(stroke.w, even);
  const tol = w * (even ? EVEN_TOLERANCE : SWEEP_TOLERANCE);
  const pts = thinPath(bend(pathOf(stroke.p), tol), tol);
  let runs;
  if (pts.length < 2) runs = [[nib.map(([x, y]) => [pts[0][0] + x, pts[0][1] + y])]];
  else {
    const layers = one ? [pts] : foldRuns(pts, w * NIB_THICKNESS);
    runs = layers.map((run) => run.slice(1).map((p, i) => sweepNib(nib, run[i], p)));
    const cut = stroke.cut | 0;
    if (cut & 1) cutSweep(runs, pts, w);
    if (cut & 2) {
      runs.reverse().forEach((run) => run.reverse());
      cutSweep(runs, pts.slice().reverse(), w);
      runs.reverse().forEach((run) => run.reverse());
    }
    runs = runs.map((run) => run.filter((poly) => poly.length > 2));
  }
  stroke._pts = runs;
  return runs;
}

/** 橡皮切出来的那一头齐着切口画平：笔尖伸到切口外面的部分去掉。``pts`` 从切口那一头数起；
 * 离切口超过 ``reach`` 的笔尖够不到切口，不用管。 */
function cutSweep(runs, pts, reach) {
  const at = pts[0];
  const dir = [pts[1][0] - at[0], pts[1][1] - at[1]];
  let gone = 0;
  let i = 0;
  for (const run of runs) {
    for (let k = 0; k < run.length; k++, i++) {
      if (gone > reach) return;
      run[k] = clipHalf(run[k], at, dir);
      gone += Math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]);
    }
  }
}

/** 清掉一条笔画的几何缓存。点列一变就得整条清掉，三个缓存是一套。 */
export function clearStrokeCache(stroke) {
  stroke._layout = null;
  stroke._pts = null;
  stroke._path = null;
  stroke._bbox = null;
}

/**
 * 笔画的可填充路径，每条各填一次（nonzero）。钢笔和马克笔只有一条，荧光笔往回折几次就多几条。
 *
 * 钢笔不用「相邻两点画两圆凸包、逐段求并」：中心线是折线，笔走得快时一眼能看出是直线拼出来的。
 * 荧光笔可以：抽稀的误差看不出来，又是大块的浅色。
 */
export function strokePaths(stroke) {
  if (stroke._path) return stroke._path;
  if (stroke.tool === "highlighter") {
    stroke._path = strokeSweep(stroke).map((run) => {
      const path = new Path2D();
      for (const poly of run) {
        path.moveTo(poly[0][0], poly[0][1]);
        for (let i = 1; i < poly.length; i++) path.lineTo(poly[i][0], poly[i][1]);
        path.closePath();
      }
      return path;
    });
  } else {
    const path = new Path2D();
    quadPath(path, strokeOutline(stroke));
    stroke._path = [path];
  }
  return stroke._path;
}

/** 外框（世界坐标）。算好的缓存在这一笔上，改了内容要 clearStrokeCache。 */
export function strokeBBox(stroke) {
  return stroke._bbox || (stroke._bbox = kindOf(stroke).box(stroke));
}

/** 笔迹的外框。 */
export function inkBox(stroke) {
  // 直接用轮廓点算：二次贝塞尔回路落在轮廓点的凸包里，所以轮廓点的包围盒一定
  // 框得住墨迹。以前是「中心线包围盒外扩一个最大半径」，那是个偏大的估计。
  const pts = stroke.tool === "highlighter" ? strokeSweep(stroke).flat(2) : strokeOutline(stroke);
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const [x, y] of pts) {
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  if (!pts.length) {
    const flat = stroke.p;
    x0 = x1 = flat[0] || 0;
    y0 = y1 = flat[1] || 0;
  }
  // r 是「墨迹最远伸出中心线多少」，命中判定拿它当作用范围
  let maxR = 0;
  const flat = stroke.p;
  for (let i = 2; i < flat.length; i += 3) {
    const r = strokeRadius(stroke.tool, stroke.w, flat[i]);
    if (r > maxR) maxR = r;
  }
  return { x0, y0, x1, y1, r: maxR };
}

/**
 * 画一笔。遮罩不在这里处理——擦掉的地方由 renderer.js 在这一笔画完之后
 * 把背景重新画回去，见 paintStrokes。``blend``：荧光笔怎么混色，见 inkBlend。
 */
export function drawStroke(ctx, stroke, blend = "darken", area = null) {
  kindOf(stroke).draw(ctx, stroke, blend, area);
}

/** 画一笔笔迹。 */
export function drawInk(ctx, stroke, blend) {
  ctx.save();
  ctx.fillStyle = stroke.color;
  if (stroke.tool === "highlighter") {
    ctx.globalAlpha = inkAlpha(stroke);
    ctx.globalCompositeOperation = blend;
  }
  for (const path of strokePaths(stroke)) ctx.fill(path);
  ctx.restore();
}

function pointSegmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const lengthSq = dx * dx + dy * dy;
  let t = lengthSq > 0 ? ((px - ax) * dx + (py - ay) * dy) / lengthSq : 0;
  t = clamp(t, 0, 1);
  return Math.hypot(px - (ax + dx * t), py - (ay + dy * t));
}

/** 这个位置的墨迹是不是已经被遮罩啃掉了。 */
export function maskCovers(stroke, x, y) {
  for (const chain of stroke.m || []) {
    const r = chain[0];
    const count = (chain.length - 1) / 2;
    if (count === 1) {
      if (Math.hypot(chain[1] - x, chain[2] - y) <= r) return true;
      continue;
    }
    for (let i = 0; i + 1 < count; i++) {
      const d = pointSegmentDistance(
        x, y, chain[1 + i * 2], chain[2 + i * 2], chain[3 + i * 2], chain[4 + i * 2]
      );
      if (d <= r) return true;
    }
  }
  return false;
}

/**
 * 橡皮擦命中判定（整笔擦除）。橡皮擦不掉的（文字框）总是 false：删字用文字框自己的删除。
 */
export function strokeHit(stroke, x, y, radius) {
  const { erase } = kindOf(stroke);
  return !!erase && erase(stroke, x, y, radius);
}

/**
 * 橡皮碰没碰到一笔笔迹，判定用点到线段的距离。
 *
 * 点在已经被啃掉的地方不算命中——那里看着是空的，点下去却删掉一整条笔画
 * 会很突兀。
 */
export function inkHit(stroke, x, y, radius) {
  if (stroke.m && stroke.m.length && maskCovers(stroke, x, y)) return false;
  const bbox = strokeBBox(stroke);
  if (x < bbox.x0 - radius || x > bbox.x1 + radius) return false;
  if (y < bbox.y0 - radius || y > bbox.y1 + radius) return false;
  if (stroke.tool === "highlighter") {
    const { half, dist } = halfWidthNear(stroke, x, y, x, y);
    return dist <= radius + half;
  }
  const flat = strokeOutline(stroke).mid || [];
  const reach = radius + bbox.r;
  if (flat.length === 3) return Math.hypot(flat[0] - x, flat[1] - y) <= reach;
  for (let i = 0; i + 5 < flat.length; i += 3) {
    if (pointSegmentDistance(x, y, flat[i], flat[i + 1], flat[i + 3], flat[i + 4]) <= reach) {
      return true;
    }
  }
  return false;
}

// ------------------------------------------------------- 像素橡皮擦（切笔画）

/**
 * 每个采样点的压感，换成画出来的粗细对应的值。切开以后后半段看不到前面按得多重，它的第一个点用这个值，
 * 粗细就接得上；后面的点照旧，算出来的和没切的时候一样。
 */
function heldPressures(stroke) {
  const half = strokeRadius(stroke.tool, stroke.w, 1);
  return heldRadii(stroke.tool, stroke.w, stroke.p).map((held, i) => {
    const pressure = stroke.p[i * 3 + 2];
    return held > strokeRadius(stroke.tool, stroke.w, pressure) * (1 + 1e-9) ? pressureForFactor(held / half) : pressure;
  });
}

/**
 * 像素橡皮擦：橡皮从 ``(x0,y0)`` 扫到 ``(x1,y1)``、半径 ``radius``，
 * 把一条笔画切成还活着的几段。
 *
 * 返回 ``null`` 表示这一笔没被碰到，调用方什么都不用做；返回数组表示原来那一笔
 * 要换成这几段（空数组就是整笔都没了）。每一段是 ``{ p, cut }``，``cut`` 标出
 * 哪一头是切出来的，渲染时那一头画平口而不是圆笔尖。
 *
 * 两条判定规则，和以前不一样：
 *
 * * 判「橡皮圆盘盖没盖住**中心线**」，不再加笔画自己的半宽。加了半宽的后果是
 *   橡皮只蹭到笔画外沿，中心线上那个点就被判死，而删掉一个中心线点等于把整个
 *   截面切断——擦到边缘就消失一整截。
 * * 切口落在**真正的交点**上，用二分求出来，不再只能落在采样点上。以前缺口宽度
 *   取决于采样密度（同样的橡皮，密采样缺口 42、疏采样 84），现在恒等于橡皮直径。
 *
 * 笔迹始终是矢量的，所谓「像素橡皮擦」是把笔画切开，不是往位图上抹——位图在
 * 无限画布上没有分辨率可言，导出 PDF 时也会退化成一张栅格图。
 *
 * 切笔画只能整个截面一起断，所以「把一条粗笔画削掉半边」这种它表达不了，
 * 那一类要靠遮罩，见 docs/format.md。
 */
export function splitStroke(stroke, x0, y0, x1, y1, radius) {
  if (!kindOf(stroke).erase) return null;
  const flat = stroke.p;
  const count = Math.floor(flat.length / 3);
  if (count < 1) return null;

  const bbox = strokeBBox(stroke);
  if (Math.max(x0, x1) + radius < bbox.x0 || Math.min(x0, x1) - radius > bbox.x1) return null;
  if (Math.max(y0, y1) + radius < bbox.y0 || Math.min(y0, y1) - radius > bbox.y1) return null;

  const inside = (px, py) => pointSegmentDistance(px, py, x0, y0, x1, y1) <= radius;
  const held = heldPressures(stroke);

  const runs = [];
  let run = null;
  let touched = false;
  const open = (cutStart) => {
    run = { p: [], cut: cutStart ? 1 : 0 };
    runs.push(run);
  };
  const add = (x, y, pressure) => run.p.push(x, y, pressure);

  let cur = inside(flat[0], flat[1]);
  if (cur) touched = true;
  else {
    open(false);
    add(flat[0], flat[1], flat[2]);
  }

  for (let i = 0; i + 1 < count; i++) {
    const ax = flat[i * 3];
    const ay = flat[i * 3 + 1];
    const ap = flat[i * 3 + 2];
    const bx = flat[i * 3 + 3];
    const by = flat[i * 3 + 4];
    const bp = flat[i * 3 + 5];
    // 在这一段上撒点找出入边界。撒多密按橡皮大小定：一段里橡皮最多进出一次，
    // 半个橡皮的步长足够不漏。
    const span = Math.hypot(bx - ax, by - ay);
    const steps = clamp(Math.ceil(span / Math.max(0.5, radius / 2)), 1, 32);
    let curT = 0;
    for (let k = 1; k <= steps; k++) {
      const t = k / steps;
      const next = inside(ax + (bx - ax) * t, ay + (by - ay) * t);
      if (next === cur) continue;
      touched = true;
      // 二分收窄到内外分界：lo 在外、hi 在内
      let lo = next ? curT : t;
      let hi = next ? t : curT;
      for (let step = 0; step < 12; step++) {
        const mid = (lo + hi) / 2;
        if (inside(ax + (bx - ax) * mid, ay + (by - ay) * mid)) hi = mid;
        else lo = mid;
      }
      const tc = (lo + hi) / 2;
      const cx = ax + (bx - ax) * tc;
      const cy = ay + (by - ay) * tc;
      const cp = ap + (bp - ap) * tc;
      if (next) {
        if (run) {
          add(cx, cy, cp);
          run.cut |= 2;
        }
        run = null;
      } else {
        open(true);
        add(cx, cy, held[i] + (held[i + 1] - held[i]) * tc);
      }
      cur = next;
      curT = t;
    }
    if (cur) touched = true;
    else {
      if (!run) open(false);
      add(bx, by, bp);
    }
  }
  if (!touched) return null;
  // 只剩一个点的碎屑不留，擦完一地小点比没擦干净还难看
  return runs.filter((r) => r.p.length >= 6);
}

// ------------------------------------------------------------- 遮罩（啃边）
//
// 切笔画只能整个截面一起断，所以橡皮比笔细的时候它表达不了「削掉一条边」
// 「正中啃一个坑」。这一类改成给笔画挂一个遮罩：记下橡皮扫过的胶囊，渲染时用
// even-odd 裁剪把它们从轮廓里抠掉。笔画本身不动，一次填充照旧，荧光笔重叠
// 不变深这个性质保住；PDF 里有同一套语义的 `W* n`。
//
// 像素橡皮只记遮罩（见 eraseKind）。遮罩的段数要有上限：一条笔画的遮罩超过
// MASK_LIMIT 时先抽稀，抽完还超才落实成切分（app-eraser.js 的 bakeMask）。

/**
 * 一条笔画最多挂多少段胶囊。超了就把遮罩落实成切分，见 app-eraser.js 的 bakeMask。
 *
 * 渲染改成「在胶囊的并集里把背景画回去」之后，开销不再和带遮罩的笔画数成正比，
 * 只和路径本身的大小有关，所以这个上限可以放得比原来宽很多。落实那一步会把
 * 贴边的细条一起清掉，是看得见的变化，要尽量少触发。
 */
export const MASK_LIMIT = 400;

/** 两条线段是否相交。用叉积定向，共线的退化情况交给端点距离兜底。 */
function segmentsCross(ax, ay, bx, by, cx, cy, dx, dy) {
  const side = (px, py, qx, qy, rx, ry) =>
    Math.sign((qx - px) * (ry - py) - (qy - py) * (rx - px));
  const d1 = side(ax, ay, bx, by, cx, cy);
  const d2 = side(ax, ay, bx, by, dx, dy);
  const d3 = side(cx, cy, dx, dy, ax, ay);
  const d4 = side(cx, cy, dx, dy, bx, by);
  return d1 !== d2 && d3 !== d4 && d1 !== 0 && d2 !== 0 && d3 !== 0 && d4 !== 0;
}

/** 两条线段之间的最短距离。 */
function segmentDistance(ax, ay, bx, by, cx, cy, dx, dy) {
  if (segmentsCross(ax, ay, bx, by, cx, cy, dx, dy)) return 0;
  return Math.min(
    pointSegmentDistance(ax, ay, cx, cy, dx, dy),
    pointSegmentDistance(bx, by, cx, cy, dx, dy),
    pointSegmentDistance(cx, cy, ax, ay, bx, by),
    pointSegmentDistance(dx, dy, ax, ay, bx, by)
  );
}

/**
 * 中心线离这条扫掠线段最近有多远，以及那里的半宽。
 *
 * 量的是**线段到线段**的距离，不是采样点到线段——采样点之间能隔十几个单位，
 * 橡皮从两点中间穿过去时，两个端点离它都很远，只看点会得出「没碰到」。
 */
function halfWidthNear(stroke, x0, y0, x1, y1) {
  if (stroke.tool === "highlighter") return nibNear(stroke, (stroke.p.length / 3) | 0, x0, y0, x1, y1);
  const flat = strokeOutline(stroke).mid || [];
  const count = flat.length / 3;
  if (!count) return { half: 0, dist: Infinity };
  const radiusAt = (i) => flat[i * 3 + 2];
  if (count === 1) {
    return {
      half: radiusAt(0),
      dist: pointSegmentDistance(flat[0], flat[1], x0, y0, x1, y1),
    };
  }
  let best = Infinity;
  let half = radiusAt(0);
  for (let i = 0; i + 1 < count; i++) {
    const d = segmentDistance(
      flat[i * 3], flat[i * 3 + 1], flat[i * 3 + 3], flat[i * 3 + 4],
      x0, y0, x1, y1
    );
    if (d < best) {
      best = d;
      half = Math.max(radiusAt(i), radiusAt(i + 1));
    }
  }
  return { half, dist: best };
}

/**
 * 荧光笔的 halfWidthNear：扁笔尖当成一条竖线段加上半个厚度，它从一个点挪到下一个点扫过一个
 * 平行四边形。按圆算的话，竖着画的一笔两边空着的地方也会被当成擦到了。
 */
function nibNear(stroke, count, x0, y0, x1, y1) {
  const flat = stroke.p;
  const w = Math.max(stroke.w, 0.6);
  const { even } = drawnShape(flat);
  const half = even ? w * EVEN_NIB : (w * NIB_THICKNESS) / 2;
  const arm = even ? 0 : w / 2 - half;
  let best = Infinity;
  for (let i = 0; i < Math.max(1, count - 1); i++) {
    const j = Math.min(i + 1, count - 1);
    const ax = flat[i * 3];
    const ay = flat[i * 3 + 1];
    const bx = flat[j * 3];
    const by = flat[j * 3 + 1];
    // 橡皮的起点落在平行四边形里面；从外面穿进来的话会和某一条边相交
    const t = bx === ax ? -1 : (x0 - ax) / (bx - ax);
    if (t >= 0 && t <= 1 && Math.abs(y0 - (ay + (by - ay) * t)) <= arm) return { half, dist: 0 };
    best = Math.min(
      best,
      segmentDistance(ax, ay - arm, ax, ay + arm, x0, y0, x1, y1),
      segmentDistance(bx, by - arm, bx, by + arm, x0, y0, x1, y1),
      segmentDistance(ax, ay - arm, bx, by - arm, x0, y0, x1, y1),
      segmentDistance(ax, ay + arm, bx, by + arm, x0, y0, x1, y1)
    );
  }
  return { half, dist: best };
}

/**
 * 这一下橡皮有没有碰到这条笔画的墨迹。橡皮擦不掉的（文字框）总是没有。
 *
 * 像素橡皮只有一种处理方式：记进遮罩。曾经按「橡皮半径是否不小于笔画半宽」
 * 分成「切断」和「啃」两种走法，那是错的——压感沿笔画变化，局部半宽跟着变，
 * 同一次拖动走到一半判定就会跨过阈值：前半截被切出平口断面、后半截变成啃，
 * 来回跳。实测一条压感由轻到重的笔画，笔宽 26 时一次拖动里 11 个事件走切断、
 * 77 个走啃，中途换了两次。
 *
 * 原生也是只记遮罩：笔画断开是遮罩把它截断的结果，不是另一种模式，断开之后
 * 两段各自还带着自己的遮罩。
 */
export function eraseKind(stroke, x0, y0, x1, y1, radius) {
  if (!kindOf(stroke).erase) return null; // 擦不掉的不记：记了会把后来挪到它下面的笔迹挖掉一块
  const bbox = strokeBBox(stroke);
  if (Math.max(x0, x1) + radius < bbox.x0 || Math.min(x0, x1) - radius > bbox.x1) return null;
  if (Math.max(y0, y1) + radius < bbox.y0 || Math.min(y0, y1) - radius > bbox.y1) return null;
  const { half, dist } = halfWidthNear(stroke, x0, y0, x1, y1);
  return dist > radius + half ? null : "bite";
}

/** 一段胶囊（``[r, x0, y0, x1, y1, ...]``）的包围盒。 */
function chainBBox(chain) {
  const r = chain[0];
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (let i = 1; i + 1 < chain.length; i += 2) {
    if (chain[i] < x0) x0 = chain[i];
    if (chain[i] > x1) x1 = chain[i];
    if (chain[i + 1] < y0) y0 = chain[i + 1];
    if (chain[i + 1] > y1) y1 = chain[i + 1];
  }
  return { x0: x0 - r, y0: y0 - r, x1: x1 + r, y1: y1 + r };
}

/** 这段胶囊是不是整条都落在 ``(x0,y0)-(x1,y1)`` 半径 ``radius`` 的胶囊里。 */
function chainInside(chain, x0, y0, x1, y1, radius) {
  if (chain[0] > radius) return false;
  const slack = radius - chain[0];
  for (let i = 1; i + 1 < chain.length; i += 2) {
    if (pointSegmentDistance(chain[i], chain[i + 1], x0, y0, x1, y1) > slack) return false;
  }
  return true;
}

/**
 * 一条笔画最多多少个采样点。超了就在提交时切成几段。
 *
 * 服务端对超长点列是**整条丢掉**而不是截断（`models.sanitize_stroke`）。不切的话
 * 一笔画得够久就会本机看得见、对端和存档里没有——和遮罩被截断是同一类问题：
 * 本机显示和存下来的东西不一致，而且只有重新载入才看得出来。
 *
 * 这个值必须不大于服务端的 `MAX_POINTS_PER_STROKE`，`tests/test_models.py` 里有
 * 用例把两边钉在一起。
 */
export const MAX_STROKE_POINTS = 20000;

/**
 * 太长的一笔切成几段，返回一个数组；没超长就原样返回 ``[stroke]``。
 *
 * 接缝处两段共用同一个采样点，两端都是默认的圆头，叠在一起看不出接缝。
 * 切出来的段不打 ``cut`` 标记——那是橡皮切出来的平口，这里不是。
 */
export function splitLongStroke(stroke, makeId) {
  const flat = stroke.p;
  const count = flat.length / 3;
  if (count <= MAX_STROKE_POINTS) return [stroke];
  const held = heldPressures(stroke);
  const out = [];
  // 每段末尾那个点也是下一段的开头，所以每段实际前进 MAX-1 个点
  const step = MAX_STROKE_POINTS - 1;
  for (let start = 0; start < count - 1; start += step) {
    const end = Math.min(start + MAX_STROKE_POINTS, count);
    const piece = { ...stroke, p: flat.slice(start * 3, end * 3) };
    if (out.length) {
      piece.id = makeId();
      piece.p[2] = held[start];
    }
    out.push(piece);
  }
  return out;
}

/**
 * 判「同一次扫掠」时半径允许差多少（相对值）。
 *
 * 橡皮的粗细在落笔时定下，同一次拖动里各段的半径本来相等；这点余量只用来容忍
 * 浮点误差，不靠严格相等判断。链上记的半径不跟着动，所以链里每一段和它本来的
 * 半径最多差这么多，也不会随着链变长一路漂上去。
 */
const SWEEP_RADIUS_TOLERANCE = 0.01;

/**
 * 往笔画的遮罩里加一段橡皮扫掠。改了返回 ``true``。
 *
 * 同一次拖动里的连续几段会接成一条链（上一段的终点就是这一段的起点），
 * 顺带把被新胶囊整个盖住的旧段丢掉——来回涂同一块地方是遮罩堆积的主要来源。
 */
export function addMask(stroke, x0, y0, x1, y1, radius) {
  const chains = (stroke.m || []).filter((c) => !chainInside(c, x0, y0, x1, y1, radius));
  const last = chains[chains.length - 1];
  const sameSweep =
    last &&
    Math.abs(last[0] - radius) <= last[0] * SWEEP_RADIUS_TOLERANCE &&
    Math.abs(last[last.length - 2] - x0) < 1e-6 &&
    Math.abs(last[last.length - 1] - y0) < 1e-6;
  if (sameSweep) last.push(x1, y1);
  else chains.push([radius, x0, y0, x1, y1]);
  stroke.m = chains;
  return true;
}

/**
 * 一串点按 Ramer-Douglas-Peucker 抽稀，容差是 tol。
 *
 * 用循环而不是递归：一次长擦除的链能有上千个点，递归深度不可控。
 */
function thinPoints(pts, tol) {
  const n = pts.length / 2;
  if (n < 3) return pts.slice();
  const keep = new Uint8Array(n);
  keep[0] = 1;
  keep[n - 1] = 1;
  const stack = [0, n - 1];
  while (stack.length) {
    const b = stack.pop();
    const a = stack.pop();
    let far = -1;
    let best = tol;
    for (let i = a + 1; i < b; i++) {
      const d = pointSegmentDistance(
        pts[i * 2], pts[i * 2 + 1],
        pts[a * 2], pts[a * 2 + 1], pts[b * 2], pts[b * 2 + 1]
      );
      if (d > best) {
        best = d;
        far = i;
      }
    }
    if (far < 0) continue;
    keep[far] = 1;
    stack.push(a, far, far, b);
  }
  const out = [];
  for (let i = 0; i < n; i++) {
    if (keep[i]) out.push(pts[i * 2], pts[i * 2 + 1]);
  }
  return out;
}

/**
 * 把遮罩抽稀。改了返回 ``true``。
 *
 * 一次擦除每来一个采样点就多一段胶囊，而相邻几段在近乎笔直的一段上几乎完全
 * 重合。裁剪的开销随段数是平方涨的——实测一条笔画挂 400 段整屏重画 2.9 ms、
 * 1000 段 15 ms、2000 段 57 ms，所以段数不能靠放宽上限来解决，只能真的变少。
 *
 * 容差取 ``r / 6``，和导出 PDF 时 ``inkpdf.py`` 的 ``_capsules`` 是同一个尺度：
 * 那边一直是这么抽的，形状看不出变化，两边用同一个容差屏幕和导出才对得上。
 */
export function simplifyMask(stroke) {
  const chains = stroke.m;
  if (!chains || !chains.length) return false;
  let changed = false;
  const out = [];
  for (const chain of chains) {
    const radius = chain[0];
    const thin = thinPoints(chain.slice(1), radius / 6);
    if (thin.length + 1 < chain.length) changed = true;
    out.push([radius, ...thin]);
  }
  if (changed) stroke.m = out;
  return changed;
}

/** 遮罩里总共有多少段胶囊。 */
export function maskSize(stroke) {
  let total = 0;
  for (const chain of stroke.m || []) total += Math.max(1, (chain.length - 3) / 2);
  return total;
}

/** 把一段胶囊加进路径：两侧直边 + 两头半圆。 */
function capsule(path, chain) {
  const r = chain[0];
  const count = (chain.length - 1) / 2;
  if (count === 1) {
    path.moveTo(chain[1] + r, chain[2]);
    path.arc(chain[1], chain[2], r, 0, TAU);
    return;
  }
  for (let i = 0; i + 1 < count; i++) {
    const ax = chain[1 + i * 2];
    const ay = chain[2 + i * 2];
    const bx = chain[3 + i * 2];
    const by = chain[4 + i * 2];
    const a = Math.atan2(by - ay, bx - ax) + Math.PI / 2;
    // 一段一个独立子路径，绕向一致，even-odd 下正好抠掉它们的并集
    path.moveTo(ax + Math.cos(a) * r, ay + Math.sin(a) * r);
    path.lineTo(bx + Math.cos(a) * r, by + Math.sin(a) * r);
    path.arc(bx, by, r, a, a - Math.PI, true);
    path.lineTo(ax + Math.cos(a - Math.PI) * r, ay + Math.sin(a - Math.PI) * r);
    path.arc(ax, ay, r, a + Math.PI, a, true);
    path.closePath();
  }
}

/**
 * 把这条笔画被啃掉的那几块**并集**加进路径，用 nonzero 填充。
 *
 * 原来这里是「外框减去胶囊、按 even-odd 裁剪」，那是错的：even-odd 算的是对称差
 * 不是并集，而一次拖动里相邻两段胶囊在共用的那个圆端点处必然重叠，重叠区域被算
 * 两次成了偶数，于是判定成「不擦」——擦痕每隔一个采样点就留下一块正好等于橡皮
 * 直径的没擦掉的方块，看上去是一排断开的小块。
 *
 * 现在不减了，改成把并集画出来：同向绕的子路径用 nonzero 正好是并集，重叠多少次
 * 都不会互相抵消。渲染时在这块并集里把背景重新画一遍，见 renderer.js 的
 * paintStrokes。
 */
export function addMaskPath(path, stroke) {
  for (const chain of stroke.m || []) capsule(path, chain);
  return path;
}

/** 遮罩覆盖到的范围，用来标脏矩形：啃一口不用重画整条笔画。 */
export function maskBounds(chains) {
  let box = null;
  for (const chain of chains) {
    const b = chainBBox(chain);
    if (!box) box = { ...b };
    else {
      box.x0 = Math.min(box.x0, b.x0);
      box.y0 = Math.min(box.y0, b.y0);
      box.x1 = Math.max(box.x1, b.x1);
      box.y1 = Math.max(box.y1, b.y1);
    }
  }
  return box;
}

