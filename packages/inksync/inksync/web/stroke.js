// 笔画几何：把采样点变成可填充的轮廓。
//
// 两种笔尖，都照着苹果的 PencilKit 对过（tools/pencilkit，docs/backlog/039-sharp-turns.md、043-pen-look.md）：
//
// * 钢笔和马克笔是圆的：一条笔画是一条闭合轮廓（strokeOutline），一次 fill。钢笔压得重就粗，起笔和
//   收笔收尖（strokeTip）；
// * 荧光笔是竖着拿的扁笔尖：笔尖沿路径扫过的地方就是墨（strokeSweep），横着画宽、竖着画细，
//   往回折的地方叠第二层，颜色更深。
//
// 形状在世界坐标里生成并缓存成 Path2D，缩放和平移时直接复用。

import { kindOf } from "./kinds.js";
import { TAU, clamp } from "./util.js";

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

// 钢笔的压感怎么变成粗细，有新旧两条曲线，一笔用哪条看 strokeTip。
//
// 新的：压感 0～1 是笔的整个量程（外壳报的 force / maximumPossibleForce，网页读到的在 input.js 里换算到
// 同一个量程），粗细是线宽的 LEAST + GAIN · 压感 倍，最多 MOST 倍。用户手写的 233 笔里压感的中位数是
// 0.35，从轻到重（5%～95%）是 0.12～0.59，画出来是 0.68～1.2 倍，中位 0.93 倍。GAIN 再大，一笔里的轻重
// 更明显，但字和字之间也差得多了，整页看着有深有浅。
const PEN_LEAST = 0.55;
const PEN_GAIN = 1.1;
const PEN_MOST = 1.3;

// 旧的：按 iPad Safari 报的数定的，一整段手写都挤在 0.007～0.125（中位数 0.028），所以先按膝点展开再算粗细。
// 外壳报的数全落在这条曲线的顶上，九成的点粗细只差两成，写出来像一根等粗的铁丝（用户 2026-12-25）。
// 现在只给以前写的、和形状识别画的用：它们的粗细不能变。
const PEN_KNEE = 0.05;
// 压感趋零时还剩多少，不能真收到 0：中途一次低读数会把线掐断
const PEN_FLOOR = 0.2;
const PEN_GAMMA = 1.2;

/** 把 iPad Safari 那样的小读数展开成 0～1 的「力度」：0.028 变成 0.38，和外壳报的中位数差不多。 */
export function penForce(pressure) {
  const p = clamp(pressure, 0, 1);
  return (p * (1 + PEN_KNEE)) / (p + PEN_KNEE);
}

/**
 * 单点半径：钢笔跟随压感，马克笔等宽。荧光笔是扁笔尖，这里是它长边的一半。``tip`` 是 strokeTip 的结果，
 * 不是 0 就用新曲线。
 */
export function strokeRadius(tool, width, pressure, tip = 0) {
  const half = Math.max(0.3, width / 2);
  if (tool !== "pen") return half;
  if (tip) return half * Math.min(PEN_MOST, PEN_LEAST + PEN_GAIN * clamp(pressure, 0, 1));
  return half * (PEN_FLOOR + (1 - PEN_FLOOR) * Math.pow(penForce(pressure), PEN_GAMMA));
}

/**
 * 反解：想让新写的笔迹粗到设定线宽的 ``factor`` 倍，压感通道该存什么值。
 *
 * 鼠标、手指和不带压感的笔都没有压感读数，它们的粗细是另外算出来的（走得快就细），
 * 但文件里每个点只有一个压感字段，所以得把想要的粗细折回压感值再存。
 */
export function pressureForFactor(factor) {
  return clamp((factor - PEN_LEAST) / PEN_GAIN, 0, 1);
}

/** 形状识别画出来的图形用旧曲线（没有 ``tip``）：粗细和写的时候力度是 ``pressure`` 的地方一样，该存什么值。 */
export function evenPressure(pressure) {
  const f = clamp(PEN_LEAST + PEN_GAIN * clamp(pressure, 0, 1), PEN_FLOOR, 1);
  const force = Math.pow((f - PEN_FLOOR) / (1 - PEN_FLOOR), 1 / PEN_GAMMA);
  return clamp((force * PEN_KNEE) / (1 + PEN_KNEE - force), 0, 1);
}

// ``stroke.tip`` 的四位：起笔收尖、收笔收尖、粗细用新曲线（总是有，这样两头都不收的时候也不是 0）、采样稀
const TIP_START = 1;
const TIP_END = 2;
const TIP_CURVE = 4;
const TIP_SPARSE = 8;
/** 新写的钢笔笔画带的 ``tip``。 */
export const PEN_TIP = TIP_START | TIP_END | TIP_CURVE;

/** 新写的一笔的 ``tip``。``sparse``：设备一帧只报一个点，见 isSparse。 */
export function newTip(tool, sparse) {
  return (tool === "pen" ? PEN_TIP : TIP_CURVE) | (sparse ? TIP_SPARSE : 0);
}

// 比的时候先取整成存进文件的样子（一个字节），不然存一次再打开，刚好在边上的一笔会换样子
const stored = (pressure) => Math.floor(clamp(pressure, 0, 1) * 255 + 0.5);

/** 力度处处一样、又没有 ``tip`` 的：形状识别画的图形。直线、尖角都是算好的，不能再平滑、收尖。 */
function isEven(stroke) {
  const flat = stroke.p;
  if (stroke.tip) return false;
  for (let i = 5; i < flat.length; i += 3) if (stored(flat[i]) !== stored(flat[2])) return false;
  return true;
}

/**
 * 这一笔用哪条粗细曲线、哪几头收尖：0 是旧曲线、不收尖，其余见 TIP_START 那几个。
 *
 * 新写的笔画自己记着（``stroke.tip``）。以前写的没有记，从点上认：
 *
 * * 第一个点压感正好是 1：鼠标和手指写的，压感是从粗细折算来的；
 * * 压感处处一样：不带压感的笔，或者形状识别画的图形；
 * * 起笔那头是切口：看不到第一个点了，说不准；
 *
 * 这些照旧。剩下的是 Apple Pencil 写的，跟新写的一样画。
 */
export function strokeTip(stroke) {
  if (stroke.tool !== "pen") return 0;
  if (stroke.tip) return stroke.tip;
  const flat = stroke.p;
  if (stroke.cut & 1 || flat.length < 6) return 0;
  return stored(flat[2]) === 255 || isEven(stroke) ? 0 : PEN_TIP;
}

// 以前写的笔画，一半以上的点隔得比这远（世界单位）就算采样稀。用户在外壳里写的中位数是 1，在 Safari 里是 4.4
const SPARSE_GAP = 1.8;

/**
 * 这一笔的采样点是不是很稀。
 *
 * 外壳一秒给 240 个点，iPadOS 15 的 Safari 只在每帧给一个：一个对钩只有十来个点，最远的隔 80 个单位。这样的一笔
 * 画法不同，见 sparsePath。新写的自己记着，以前写的看点距。
 */
function isSparse(stroke) {
  if (stroke.tip) return (stroke.tip & TIP_SPARSE) !== 0;
  const flat = stroke.p;
  let far = 0;
  for (let i = 3; i + 2 < flat.length; i += 3) {
    const dx = flat[i] - flat[i - 3];
    const dy = flat[i + 1] - flat[i - 2];
    if (dx * dx + dy * dy > SPARSE_GAP * SPARSE_GAP) far += 1;
  }
  return far * 2 > flat.length / 3 - 1;
}

// 起笔处先丢掉多长一段（世界单位），挡落笔时一两个像素的抖动。不能按笔宽算：13 宽的笔要走满
// 13 个单位才开始出墨，写小字时每个笔画的头都被吞掉一截。
const START_NOISE = 1;
// 平滑时一个点最多挪这么远（世界单位）。手抖和读数的误差比这小；快写时采样点隔得很远，不拦着的话
// 弯会被削掉一大截
const MAX_NUDGE = 0.5;
// 路径上的点挨得比这还近（世界单位；很细的笔按笔宽的一成）就去掉：改变不了形状，方向却乱跳。
// 粗笔不能放宽，不然往回折的那个尖端会被丢掉，折点缺一块
const MIN_SPACING = 0.2;
// 转角超过这么多（弧度）就画出笔尖转过去的圆弧；圆弧上的点最多隔这么远
const TURN_STEP = Math.PI / 12;
const TURN_COS = Math.cos(TURN_STEP);

// 手写的点怎么平滑：每个点和前后各几个点加权平均，权重左右对称，下面写的是中间那个和一侧的。离笔画
// 两端近的点两边够不到那么远，用短一些的，端点自己不动。
//
// 位置用的是二次的 Savitzky–Golay（7 个点）再接 1:2:1 和 1:4:1：同样多的抖动，1:2:1 多做几遍会把弯削小，这个
// 几乎不削。
const PLACE = [
  [[1], 1],
  [[2, 1], 4],
  [[6, 4, 1], 16],
  [[58, 38, 6, -3], 140],
  [[26, 22, 10, -1, -2], 84],
  [[148, 124, 61, 4, -9, -2], 504],
];
// 粗细用的窗口宽得多：读数抖、突跳一下、掉到 0，都不能变成线上的一个包
const WEIGHT = [
  [[1], 1],
  [[2, 1], 4],
  [[6, 4, 1], 16],
  [[20, 15, 6, 1], 64],
  [[70, 56, 28, 8, 1], 256],
  [[252, 210, 120, 45, 10, 1], 1024],
  [[924, 792, 495, 220, 66, 12, 1], 4096],
];

// 两个点之间插多少个：曲线离折线不超过 BEND / 8（世界单位），相邻两小段的转角不超过 VEER（弧度），最多 MOST_STEPS 个
const BEND = 0.2;
const VEER = 0.2;
const MOST_STEPS = 8;

// 起笔、收笔收尖：多长一段，尖上剩多粗，都是线宽的几倍。用力轻、本来就没有这么粗的，不再收：抬笔时压感自己会降，
// 两样乘在一起，尖上只剩三成，像刺（PencilKit 剩 0.55 到 0.7，tools/pencilkit/ends.py 量的）
const START_TAPER = 1.5;
const END_TAPER = 2.4;
const START_TIP = 0.6;
const END_TIP = 0.65;
// 收尖的地方每隔这么远（线宽的几倍）至少有一个点，不然走得快时画不出尖
const TAPER_STEP = 0.4;
// 不到 TAP 倍线宽长的算一个点：完全不收尖，至少 DOT 倍线宽粗，不然句号、i 上的点会变小（真写的句号要走出
// 0.3 到 1.3 倍线宽）。再长就慢慢收，到 SHORT 倍线宽和长笔画一样
const TAP = 1.5;
const SHORT = 4;
const DOT = 0.9;

/** 采样点换成 ``[x, y, 第三个值]``，起笔的抖动去掉。 */
function samplesOf(flat, third) {
  const raw = [];
  for (let i = 0; i + 2 < flat.length; i += 3) {
    const x = flat[i];
    const y = flat[i + 1];
    if (raw.length === 1 && i + 5 < flat.length) {
      const dx = x - raw[0][0];
      const dy = y - raw[0][1];
      if (dx * dx + dy * dy < START_NOISE * START_NOISE) {
        // 位置不要，力度留最重的：点一个点时两头都轻，中间那一下才是它该有的大小
        raw[0][2] = Math.max(raw[0][2], third(flat[i + 2]));
        continue;
      }
    }
    raw.push([x, y, third(flat[i + 2])]);
  }
  return raw;
}

/** 图形走过的路径：每个点和前后两个点取加权平均（1:2:1）。转角是连着三个一样的点，挪不动。 */
function evenPath(raw) {
  return raw.map((b, i) => {
    if (i === 0 || i + 1 === raw.length) return b;
    const a = raw[i - 1];
    const c = raw[i + 1];
    const dx = (a[0] - 2 * b[0] + c[0]) / 4;
    const dy = (a[1] - 2 * b[1] + c[1]) / 4;
    const k = Math.min(1, MAX_NUDGE / (Math.sqrt(dx * dx + dy * dy) || 1));
    return [b[0] + dx * k, b[1] + dy * k, (a[2] + 2 * b[2] + c[2]) / 4];
  });
}

const distance = (a, b) => Math.sqrt((b[0] - a[0]) * (b[0] - a[0]) + (b[1] - a[1]) * (b[1] - a[1]));

/** 按对称的权重平均第 ``k`` 个分量，窗口碰到两端就缩短。 */
function blend(raw, i, k, windows) {
  const reach = Math.min(windows.length - 1, i, raw.length - 1 - i);
  const weights = windows[reach][0];
  let sum = weights[0] * raw[i][k];
  for (let j = 1; j <= reach; j++) sum += weights[j] * (raw[i - j][k] + raw[i + j][k]);
  return sum / windows[reach][1];
}

/** 平滑之后的第 ``i`` 个点。 */
function smoothed(raw, i) {
  const x = raw[i][0];
  const y = raw[i][1];
  const dx = blend(raw, i, 0, PLACE) - x;
  const dy = blend(raw, i, 1, PLACE) - y;
  const k = Math.min(1, MAX_NUDGE / (Math.sqrt(dx * dx + dy * dy) || 1));
  return [x + dx * k, y + dy * k, blend(raw, i, 2, WEIGHT)];
}

/**
 * 曲线经过第 ``i`` 个点时每走一个单位长度挪多少（``[x, y]``）。前后两段的方向按远近加权，近的那一段说了算；
 * 拐得越急走得越慢，折返的地方停下来，不然尖角两边会鼓出去。
 */
function heading(a, b, c) {
  const px = b[0] - a[0];
  const py = b[1] - a[1];
  const qx = c[0] - b[0];
  const qy = c[1] - b[1];
  const p = Math.sqrt(px * px + py * py);
  const q = Math.sqrt(qx * qx + qy * qy);
  if (!p || !q) return [0, 0];
  const slow = (1 + (px * qx + py * qy) / (p * q)) / 2;
  const wp = (slow * slow * q) / (p * (p + q));
  const wq = (slow * slow * p) / (q * (p + q));
  return [px * wp + qx * wq, py * wp + qy * wq];
}

/**
 * 手写的笔走过的路径（``[x, y, 第三个值]``）：先平滑，再把点连成曲线，弯的地方点插密一些。
 *
 * 采样点直接连起来，放大了看是一段段折线，还带着手抖和取整的锯齿。曲线经过平滑后的每个点，方向是连续的。
 * 平滑前后对称地取，路径才不会往弯的内侧偏，也不会拖后。
 *
 * ``dense``：``[离起点多远以内, 离终点多远以内, 间隔]``，这两头点至少隔这么密，收尖用。
 *
 * ``grown``：还在写的一笔，已经不会再变的前半段留在里面，下一帧接着往后算（见 startGrowing）。前 ``firm`` 个点
 * 是写好的，后面的是预测。
 */
function inkPath(raw, dense, grown = null, firm = raw.length) {
  const n = raw.length;
  if (n < 2 || (n < 3 && !dense)) return raw;
  const at = grown ? grown.at.slice() : [];
  for (let i = at.length; i < n; i++) at.push(smoothed(raw, i));
  let left = Infinity; // 到终点还有多远，末尾不收尖就不用知道
  if (dense && dense[1]) {
    left = 0;
    for (let i = 0; i + 1 < n; i++) {
      const [dx, dy] = [at[i + 1][0] - at[i][0], at[i + 1][1] - at[i][1]];
      left += Math.sqrt(dx * dx + dy * dy);
    }
  }
  const out = grown && grown.ends.length ? grown.out.slice() : [at[0]];
  const ends = grown ? grown.ends.slice() : []; // 每一段画完时 out 有几个点、走了多远
  const from = ends.length;
  let gone = from ? ends[from - 1][1] : 0;
  let before = from ? heading(at[from - 1], at[from], at[from + 1]) : null;
  for (let i = from; i + 1 < n; i++) {
    const x = at[i][0];
    const y = at[i][1];
    const r = at[i][2];
    const dx = at[i + 1][0] - x;
    const dy = at[i + 1][1] - y;
    const dr = at[i + 1][2] - r;
    const d = Math.sqrt(dx * dx + dy * dy);
    const after = i + 2 < n ? heading(at[i], at[i + 1], at[i + 2]) : null;
    // 起点、终点的速度，这一段算一个单位时间
    const ux = before ? before[0] * d : dx;
    const uy = before ? before[1] * d : dy;
    const ur = before ? (at[i + 1][2] - at[i - 1][2]) / 2 : dr;
    const vx = after ? after[0] * d : dx;
    const vy = after ? after[1] * d : dy;
    const vr = after ? (at[i + 2][2] - r) / 2 : dr;
    before = after;
    const off = Math.sqrt((ux - dx) * (ux - dx) + (uy - dy) * (uy - dy));
    const end = Math.sqrt((vx - dx) * (vx - dx) + (vy - dy) * (vy - dy));
    const bend = off + end + Math.max(off, end);
    left -= d;
    const gap = dense && (gone < dense[0] || left < dense[1]) ? dense[2] : Infinity;
    gone += d;
    let steps = 1;
    while (
      steps < MOST_STEPS &&
      (2 * bend > BEND * steps * steps || off + end > VEER * d * steps || d > gap * steps)
    ) steps += 1;
    for (let k = 1; k < steps; k++) {
      const t = k / steps;
      const u = 1 - t;
      const far = t * t * (3 - 2 * t);
      const lead = t * u * u;
      const lag = t * t * u;
      out.push([
        x + dx * far + ux * lead - vx * lag,
        y + dy * far + uy * lead - vy * lag,
        r + dr * far + ur * lead - vr * lag,
      ]);
    }
    out.push(at[i + 1]);
    if (grown) ends.push([out.length, gone]);
  }
  if (grown) {
    // 平滑看得到后面 WEIGHT.length - 1 个点，一段曲线还要看后面一个点
    const done = Math.max(0, Math.min(firm, n) - WEIGHT.length + 1);
    grown.at = at.slice(0, done);
    grown.ends = ends.slice(0, Math.max(0, done - 2));
    grown.out = grown.ends.length ? out.slice(0, grown.ends[grown.ends.length - 1][0]) : [];
  }
  return out;
}

// ---------------------------------------------------------------- 采样稀的笔画
//
// 点隔得远的时候，曲线要是穿过每个点，几个像素的误差就成了波浪，弯的地方塌成折角（用户 2026-12-25 在 iPad 的
// 网页上写的对钩）。这里用平滑样条：允许每个点挪开一点，换最平顺的曲线。拿外壳写的 233 笔每四个点留一个，画出来
// 离原来的路径平均 0.19 个单位，穿过每个点的画法是 0.43。

// 点能挪多开：越大越平顺，也越不贴着采样点；再多也不超过离得近的那个邻居的 SPARSE_NUDGE 倍远
const SPARSE_LOOSE = 0.03;
const SPARSE_NUDGE = 0.2;
// 转角超过这么多的是写的人真的折返，两边各画各的（余弦，115°）
const SPARSE_CORNER = -0.42261826174069944;
// 起笔、收笔那一点往回勾的小钩：不到线宽的 HOOK 倍长、最多 MOST_HOOK，方向折了 70° 以上（余弦），去掉
const HOOK = 0.6;
const MOST_HOOK = 2;
const HOOK_TURN = 0.3420201433256687;
const SPARSE_STEPS = 100;

/** 从 a 到 b 和从 b 到 c 两个方向夹角的余弦。 */
function straightness(a, b, c) {
  const [px, py, qx, qy] = [b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]];
  return (px * qx + py * qy) / (Math.sqrt((px * px + py * py) * (qx * qx + qy * qy)) || 1);
}

/** 起笔那头的小钩去掉，力度留重的。收笔那头倒过来再做一遍。 */
function withoutHook(raw, w) {
  const most = Math.min(HOOK * w, MOST_HOOK);
  let from = 0;
  while (raw.length - from > 3 && from < 2) {
    const [a, b, c] = [raw[from], raw[from + 1], raw[from + 2]];
    if (distance(a, b) >= most || straightness(a, b, c) > HOOK_TURN) break;
    from += 1;
  }
  if (!from) return raw;
  const out = raw.slice(from);
  out[0] = [out[0][0], out[0][1], Math.max(...raw.slice(0, from + 1).map((p) => p[2]))];
  return out;
}

/** 采样稀的一笔走过的路径，参数和结果同 inkPath。``ends``：起笔、收笔是不是真的，切口那头不去小钩。 */
function sparsePath(given, w, dense, ends) {
  let raw = given.filter((p, i) => i === 0 || distance(p, given[i - 1]) > 1e-6);
  if (ends[0]) raw = withoutHook(raw, w);
  if (ends[1]) raw = withoutHook(raw.reverse(), w).reverse();
  const n = raw.length;
  if (n < 2) return raw;
  // 粗细只和前后两个点平均：隔得这么远，再多就把一笔里的轻重抹平了
  const wide = WEIGHT.slice(0, 3);
  const at = raw.map((p, i) => [p[0], p[1], blend(raw, i, 2, wide)]);
  let left = 0;
  for (let i = 0; i + 1 < n; i++) left += distance(at[i], at[i + 1]);
  let gone = 0;
  const out = [at[0]];
  for (let from = 0; from + 1 < n; ) {
    let to = from + 1;
    while (to + 1 < n && straightness(at[to - 1], at[to], at[to + 1]) > SPARSE_CORNER) to += 1;
    const { place, bend, h } = relax(at.slice(from, to + 1));
    for (let i = 0; i + 1 < place.length; i++) {
      const [a, b, p, q] = [place[i], place[i + 1], bend[i], bend[i + 1]];
      const d = distance(at[from + i], at[from + i + 1]);
      const k = (h[i] * h[i]) / 6;
      const curl = 6 * k * (Math.sqrt(p[0] * p[0] + p[1] * p[1]) + Math.sqrt(q[0] * q[0] + q[1] * q[1]));
      left -= d;
      const gap = dense && (gone < dense[0] || left < dense[1]) ? dense[2] : Infinity;
      gone += d;
      let steps = 1;
      while (
        steps < SPARSE_STEPS && (curl > BEND * steps * steps || curl > VEER * d * steps || d > gap * steps)
      ) steps += 1;
      for (let j = 1; j <= steps; j++) {
        const t = j / steps;
        const u = 1 - t;
        const pu = k * (u * u * u - u);
        const qt = k * (t * t * t - t);
        out.push([
          u * a[0] + t * b[0] + pu * p[0] + qt * q[0],
          u * a[1] + t * b[1] + pu * p[1] + qt * q[1],
          u * a[2] + t * b[2],
        ]);
      }
    }
    from = to;
  }
  return out;
}

/**
 * 平滑样条（Reinsch）：两头不动，中间的点挪一点，让整条曲线弯得最匀。返回挪好的点 ``place``、每个点上的二阶导数
 * ``bend`` 和每一段的参数长度 ``h``（弦长的 0.75 次方，点疏密不匀时不会冲过头）。
 *
 * 解一个五对角的方程组，和点数成正比。
 */
function relax(points) {
  const n = points.length;
  const d = [];
  const h = [];
  for (let i = 0; i + 1 < n; i++) {
    d.push(distance(points[i], points[i + 1]));
    h.push(Math.sqrt(d[i]) * Math.sqrt(Math.sqrt(d[i])));
  }
  const place = points.map((p) => p.slice());
  const bend = points.map(() => [0, 0]);
  const m = n - 2; // 中间有几个点
  if (m < 1) return { place, bend, h };
  const loose = [0];
  for (let i = 1; i <= m; i++) {
    const near = Math.min(h[i - 1], h[i]);
    loose.push(SPARSE_LOOSE * near * near * near);
  }
  loose.push(0);
  const one = (i) => 1 / h[i]; // 第 i 个方程里前、中、后三个点的系数
  const two = (i) => -1 / h[i] - 1 / h[i + 1];
  const three = (i) => 1 / h[i + 1];
  // 分解成 L·D·Lᵀ：first、second 是 L 离对角线一格、两格的系数
  const first = [];
  const second = [];
  const diagonal = [];
  const z = [];
  for (let i = 0; i < m; i++) {
    const l2 = i > 1 ? (three(i - 2) * one(i) * loose[i]) / diagonal[i - 2] : 0;
    let l1 = 0;
    if (i > 0) {
      const beside = h[i] / 6 + two(i - 1) * one(i) * loose[i] + three(i - 1) * two(i) * loose[i + 1];
      l1 = (beside - (i > 1 ? l2 * diagonal[i - 2] * first[i - 1] : 0)) / diagonal[i - 1];
    }
    let own = (h[i] + h[i + 1]) / 3;
    own += one(i) * one(i) * loose[i] + two(i) * two(i) * loose[i + 1] + three(i) * three(i) * loose[i + 2];
    if (i > 0) own -= l1 * l1 * diagonal[i - 1];
    if (i > 1) own -= l2 * l2 * diagonal[i - 2];
    first.push(l1);
    second.push(l2);
    diagonal.push(own);
    const row = [0, 0];
    for (const k of [0, 1]) {
      const [a, b, c] = [points[i][k], points[i + 1][k], points[i + 2][k]];
      row[k] = (c - b) / h[i + 1] - (b - a) / h[i];
      if (i > 0) row[k] -= l1 * z[i - 1][k];
      if (i > 1) row[k] -= l2 * z[i - 2][k];
    }
    z.push(row);
  }
  for (let i = m - 1; i >= 0; i--) {
    for (const k of [0, 1]) {
      let v = z[i][k] / diagonal[i];
      if (i + 1 < m) v -= first[i + 1] * bend[i + 2][k];
      if (i + 2 < m) v -= second[i + 2] * bend[i + 3][k];
      bend[i + 1][k] = v;
    }
  }
  for (let i = 1; i <= m; i++) {
    const move = [0, 1].map(
      (k) => -loose[i] * ((bend[i + 1][k] - bend[i][k]) / h[i] - (bend[i][k] - bend[i - 1][k]) / h[i - 1])
    );
    const most = SPARSE_NUDGE * Math.min(d[i - 1], d[i]);
    const share = Math.min(1, most / (Math.sqrt(move[0] * move[0] + move[1] * move[1]) || 1));
    place[i][0] += move[0] * share;
    place[i][1] += move[1] * share;
  }
  return { place, bend, h };
}

/** 走了 ``total`` 长的一笔收多少：0 是算一个点，完全不收，1 是和长笔画一样。 */
const fullness = (total, w) => clamp((total / w - TAP) / (SHORT - TAP), 0, 1);

/**
 * 起笔、收笔收尖，返回新的路径。只动离端点几个线宽以内的，写的时候再多写一个点，前面的不会变。
 *
 * 不靠压感自己变轻：抬笔前最后几个采样的力度更新要等抬笔以后才到（docs/ipad-shell.zh-CN.md 7.2 节）。
 */
function taper(path, w, start, end, whole) {
  const along = [0];
  for (let i = 1; i < path.length; i++) {
    const dx = path[i][0] - path[i - 1][0];
    const dy = path[i][1] - path[i - 1][1];
    along.push(along[i - 1] + Math.sqrt(dx * dx + dy * dy));
  }
  const total = along[along.length - 1];
  // 切出来的一截有多长，和这一笔写了多长无关：不算短。本来就短的，切开时已经改好了，见 keepLook
  const full = whole ? fullness(total, w) : 1;
  const dot = (w / 2) * DOT * (1 - full);
  const ease = (tip, r, x) => {
    const least = (tip * w) / 2;
    return x >= 1 || r <= least ? r : least + (r - least) * x * (2 - x);
  };
  return path.map((point, i) => {
    let thin = point[2];
    if (start) thin = ease(START_TIP, point[2], along[i] / (START_TAPER * w));
    if (end) thin = Math.min(thin, ease(END_TIP, point[2], (total - along[i]) / (END_TAPER * w)));
    const r = Math.max(point[2] + (thin - point[2]) * full, dot);
    return r === point[2] ? point : [point[0], point[1], r];
  });
}

/**
 * 笔画的轮廓点列（钢笔和马克笔），结果缓存在 ``stroke._pts`` 上。
 *
 * 就是圆笔尖沿路径扫过的地方：每一段往两侧各撑开一个半径，转弯的外侧补一段圆弧，两头是半圆。
 * ``cut`` 的两位是像素橡皮切出来的平口，那一头不收尖：那里不是收笔。``_open``：还在写，末尾照实际的
 * 粗细画，抬笔才收尖，不然笔尖走到哪尖就跟到哪，看着一直在闪。
 *
 * 轮廓以前由 perfect-freehand 算。它在转弯处往两侧撑开的距离是前后两个方向插值出来的，没有归一：
 * 弯越急撑得越短，超过 90° 时补的那个圆就从旁边凸出来，看上去是一个疙瘩（用户 2026-12-24 说的
 * 「毛刺」）。
 *
 * 为什么不会有洞：弯比笔还小的时候，内侧撑出去的点会往回走，那一小块绕向反过来，按 nonzero 填充
 * 和正着绕的抵消，笔画里就破一个白洞。所以往回走的地方不取前后两段的平均方向，两段各撑各的，中间
 * 经过路径上的点本身——这样每一块都是正着绕的，只会叠加，不会抵消。
 */
export function strokeOutline(stroke) {
  if (stroke._pts) return stroke._pts;
  if (stroke.p.length < 3) return []; // 对端刚落笔，点还没到
  return (stroke._pts = roundOutline(stroke._way || penPath(stroke), stroke.cut | 0));
}

/**
 * 圆笔尖走过的路径，每个点是 ``[x, y, 半径]``：平滑、收尖都做完了。画的和点中没有都按它。
 *
 * 量橡皮离它多远的（halfWidthNear）把它存在 ``stroke._way`` 上；画的只留轮廓，几千笔都留着太占内存。
 */
function penPath(stroke) {
  const cut = stroke.cut | 0;
  const tip = strokeTip(stroke);
  const w = Math.max(stroke.w, 0.6);
  const raw = samplesOf(stroke.p, (pressure) => strokeRadius(stroke.tool, stroke.w, pressure, tip));
  const start = tip & TIP_START && !(cut & 1);
  const end = tip & TIP_END && !(cut & 2) && !stroke._open;
  const dense = tip ? [start ? START_TAPER * w : 0, end ? END_TAPER * w : 0, TAPER_STEP * w] : null;
  const merged = stroke.p.length / 3 - raw.length;
  if (stroke._grown) stroke._grown.merged = merged;
  let smooth;
  if (isEven(stroke)) smooth = evenPath(raw);
  else if (isSparse(stroke)) smooth = sparsePath(raw, w, dense, [!(cut & 1), !(cut & 2 || stroke._open)]);
  else smooth = inkPath(raw, dense, stroke._grown, stroke._firm ? stroke._firm - merged : raw.length);
  if (start || end) smooth = taper(smooth, w, start, end, cut === 0);
  const near = Math.min(w / 10, MIN_SPACING);
  const path = [];
  smooth.forEach((point, i) => {
    const [x, y, r] = point;
    while (path.length) {
      const [px, py, pr] = path[path.length - 1];
      const d = Math.sqrt((x - px) * (x - px) + (y - py) * (y - py));
      // 笔尖整个落在前一个里面的点不影响形状，反过来就是前一个不影响。留着的话两侧的边会算错：
      // 点一下就抬起的短笔，起点粗、终点极细，常常这样
      if (d <= pr - r) return;
      if (d > r - pr) {
        // 最后一个点一定留着，离它太近的让位（起点除外）
        if (d < near && i + 1 < smooth.length) return;
        if (d >= near || path.length === 1) break;
      }
      path.pop();
    }
    path.push(point);
  });
  return path;
}

/**
 * 切开一笔之前，把它现在的样子记在点和 ``tip`` 上：切开之后只剩一截，下面几样都认不出来了。
 *
 * * 采样稀的一笔，曲线往哪弯要看前后好几个点。先把画出来的曲线取成密的点，切开后两截都还在原来的线上；
 * * 以前写的笔画没有 ``tip``，是从整笔的点认出来的；
 * * 很短的一笔少收尖、不细于一个点（见 taper），是按整笔的长度算的。不记的话，擦掉一头，剩下那头会忽然变尖。
 *   ``tip`` 记不下「收一半」，取近的那边。
 */
export function keepLook(stroke) {
  if (!isEven(stroke) && isSparse(stroke)) {
    const raw = samplesOf(stroke.p, (pressure) => pressure);
    const cut = stroke.cut | 0;
    stroke.p = sparsePath(raw, Math.max(stroke.w, 0.6), [Infinity, 0, 1], [!(cut & 1), !(cut & 2)]).flat();
    if (stroke.tip) stroke.tip &= ~TIP_SPARSE;
  }
  const tip = strokeTip(stroke);
  if (!tip) return;
  stroke.tip = tip;
  if (stroke.cut || !(tip & (TIP_START | TIP_END))) return; // 不是第一次切，上一次记过了
  const path = penPath(stroke);
  let total = 0;
  for (let i = 1; i < path.length; i++) total += distance(path[i - 1], path[i]);
  const full = fullness(total, Math.max(stroke.w, 0.6));
  if (full >= 0.5) return;
  stroke.tip = TIP_CURVE;
  const least = pressureForFactor(DOT * (1 - full));
  stroke.p = stroke.p.map((v, i) => (i % 3 === 2 ? Math.max(v, least) : v));
}

/** 从 ``(x, y)`` 往 ``normal`` 方向撑开 r，再转过 ``sweep`` 弧度，一路上的点（含两头）。 */
function arc(out, [x, y, r], [nx, ny], sweep) {
  const steps = Math.max(1, Math.ceil(Math.abs(sweep) / TURN_STEP - 1e-9));
  for (let k = 0; k <= steps; k++) {
    const c = Math.cos((sweep * k) / steps);
    const s = Math.sin((sweep * k) / steps);
    out.push([x + r * (nx * c - ny * s), y + r * (nx * s + ny * c)]);
  }
}

/** 圆笔尖沿 ``path``（``[x, y, 半径]``）扫过的轮廓，见 strokeOutline。 */
function roundOutline(path, cut) {
  const n = path.length;
  if (n === 1) {
    const dot = [];
    arc(dot, path[0], [1, 0], TAU);
    return dot;
  }
  const length = [];
  const side = []; // 每一段往左撑开的方向
  for (let i = 0; i + 1 < n; i++) {
    const dx = path[i + 1][0] - path[i][0];
    const dy = path[i + 1][1] - path[i][1];
    length.push(Math.sqrt(dx * dx + dy * dy));
    side.push([-dy / length[i], dx / length[i]]);
  }
  const mean = [side[0]]; // 每个点前后两段的平均方向
  const split = [false]; // 这个点前后两段各撑各的
  for (let i = 1; i + 1 < n; i++) {
    const [ax, ay] = side[i - 1];
    const [bx, by] = side[i];
    split.push(ax * bx + ay * by < TURN_COS);
    const m = Math.sqrt((ax + bx) * (ax + bx) + (ay + by) * (ay + by)) || 1;
    mean.push([(ax + bx) / m, (ay + by) / m]);
  }
  mean.push(side[n - 2]);
  split.push(false);
  // 撑出去的点往回走的那几段，两头都改成各撑各的。改了一头会影响旁边那段，所以查到没有为止
  for (let again = true; again; ) {
    again = false;
    for (let i = 0; i + 1 < n; i++) {
      const [sx, sy] = side[i];
      const along = (at) => (split[at] ? 0 : (mean[at][0] * sy - mean[at][1] * sx) * path[at][2]);
      const slip = along(i + 1) - along(i);
      if (length[i] - Math.abs(slip) > 1e-9) continue;
      for (const at of [i, i + 1]) {
        if (at === 0 || at === n - 1 || split[at]) continue;
        split[at] = true;
        again = true;
      }
    }
  }

  const left = [];
  const right = [];
  for (let i = 0; i < n; i++) {
    const [x, y, r] = path[i];
    const push = (out, [nx, ny], sign) => out.push([x + nx * r * sign, y + ny * r * sign]);
    if (!split[i]) {
      push(left, mean[i], 1);
      push(right, mean[i], -1);
      continue;
    }
    const a = side[i - 1];
    const b = side[i];
    const turn = Math.atan2(a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]);
    const [inner, outer, sign] = turn > 0 ? [left, right, 1] : [right, left, -1];
    push(inner, a, sign);
    inner.push([x, y], [x, y]); // 写两遍，连成曲线时才真的经过这个点
    push(inner, b, sign);
    arc(outer, path[i], [-a[0] * sign, -a[1] * sign], turn);
  }

  const cap = (at, flatEnd, from) => {
    const out = [];
    if (!flatEnd) arc(out, path[at], from, -Math.PI);
    else {
      // 平口：两个角各写两遍，角才是尖的
      const [x, y, r] = path[at];
      for (const sign of [1, 1, -1, -1]) out.push([x + from[0] * r * sign, y + from[1] * r * sign]);
    }
    return out;
  };
  const last = side[n - 2];
  return [
    ...left,
    ...cap(n - 1, cut & 2, last),
    ...right.reverse(),
    ...cap(0, cut & 1, [-side[0][0], -side[0][1]]),
  ];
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
  for (let i = 1; i < n; i++) {
    if (flat[i * 3 + 2] !== flat[2]) return { one: false, even: false };
    if (i > 1 && !one) one = same(i, i - 1) && same(i, i - 2);
    if (even && i + 1 < n) even = same(i, i - 1) || same(i, i + 1);
  }
  return { one: one || even, even };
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
  const raw = samplesOf(stroke.p, () => 0);
  let way;
  if (isEven(stroke)) way = bend(evenPath(raw), tol);
  else if (isSparse(stroke)) way = sparsePath(raw, w, null, [!(stroke.cut & 1), !(stroke.cut & 2 || stroke._open)]);
  else way = inkPath(raw);
  const pts = thinPath(way, tol);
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

/**
 * 这一笔开始写：``_open`` 表示末尾还不收尖，``_grown`` 是算好了不会再变的前半段。写长笔画时每来一个点都从头算，
 * 几千个点就跟不上了。抬笔用 stopGrowing。
 */
export function startGrowing(stroke) {
  stroke._open = true;
  stroke._grown = { at: [], ends: [], out: [], merged: 0 };
  return stroke;
}

export function stopGrowing(stroke) {
  stroke._open = false;
  stroke._grown = null;
  clearStrokeCache(stroke);
  return stroke;
}

/** 点变了，算好的形状作废。``from``：第几个点开始变的，还在写的一笔前面的留着用。 */
export function clearStrokeCache(stroke, from = 0) {
  const grown = stroke._grown;
  if (grown) {
    const done = Math.max(0, from - grown.merged - WEIGHT.length + 1);
    if (done < grown.at.length) {
      grown.at = grown.at.slice(0, done);
      grown.ends = grown.ends.slice(0, Math.max(0, done - 2));
      grown.out = grown.ends.length ? grown.out.slice(0, grown.ends[grown.ends.length - 1][0]) : [];
    }
  }
  stroke._layout = null;
  stroke._way = null;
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
  const flat = stroke.p;
  const tip = strokeTip(stroke);
  let maxR = tip ? (Math.max(stroke.w, 0.6) / 2) * DOT : 0; // 点一个点至少有这么粗，见 taper
  for (let i = 2; i < flat.length; i += 3) {
    const r = strokeRadius(stroke.tool, stroke.w, flat[i], tip);
    if (r > maxR) maxR = r;
  }
  return { x0, y0, x1, y1, r: maxR };
}

/**
 * 画一笔。遮罩不在这里处理——擦掉的地方由 renderer.js 在这一笔画完之后
 * 把背景重新画回去，见 paintStrokes。``blend``：荧光笔怎么混色，见 inkBlend。
 */
export function drawStroke(ctx, stroke, blend = "darken") {
  kindOf(stroke).draw(ctx, stroke, blend);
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
  const { half, dist } = halfWidthNear(stroke, x, y, x, y, radius + bbox.r);
  return dist <= radius + half;
}

// ------------------------------------------------------- 像素橡皮擦（切笔画）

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
        add(cx, cy, cp);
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
 *
 * ``reach``：离得比这还远就肯定没碰到，不用量有多远（返回 Infinity）。
 */
function halfWidthNear(stroke, x0, y0, x1, y1, reach) {
  const flat = stroke.p;
  const count = (flat.length / 3) | 0;
  if (!count) return { half: 0, dist: Infinity }; // 对端刚落笔，点还没到
  if (stroke.tool === "highlighter") return nibNear(stroke, count, x0, y0, x1, y1);
  const path = stroke._way || (stroke._way = penPath(stroke));
  const radiusAt = (i) => Math.max(0.35, path[i][2]);
  let half = radiusAt(0);
  if (path.length === 1) return { half, dist: pointSegmentDistance(path[0][0], path[0][1], x0, y0, x1, y1) };
  let best = 2 * reach + 1; // 曲线上的粗细会比每个采样点的都大一点点，多留一些
  let dist = Infinity;
  const [left, right] = x0 < x1 ? [x0, x1] : [x1, x0];
  const [top, bottom] = y0 < y1 ? [y0, y1] : [y1, y0];
  for (let i = 0; i + 1 < path.length; i++) {
    const a = path[i];
    const b = path[i + 1];
    // 横着或竖着就已经比找到的远：不用细算。曲线上的点比采样点多几倍，绝大多数都在这里跳过
    if (Math.min(a[0], b[0]) - right >= best || left - Math.max(a[0], b[0]) >= best) continue;
    if (Math.min(a[1], b[1]) - bottom >= best || top - Math.max(a[1], b[1]) >= best) continue;
    const d = segmentDistance(a[0], a[1], b[0], b[1], x0, y0, x1, y1);
    if (d < best) {
      best = dist = d;
      half = Math.max(radiusAt(i), radiusAt(i + 1));
    }
  }
  return { half, dist };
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
  const { half, dist } = halfWidthNear(stroke, x0, y0, x1, y1, radius + bbox.r);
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
  const out = [];
  // 每段末尾那个点也是下一段的开头，所以每段实际前进 MAX-1 个点
  const step = MAX_STROKE_POINTS - 1;
  for (let start = 0; start < count - 1; start += step) {
    const end = Math.min(start + MAX_STROKE_POINTS, count);
    const piece = { ...stroke, p: flat.slice(start * 3, end * 3) };
    if (out.length) piece.id = makeId();
    // 接缝不是起笔、收笔，不收尖
    if (stroke.tip && start > 0) piece.tip &= ~TIP_START;
    if (stroke.tip && end < count) piece.tip &= ~TIP_END;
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

