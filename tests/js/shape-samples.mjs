// 造出来的手写笔画，给形状识别的测试用（tests/js/shape-fit.test.mjs）。坐标是屏幕像素。
//
// 每一笔都带两种不准：慢的（手画歪、画弯，按大小的比例）和快的（取整、手抖一两个像素）。随机数带种子，
// 每次跑出来的一样。这里没有任何真实笔迹。

export function random(seed) {
  let s = seed >>> 0;
  const next = () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  return { next, between: (a, b) => a + (b - a) * next(), sign: () => (next() < 0.5 ? -1 : 1), pick: (list) => list[Math.floor(next() * list.length)] };
}

/**
 * 像用笔沿折线 ``path`` 走一遍：每隔几个像素一个点，转角略圆，整体慢慢地歪出去（最多约 ``wobble`` 像素），
 * 坐标取整。
 */
export function draw(rng, path, wobble) {
  const waves = [0, 1].map(() => [1, 2, 3.3].map((f) => ({ f: f * rng.between(0.7, 1.3), at: rng.between(0, 7), size: rng.between(0.3, 1) / f })));
  const gap = rng.between(2.5, 7);
  const dense = [];
  for (let i = 1; i < path.length; i++) {
    const [p, q] = [path[i - 1], path[i]];
    const n = Math.max(1, Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1])));
    for (let k = i === 1 ? 0 : 1; k <= n; k++) dense.push([p[0] + ((q[0] - p[0]) * k) / n, p[1] + ((q[1] - p[1]) * k) / n]);
  }
  const out = [];
  let since = Infinity;
  dense.forEach(([x, y], i) => {
    since += i ? Math.hypot(x - dense[i - 1][0], y - dense[i - 1][1]) : 0;
    if (since < gap && i + 1 < dense.length) return;
    since = 0;
    // 转角：取前后几个像素的平均
    const near = dense.slice(Math.max(0, i - 2), i + 3);
    const [ax, ay] = [0, 1].map((k) => near.reduce((sum, q) => sum + q[k], 0) / near.length);
    const t = i / dense.length;
    const off = waves.map((list) => wobble * list.reduce((sum, w) => sum + w.size * Math.sin(w.f * 2 * Math.PI * t + w.at), 0) * 0.7);
    out.push([Math.round(ax + off[0] + rng.between(-0.6, 0.6)), Math.round(ay + off[1] + rng.between(-0.6, 0.6))]);
  });
  return out;
}

const turned = (points, r, at = [500, 400]) =>
  points.map(([x, y]) => [at[0] + x * Math.cos(r) - y * Math.sin(r), at[1] + x * Math.sin(r) + y * Math.cos(r)]);

/** 一圈的接头：可能没接上，也可能画过头一截。``ring`` 首尾相接。 */
function closed(rng, ring, most = 0.06) {
  const length = ring.slice(1).reduce((sum, q, i) => sum + Math.hypot(q[0] - ring[i][0], q[1] - ring[i][1]), 0);
  const extra = length * rng.between(-most * 0.6, most);
  const out = ring.map((q) => [...q]);
  let left = Math.abs(extra);
  if (extra < 0) {
    while (left > 0 && out.length > 2) {
      const [p, q] = [out[out.length - 2], out[out.length - 1]];
      const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
      if (d > left) {
        out[out.length - 1] = [q[0] + ((p[0] - q[0]) * left) / d, q[1] + ((p[1] - q[1]) * left) / d];
        break;
      }
      out.pop();
      left -= d;
    }
    return out;
  }
  for (let i = 1; i < ring.length && left > 0; i++) {
    const [p, q] = [ring[i - 1], ring[i]];
    const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
    const f = Math.min(1, left / d);
    out.push([p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f]);
    left -= d;
  }
  return out;
}

const spin = (rng, corners) => {
  const from = Math.floor(rng.next() * corners.length);
  const list = [...corners.slice(from), ...corners.slice(0, from)];
  if (rng.next() < 0.5) list.reverse();
  return [...list, list[0]];
};

const tilt = (rng) => (rng.next() < 0.5 ? rng.between(-0.12, 0.12) : rng.between(-Math.PI, Math.PI));

/** 两撇的四个端点：尖差一点、左右不一样长。``shaft`` 是杆子的长，尖在 (shaft, 0)。 */
function barbs(rng, shaft) {
  const size = Math.max(15, Math.min(60, shaft * rng.between(0.06, 0.4)));
  return [1, -1].map((side) => {
    const long = size * rng.between(0.8, 1.2);
    const open = side * rng.between(0.35, 0.85);
    return [shaft - long * Math.cos(open), long * Math.sin(open)];
  });
}

/** 每种图形怎么画一笔。``shaky``：慢的那种不准，占大小的比例。 */
export const SHAPES = {
  line(rng, shaky) {
    const length = rng.between(50, 500);
    return draw(rng, turned([[0, 0], [length, 0]], tilt(rng)), length * shaky);
  },
  arrow(rng, shaky) {
    const shaft = rng.between(75, 420);
    const [one, two] = barbs(rng, shaft);
    const tip = [shaft, 0];
    const past = [shaft + rng.between(-3, 5), rng.between(-4, 4)]; // 倒钩回来时对不准尖
    if (rng.next() < 0.5) [one[1], two[1]] = [-one[1], -two[1]];
    return draw(rng, turned([[0, 0], tip, one, past, two], tilt(rng)), shaft * shaky);
  },
  ellipse(rng, shaky) {
    const a = rng.between(32, 200);
    const b = a * rng.between(0.4, 1);
    if (Math.max(a, b) * 2 < 60) return SHAPES.ellipse(rng, shaky);
    const from = rng.between(0, 7);
    const way = rng.sign();
    const ring = Array.from({ length: 73 }, (_, i) => {
      const t = from + (way * i * 2 * Math.PI) / 72;
      return [a * Math.cos(t), b * Math.sin(t)];
    });
    return draw(rng, turned(closed(rng, ring), tilt(rng)), 2 * a * shaky);
  },
  rect(rng, shaky) {
    const w = rng.between(64, 400);
    const h = w * rng.between(0.35, 1);
    const ring = spin(rng, [[0, 0], [w, 0], [w, h], [0, h]]);
    return draw(rng, turned(closed(rng, ring), tilt(rng)), Math.hypot(w, h) * shaky);
  },
  triangle(rng, shaky) {
    const w = rng.between(70, 380);
    const h = w * rng.between(0.6, 1.2);
    const ring = spin(rng, [[0, 0], [w, 0], [w * rng.between(0.1, 0.9), h]]);
    return draw(rng, turned(closed(rng, ring), tilt(rng)), w * shaky);
  },
  quad(rng, shaky) {
    const w = rng.between(80, 360);
    const h = w * rng.between(0.45, 0.78);
    const lean = rng.between(0.3, 0.6) * w;
    const corners = rng.next() < 0.5 ? [[w / 2, 0], [w, h / 2], [w / 2, h], [0, h / 2]] : [[lean, 0], [lean + w, 0], [w, h], [0, h]];
    return draw(rng, turned(closed(rng, spin(rng, corners)), 0.05 * rng.sign()), w * shaky);
  },
};

// ------------------------------------------------------------- 头尾的毛病
//
// 真的用手画，起笔、收笔常带一小截不属于图形的。大小和比例参照手画的几笔量出来的，笔画本身是造的。

const pathLength = (path) => path.slice(1).reduce((sum, q, i) => sum + Math.hypot(q[0] - path[i][0], q[1] - path[i][1]), 0);

/** 沿折线每两像素一个点。 */
function dense(path) {
  const out = [path[0]];
  for (let i = 1; i < path.length; i++) {
    const [p, q] = [path[i - 1], path[i]];
    const n = Math.max(1, Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1]) / 2));
    for (let k = 1; k <= n; k++) out.push([p[0] + ((q[0] - p[0]) * k) / n, p[1] + ((q[1] - p[1]) * k) / n]);
  }
  return out;
}

/** 已经画好的 ``points`` 开头加一个钩：先从 ``long`` 像素外沿着差不多的路画回起点，偏开一点点角度。 */
function hooked(rng, points, long) {
  const [x0, y0] = points[0];
  const lean = rng.between(0.02, 0.14) * rng.sign();
  const hook = [];
  for (const [x, y] of points.slice(1)) {
    const [dx, dy] = [x - x0, y - y0];
    if (Math.hypot(dx, dy) > long) break;
    hook.unshift([Math.round(x0 + dx - dy * lean), Math.round(y0 + dy + dx * lean)]);
  }
  return [...hook, ...points];
}
const hookedEnd = (rng, points, long) => hooked(rng, [...points].reverse(), long).reverse();

/** 没有毛病的折线，首尾相接的那几种。 */
const RINGS = {
  ellipse(rng) {
    const a = rng.between(50, 180);
    const b = a * rng.between(0.5, 1);
    const [from, way] = [rng.between(0, 7), rng.sign()];
    return Array.from({ length: 73 }, (_, i) => {
      const t = from + (way * i * 2 * Math.PI) / 72;
      return [a * Math.cos(t), b * Math.sin(t)];
    });
  },
  rect(rng) {
    const w = rng.between(110, 360);
    const h = w * rng.between(0.45, 1);
    return spin(rng, [[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]]);
  },
  triangle(rng) {
    const w = rng.between(120, 340);
    const h = w * rng.between(0.65, 1.1);
    const x = w * rng.between(-0.35, 0.35);
    return spin(rng, [[-w / 2, h / 3], [w / 2, h / 3], [x, (-2 * h) / 3]]);
  },
};

/** 一圈画完又多画了一段，和开头并排，离开一点。 */
function overlapped(rng, ring) {
  const loop = dense(ring);
  const extra = Math.floor(loop.length * rng.between(0.05, 0.12));
  const path = [...loop, ...loop.slice(1, extra)];
  const drift = rng.between(0.04, 0.1) * rng.sign();
  const from = path.length * 0.85;
  return path.map(([x, y], i) => {
    const k = 1 + drift * Math.max(0, (i - from) / (path.length - from));
    return [x * k, y * k];
  });
}

/** 两条边在起笔的角上交叉，头尾都冲出去一截。 */
function crossed(rng, ring) {
  const length = pathLength(ring);
  const beyond = (p, q, d) => {
    const l = Math.hypot(p[0] - q[0], p[1] - q[1]);
    return [p[0] + ((p[0] - q[0]) * d) / l, p[1] + ((p[1] - q[1]) * d) / l];
  };
  const n = ring.length;
  const out = [...ring];
  out[0] = beyond(ring[0], ring[1], length * rng.between(0.02, 0.06));
  out[n - 1] = beyond(ring[n - 1], ring[n - 2], length * rng.between(0.05, 0.12));
  return out;
}

/** 起笔从圈里面钩出来，收笔画过起点再往里钩。 */
function curled(rng, ring) {
  const once = dense(ring);
  const loop = [...once, ...once.slice(1, Math.floor(once.length * rng.between(0.04, 0.1)))];
  const n = loop.length;
  const depth = rng.between(0.12, 0.26);
  const drawn = loop.map(([x, y], i) => {
    const k = 1 - depth * Math.max(0, 1 - i / (n * 0.12));
    return [x * k, y * k];
  });
  const inward = ([x, y], along, long) => {
    const r = Math.atan2(-y, -x) + along;
    return [x + long * Math.cos(r), y + long * Math.sin(r)];
  };
  const size = pathLength(ring);
  const first = inward(drawn[0], rng.between(-0.6, 0.6), size * rng.between(0.01, 0.02));
  const end = inward(drawn[n - 1], rng.between(-0.6, 0.6), size * rng.between(0.03, 0.05));
  return [first, ...drawn, end];
}

/** ``FLAWS[图形][毛病](rng, shaky)``：画一笔带毛病的。 */
export const FLAWS = Object.fromEntries(
  Object.entries(RINGS).map(([name, ring]) => {
    const drawn = (spoil) => (rng, shaky) => {
      const path = spoil(rng, ring(rng));
      return draw(rng, turned(path, tilt(rng)), (shaky * pathLength(path)) / 3);
    };
    const ways = { 重叠一段: drawn(overlapped), 两头带钩: drawn(curled) };
    if (name !== "ellipse") ways.交叉冲过头 = drawn(crossed);
    return [name, ways];
  }),
);
const hookLength = (rng, length) => Math.min(60, length * rng.between(0.05, 0.1));
const straight = (hooks) => (rng, shaky) => {
  const length = rng.between(150, 560);
  let points = draw(rng, turned([[0, 0], [length, 0]], tilt(rng)), length * shaky);
  if (hooks.includes("起")) points = hooked(rng, points, hookLength(rng, length));
  if (hooks.includes("收")) points = hookedEnd(rng, points, hookLength(rng, length));
  return points;
};
FLAWS.line = { 起笔小钩: straight("起"), 收笔小钩: straight("收"), 两头小钩: straight("起收") };
FLAWS.arrow = {
  起笔小钩(rng, shaky) {
    const shaft = rng.between(150, 420);
    const [one, two] = barbs(rng, shaft);
    const [a, b] = [[0, 0], [shaft, 0]];
    return hooked(rng, draw(rng, turned([a, b, one, b, two], tilt(rng)), shaft * shaky), hookLength(rng, shaft));
  },
};

/** 先画线、再补头。返回 ``{shaft, head: [一笔或两笔]}``，``how`` 是 vee、barbs、triangle。 */
export function twoStrokes(rng, how, shaky = 0.025) {
  const shaft = rng.between(60, 420);
  const [one, two] = barbs(rng, shaft);
  const r = tilt(rng);
  const at = rng.next() < 0.5 ? [500, 400] : [300, 300];
  const size = Math.hypot(one[0] - shaft, one[1]);
  // 头离线端差一点：顺着线多一点，往旁边少一点
  const miss = () => [rng.between(-0.2, 0.25) * size, rng.between(-0.15, 0.15) * size];
  const place = (points, [dx, dy]) => turned(points.map(([x, y]) => [x + dx, y + dy]), r, at);
  const tip = [shaft, 0];
  const line = turned([[0, 0], tip], r, at);
  const pen = (points, off = miss()) => {
    const list = rng.next() < 0.5 ? points : [...points].reverse();
    return draw(rng, place(list, off), size * shaky * 2);
  };
  const head = {
    vee: () => [pen([one, tip, two])],
    barbs: () => [pen([one, tip]), pen([two, tip])],
    triangle: () => {
      const small = Math.min(1, (shaft * 0.26) / size); // 小三角比两撇画得小
      const [p, q] = [one, two].map(([x, y]) => [shaft + (x - shaft) * small, y * small]);
      return [pen([p, tip, q, p])];
    },
  }[how]();
  return { shaft: { a: line[0], b: line[1] }, head };
}

// ------------------------------------------------------------- 不该认的

/** 字母、数字、汉字的一笔，高约 1。曲线用几个点带过，写的时候再平滑。 */
const arc = (cx, cy, rx, ry, from, to, n = 12) =>
  Array.from({ length: n + 1 }, (_, i) => {
    const t = ((from + ((to - from) * i) / n) * Math.PI) / 180;
    return [cx + rx * Math.cos(t), cy + ry * Math.sin(t)];
  });

export const LETTERS = {
  a: [...arc(0.3, 0.7, 0.28, 0.28, -20, -340), [0.58, 0.45], [0.58, 0.95], [0.68, 1]],
  b: [[0, 0], [0, 1], ...arc(0.27, 0.72, 0.27, 0.28, 180, 530)],
  c: arc(0.3, 0.7, 0.3, 0.3, -40, -320),
  d: [...arc(0.28, 0.7, 0.28, 0.3, -20, -350), [0.56, 0], [0.56, 1]],
  e: [[0.02, 0.7], [0.56, 0.68], ...arc(0.3, 0.7, 0.28, 0.3, 0, -310)],
  f: [...arc(0.4, 0.2, 0.2, 0.2, -20, -180, 6), [0.2, 1]],
  g: [...arc(0.28, 0.35, 0.28, 0.3, -20, -350), [0.56, 0.1], [0.56, 0.9], ...arc(0.3, 0.9, 0.26, 0.2, 0, 160, 6)],
  h: [[0, 0], [0, 1], [0, 0.65], ...arc(0.25, 0.7, 0.25, 0.25, 180, 360, 8), [0.5, 1]],
  j: [[0.4, 0], [0.4, 0.9], ...arc(0.2, 0.85, 0.2, 0.2, 0, 150, 6)],
  l: [[0, 0], [0, 0.9], [0.1, 1], [0.2, 0.95]],
  m: [[0, 1], [0, 0.45], ...arc(0.2, 0.65, 0.2, 0.22, 180, 360, 6), [0.4, 1], [0.4, 0.65], ...arc(0.6, 0.65, 0.2, 0.22, 180, 360, 6), [0.8, 1]],
  n: [[0, 1], [0, 0.45], ...arc(0.25, 0.7, 0.25, 0.25, 180, 360, 8), [0.5, 1]],
  o: arc(0.3, 0.7, 0.28, 0.3, -90, -450, 20),
  p: [[0, 1.4], [0, 0.45], ...arc(0.27, 0.7, 0.27, 0.28, 190, 530)],
  q: [...arc(0.28, 0.7, 0.28, 0.3, -20, -350), [0.56, 0.45], [0.56, 1.4], [0.7, 1.25]],
  r: [[0, 0.45], [0, 1], [0, 0.65], ...arc(0.25, 0.65, 0.25, 0.2, 200, 310, 6)],
  s: [...arc(0.25, 0.57, 0.24, 0.14, -30, -240, 8), ...arc(0.25, 0.85, 0.24, 0.15, -80, 150, 8)],
  u: [[0, 0.45], [0, 0.8], ...arc(0.25, 0.8, 0.25, 0.2, 180, 0, 8), [0.5, 0.45], [0.5, 1]],
  v: [[0, 0.45], [0.25, 1], [0.5, 0.45]],
  w: [[0, 0.45], [0.18, 1], [0.35, 0.5], [0.52, 1], [0.7, 0.45]],
  y: [[0, 0.45], [0.05, 0.75], [0.25, 0.9], [0.5, 0.75], [0.5, 0.45], [0.5, 1.2], ...arc(0.28, 1.2, 0.22, 0.2, 0, 150, 6)],
  z: [[0, 0.45], [0.5, 0.45], [0, 1], [0.5, 1]],
  L: [[0, 0], [0, 1], [0.5, 1]],
  M: [[0, 1], [0.05, 0], [0.4, 0.7], [0.75, 0], [0.8, 1]],
  N: [[0, 1], [0, 0], [0.6, 1], [0.6, 0]],
  O: arc(0.4, 0.5, 0.4, 0.5, -90, -450, 24),
  D: [[0, 0], [0, 1], ...arc(0, 0.5, 0.6, 0.5, 90, -90, 12)],
  S: [...arc(0.3, 0.25, 0.3, 0.25, -30, -270, 10), ...arc(0.3, 0.75, 0.3, 0.25, -90, 150, 10)],
  U: [[0, 0], [0, 0.7], ...arc(0.3, 0.7, 0.3, 0.3, 180, 0, 8), [0.6, 0]],
  0: arc(0.3, 0.5, 0.3, 0.5, -80, -440, 24),
  1: [[0, 0.25], [0.25, 0], [0.25, 1]],
  2: [...arc(0.3, 0.28, 0.28, 0.27, 190, 380, 10), [0, 1], [0.6, 1]],
  3: [...arc(0.25, 0.25, 0.25, 0.25, -140, 90, 8), ...arc(0.25, 0.75, 0.3, 0.27, -90, 140, 10)],
  4: [[0.35, 0], [0, 0.65], [0.6, 0.65]],
  5: [[0.5, 0], [0.05, 0], [0, 0.45], ...arc(0.27, 0.68, 0.28, 0.32, -130, 140, 12)],
  6: [[0.45, 0], [0.12, 0.45], ...arc(0.28, 0.72, 0.27, 0.27, 200, -180, 16)],
  7: [[0, 0], [0.55, 0], [0.2, 1]],
  8: [...arc(0.27, 0.25, 0.23, 0.25, -60, -270, 10), ...arc(0.27, 0.75, 0.28, 0.25, -90, 270, 16), ...arc(0.27, 0.25, 0.23, 0.25, 90, -50, 8)],
  9: [...arc(0.27, 0.28, 0.26, 0.28, -10, -350, 14), [0.53, 0.1], [0.5, 1]],
};

/** 汉字的笔画，以及常见的连笔。每个汉字都是由这些拼成的。 */
export const HANZI = {
  点: [[0, 0], [0.18, 0.22]],
  横钩: [[0, 0.1], [0.9, 0.05], [0.75, 0.25]],
  竖钩: [[0, 0], [0, 0.95], [-0.18, 0.8]],
  弯钩: [[0, 0], [0.12, 0.45], [0.05, 0.95], [-0.15, 0.82]],
  斜钩: [[0, 0], [0.2, 0.55], [0.6, 0.95], [0.63, 0.7]],
  卧钩: [[0, 0.3], [0.25, 0.75], [0.7, 0.7], [0.65, 0.45]],
  竖提: [[0, 0], [0, 0.95], [0.3, 0.75]],
  横折: [[0, 0.05], [0.7, 0], [0.7, 0.9]],
  横折钩: [[0, 0.05], [0.7, 0], [0.66, 0.95], [0.48, 0.82]],
  横撇: [[0, 0.05], [0.6, 0], [0.05, 0.9]],
  横折提: [[0, 0.3], [0.25, 0.28], [0.25, 0.95], [0.5, 0.75]],
  竖折: [[0, 0], [0, 0.8], [0.8, 0.8]],
  竖弯钩: [[0, 0], [0, 0.7], [0.15, 0.9], [0.7, 0.9], [0.72, 0.65]],
  撇折: [[0.35, 0], [0, 0.55], [0.6, 0.5]],
  撇点: [[0.35, 0], [0.05, 0.45], [0.6, 0.9]],
  横折弯钩: [[0, 0.05], [0.5, 0], [0.42, 0.7], [0.55, 0.9], [0.95, 0.88], [0.97, 0.65]],
  横折折撇: [[0, 0.05], [0.5, 0], [0.2, 0.4], [0.55, 0.4], [0, 1]],
  竖折折钩: [[0.1, 0], [0, 0.4], [0.7, 0.36], [0.6, 0.95], [0.4, 0.82]],
  捺: [[0, 0], [0.35, 0.55], [0.7, 0.8], [0.95, 0.82]],
  之: [[0.1, 0.25], [0.7, 0.2], [0.15, 0.7], [0.4, 0.8], [0.95, 0.95]],
  了: [[0, 0.05], [0.6, 0], [0.3, 0.3], [0.32, 0.95], [0.12, 0.82]],
  乙: [[0, 0.05], [0.6, 0], [0.05, 0.8], [0.25, 0.95], [0.8, 0.9], [0.82, 0.65]],
  口: [[0, 0], [0.05, 0.75], [0.02, 0.05], [0.8, 0], [0.75, 0.75], [0.05, 0.75]],
  弓: [[0, 0.05], [0.55, 0], [0.5, 0.3], [0.05, 0.32], [0, 0.6], [0.6, 0.55], [0.5, 0.98], [0.32, 0.88]],
};

const smooth = (points) => {
  // 相邻两点的中点连成二次曲线：写出来的字转弯是圆的
  if (points.length < 3) return points;
  const out = [points[0]];
  let from = points[0];
  for (let i = 1; i + 1 < points.length; i++) {
    const c = points[i];
    const near = (q, f) => [c[0] + (q[0] - c[0]) * f, c[1] + (q[1] - c[1]) * f];
    const [a, b] = [near(from, 0.35), near(points[i + 1], 0.35)];
    out.push(a, near(from, 0.1), near(points[i + 1], 0.1), b);
    from = b;
  }
  return [...out, points[points.length - 1]];
};

/** 写一个字母、数字或汉字的一笔，高 ``height`` 像素。 */
export function glyph(rng, points, height, shaky = 0.03) {
  const [wide, tall] = [rng.between(0.8, 1.2), rng.between(0.85, 1.15)];
  const slant = rng.between(-0.05, 0.25);
  const at = smooth(points).map(([x, y]) => [300 + height * (x * wide - y * slant), 300 + height * y * tall]);
  return draw(rng, at, height * shaky);
}

/** 波浪线、潦草的圈，和别的随手画的。 */
export const DOODLES = {
  // 一笔写的 x、划掉用的叉：两条对角线，中间沿着一边折回去，方向随便。比例参照公开的真人笔画：高是宽的一倍多，
  // 第一笔的起头短一截
  一笔的叉(rng) {
    const w = rng.between(60, 230);
    const h = w * rng.between(1.05, 1.6);
    const near = () => rng.between(0, 0.1);
    const path = [[near(), rng.between(0.08, 0.28)], [1 - near(), 1 - near()], [1 - near(), 0], [near(), 1 - near()]].map(([x, y]) => [x * w, y * h]);
    const flip = rng.pick([([x, y]) => [x, y], ([x, y]) => [-x, y], ([x, y]) => [y, x], ([x, y]) => [y, -x]]);
    return draw(rng, turned(path.map(flip), rng.between(-0.2, 0.2)), w * 0.03);
  },
  // 圈了一段字，留了口子：还不到一圈的八成
  开口的圈(rng) {
    const a = rng.between(50, 200);
    const b = a * rng.between(0.35, 0.9);
    const from = rng.between(0, 7);
    const span = rng.sign() * rng.between(0.5, 0.78) * 2 * Math.PI;
    const path = Array.from({ length: 80 }, (_, i) => [a * Math.cos(from + (span * i) / 79), b * Math.sin(from + (span * i) / 79)]);
    return draw(rng, turned(path, rng.between(-0.2, 0.2)), a * 0.06);
  },
  波浪线(rng) {
    const length = rng.between(100, 500);
    const humps = rng.between(5, 14);
    const height = Math.max(7, (length / humps) * rng.between(0.12, 0.6));
    const path = Array.from({ length: 200 }, (_, i) => [(length * i) / 199, height * Math.sin((Math.PI * humps * i) / 199)]);
    return draw(rng, turned(path, tilt(rng)), 2);
  },
  // 圈一段字：一边扁一边鼓，首尾错开
  潦草的圈(rng) {
    const a = rng.between(45, 180);
    const b = a * rng.between(0.35, 0.9);
    const bumps = [2, 3, 4].map((f) => ({ f, at: rng.between(0, 7), size: rng.between(0.12, 0.2) }));
    const from = rng.between(0, 7);
    const drift = rng.between(0.1, 0.35) * rng.sign();
    const path = Array.from({ length: 90 }, (_, i) => {
      const t = i / 82;
      const angle = from + t * 2 * Math.PI;
      const r = 1 + drift * t + bumps.reduce((sum, w) => sum + w.size * Math.sin(w.f * angle + w.at), 0);
      return [a * r * Math.cos(angle), b * r * Math.sin(angle)];
    });
    return draw(rng, turned(path, rng.between(-0.3, 0.3)), 3);
  },
  涂了两圈(rng) {
    const r = rng.between(30, 90);
    const path = Array.from({ length: 150 }, (_, i) => {
      const t = (i / 149) * rng.between(1.8, 1.9) * 2 * Math.PI;
      return [r * (1 - i / 700) * Math.cos(t) + i / 6, r * 0.7 * Math.sin(t)];
    });
    return draw(rng, turned(path, 0), 3);
  },
  弧线(rng) {
    const r = rng.between(50, 200);
    return draw(rng, turned(arc(0, 0, r, r, 0, rng.between(100, 260), 30), tilt(rng)), r * 0.03);
  },
  大括号(rng) {
    const h = rng.between(80, 260);
    const w = h * rng.between(0.1, 0.18);
    const path = smooth([[w, 0], [w * 0.5, h * 0.06], [w * 0.5, h * 0.42], [0, h * 0.5], [w * 0.5, h * 0.58], [w * 0.5, h * 0.94], [w, h]]);
    return draw(rng, turned(path, 0), 2);
  },
  对勾(rng) {
    const s = rng.between(40, 140);
    return draw(rng, turned([[0, 0], [s * rng.between(0.25, 0.4), s * rng.between(0.35, 0.5)], [s, -s * rng.between(0.5, 0.8)]], 0), s * 0.03);
  },
  折线(rng) {
    const s = rng.between(50, 160);
    return draw(rng, turned([[0, 0], [s, rng.between(-10, 10)], [s + rng.between(-10, 10), s * rng.between(0.6, 1.2)]], tilt(rng)), s * 0.03);
  },
  来回涂(rng) {
    const w = rng.between(60, 160);
    const n = 9;
    return draw(rng, turned(Array.from({ length: n }, (_, i) => [i % 2 ? w : 0, i * rng.between(5, 8)]), tilt(rng)), 3);
  },
  螺旋(rng) {
    const r = rng.between(40, 120);
    const turns = rng.between(2, 3.5);
    const path = Array.from({ length: 160 }, (_, i) => {
      const t = i / 159;
      return [r * t * Math.cos(turns * 2 * Math.PI * t), r * t * Math.sin(turns * 2 * Math.PI * t)];
    });
    return draw(rng, turned(path, 0), 2);
  },
};
