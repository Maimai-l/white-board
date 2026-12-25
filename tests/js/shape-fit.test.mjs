// 形状识别的几何（shape-fit.js）：造几千笔带抖动的笔画，看认对多少、误认多少；认出来以后画得对不对。
//
// 笔画都是 shape-samples.mjs 造的，没有真实笔迹。用户看得到的行为在 tests/e2e/test_shape_kinds.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import { drag, joinArrow, keepInside, outline, recognize } from "../../packages/inksync/inksync/web/shape-fit.js";
import { DOODLES, FLAWS, HANZI, LETTERS, SHAPES, draw, glyph, random, twoStrokes } from "./shape-samples.mjs";

const kind = (points) => recognize(points, { width: 3 })?.type ?? "none";

/** 写 ``n`` 遍，按认成了什么分别数。 */
function tally(n, make) {
  const counts = {};
  for (let i = 0; i < n; i++) {
    const got = make();
    counts[got] = (counts[got] ?? 0) + 1;
  }
  return counts;
}

const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);

/* ---------------------------------------------------------- 认对的比例 */

// 目标是十次至少九次一次就成（037「怎样算做好」）。shaky 是手画歪了多少，占图形大小的比例
for (const [shaky, least] of [[0.02, 0.96], [0.035, 0.96], [0.05, 0.95]]) {
  for (const name of Object.keys(SHAPES)) {
    test(`${name} drawn ${Math.round(shaky * 1000) / 10}% off is recognized`, (t) => {
      const rng = random(7);
      const n = 400;
      const counts = tally(n, () => kind(SHAPES[name](rng, shaky)));
      t.diagnostic(`${name} ${shaky}: ${JSON.stringify(counts)}`);
      assert.ok((counts[name] ?? 0) >= n * least, JSON.stringify(counts));
    });
  }
}

for (const how of ["vee", "barbs", "triangle"]) {
  test(`a line and a ${how} head join into an arrow`, (t) => {
    const rng = random(9);
    const n = 400;
    const counts = tally(n, () => {
      const { shaft, head } = twoStrokes(rng, how);
      const joined = head.map((stroke) => joinArrow(shaft, stroke, { width: 3, straight: true }));
      if (joined.some((arrow) => !arrow)) return "none";
      if (how === "barbs") return joined[0].half === -joined[1].half ? "arrow" : "one side";
      const [arrow] = joined;
      if (arrow.half) return "one side";
      // 尖在画了头的那一端
      return dist(arrow.b, shaft.b) < 1 ? "arrow" : "wrong end";
    });
    t.diagnostic(`${how}: ${JSON.stringify(counts)}`);
    assert.ok(counts.arrow >= n * 0.96, JSON.stringify(counts));
  });
}

// 真的用手画，头尾常带钩、重叠一段、交叉以后冲过头：剪掉再认
for (const [name, ways] of Object.entries(FLAWS)) {
  for (const [flaw, stroke] of Object.entries(ways)) {
    test(`${name}, ${flaw}: recognized all the same`, (t) => {
      for (const shaky of [0.02, 0.035]) {
        const rng = random(21);
        const n = 400;
        const counts = tally(n, () => kind(stroke(rng, shaky)));
        t.diagnostic(`${name} ${flaw} ${shaky}: ${JSON.stringify(counts)}`);
        assert.ok(counts[name] >= n * 0.94, JSON.stringify(counts));
      }
    });
  }
}

test("a hook that is trimmed is gone from the line, the rest stays where it was", () => {
  const line = recognize([[40, 4], [20, 2], [0, 0], [100, -6], [200, -8], [300, -6], [400, 0]]);
  assert.deepEqual([line.type, line.a], ["line", [0, 0]]);
  assert.ok(dist(line.b, [400, 0]) < 1);
});

test("barbs, check marks and the strokes of 1 and 7 are not hooks", () => {
  const path = (corners) => draw(random(1), corners, 1);
  const shapes = {
    "线带一侧倒钩": [[[0, 0], [300, 0], [270, -18]], "arrow"],
    "对勾": [[[0, 0], [40, 50], [160, -120]], "none"],
    "大的数字 1": [[[0, 0], [40, -40], [40, 160]], "none"],
    "大的数字 7": [[[0, 0], [100, 0], [50, 180]], "none"],
    "长钩": [[[90, 5], [0, 0], [300, 0]], "none"],
  };
  for (const [name, [corners, want]] of Object.entries(shapes)) {
    assert.equal(kind(path(corners.map(([x, y]) => [x + 300, y + 300]))), want, name);
  }
});

/* ------------------------------------------------------------- 误认的比例 */

// 直线不算：一横一竖停住本来就该变直
const wrong = (counts, n) => (n - (counts.none ?? 0) - (counts.line ?? 0)) / n;

for (const [name, strokes] of [["letters and digits", LETTERS], ["Chinese strokes", HANZI]]) {
  test(`${name} at writing size never turn into a shape`, (t) => {
    const rng = random(3);
    const list = Object.values(strokes);
    for (const height of [24, 32, 40, 48]) {
      const n = list.length * 40;
      let i = 0;
      const counts = tally(n, () => kind(glyph(rng, list[i++ % list.length], height)));
      t.diagnostic(`${name} ${height} px, ${n} strokes: ${JSON.stringify(counts)}`);
      assert.equal(wrong(counts, n), 0, `${height} px: ${JSON.stringify(counts)}`);
    }
  });
}

test("large letters turn into a shape only when they are one, like 0 and O", (t) => {
  const rng = random(3);
  const round = new Set(["0", "O", "o"]); // 写得很大的 0 就是一个椭圆，分不出来
  for (const height of [56, 70]) {
    const list = [...Object.entries(LETTERS), ...Object.entries(HANZI)].filter(([name]) => !round.has(name));
    const n = list.length * 40;
    let i = 0;
    const counts = tally(n, () => kind(glyph(rng, list[i++ % list.length][1], height)));
    t.diagnostic(`large ${height} px, ${n} strokes: ${JSON.stringify(counts)}`);
    assert.ok(wrong(counts, n) <= 0.01, `${height} px: ${JSON.stringify(counts)}`);
  }
});

test("a big letter with a tail is not trimmed into a circle", (t) => {
  // σ 从右上往左画一圈回到头顶；a 画完一圈再往下带一笔
  const letters = {
    a: LETTERS.a,
    9: LETTERS[9],
    Q: [...Array.from({ length: 25 }, (_, i) => [0.4 + 0.4 * Math.cos(-1.5 - i * 0.27), 0.5 + 0.5 * Math.sin(-1.5 - i * 0.27)]), [0.5, 0.7], [0.9, 1.1]],
    σ: [[0.8, 0], [0.3, 0], [0, 0.4], [0.2, 0.9], [0.5, 0.9], [0.7, 0.5], [0.4, 0]],
  };
  for (const [name, path] of Object.entries(letters)) {
    const rng = random(9);
    const n = 400;
    let i = 0;
    const counts = tally(n, () => kind(glyph(rng, path, [120, 130, 150, 180][i++ % 4])));
    t.diagnostic(`${name}: ${JSON.stringify(counts)}`);
    assert.ok((counts.ellipse ?? 0) <= n * 0.02, `${name}: ${JSON.stringify(counts)}`);
  }
});

for (const name of Object.keys(DOODLES)) {
  test(`${name}: left as drawn`, (t) => {
    const rng = random(5);
    const n = 400;
    const counts = tally(n, () => kind(DOODLES[name](rng)));
    t.diagnostic(`${name}: ${JSON.stringify(counts)}`);
    const most = { 潦草的圈: 0.05, 大括号: 0 }[name] ?? 0;
    assert.ok(wrong(counts, n) <= most, JSON.stringify(counts));
    // 大括号有一成很扁，和手画得歪一点的长线分不开
    if (name !== "大括号") assert.equal(counts.line ?? 0, 0, "拉直了");
  });
}

// 下面几条是拿公开的真人笔画量的时候发现的，照着造出来

const bowed = (p, q, k) => {
  // 从 p 到 q 往一边鼓出去 k 倍边长
  const list = [];
  for (let i = 0; i < 20; i++) {
    const f = i / 20;
    const out = 4 * k * f * (1 - f);
    list.push([p[0] + (q[0] - p[0]) * f + (q[1] - p[1]) * out, p[1] + (q[1] - p[1]) * f - (q[0] - p[0]) * out]);
  }
  return list;
};
const ringOf = (corners, k) => [...corners.flatMap((q, i) => bowed(q, corners[(i + 1) % corners.length], k)), corners[0]];

test("a triangle and a square whose sides bow out are still what they are", () => {
  const rng = random(4);
  const triangle = [[0.5, 0], [1, 0.9], [0, 0.9]];
  const square = [[0, 0], [1, 0], [1, 0.9], [0, 0.9]];
  for (const size of [80, 160, 320]) {
    for (const [want, corners, k] of [["triangle", triangle, 0.04], ["triangle", triangle, 0.06], ["rect", square, 0.04]]) {
      const ring = ringOf(corners, k).map(([x, y]) => [200 + x * size, 200 + y * size]);
      const counts = tally(50, () => kind(draw(rng, ring, 1)));
      assert.ok(counts[want] >= 45, `${want}, ${size} px, ${k}: ${JSON.stringify(counts)}`);
    }
  }
});

test("a flat diamond is not a rectangle", () => {
  const rng = random(6);
  const counts = tally(200, () => {
    const w = rng.between(120, 320);
    const h = w * rng.between(0.18, 0.4);
    return kind(draw(rng, [[0, h / 2], [w / 2, 0], [w, h / 2], [w / 2, h], [0, h / 2]].map(([x, y]) => [100 + x, 200 + y]), 2));
  });
  assert.equal(counts.rect ?? 0, 0, JSON.stringify(counts));
});

test("a loop around some words becomes an ellipse or stays, never a polygon", (t) => {
  const rng = random(8);
  const loop = (span) => {
    const a = rng.between(60, 220);
    const b = a * rng.between(0.25, 0.9);
    const bumps = [2, 3, 4].map((f) => ({ f, at: rng.between(0, 7), size: rng.between(0.02, 0.06) }));
    const [from, way, drift] = [rng.between(0, 7), rng.sign(), rng.between(-0.12, 0.12)];
    const path = Array.from({ length: 100 }, (_, k) => {
      const part = (k / 99) * span;
      const angle = from + way * part * 2 * Math.PI;
      const r = 1 + drift * part + bumps.reduce((sum, w) => sum + w.size * Math.sin(w.f * angle + w.at), 0);
      return [300 + a * r * Math.cos(angle), 300 + b * r * Math.sin(angle)];
    });
    return draw(rng, path, 2);
  };
  // 口子留得大的不动；首尾接上了的、搭过一截的，停住就是要一个圆
  for (const [span, closed] of [[0.67, 0], [0.8, 0.05], [1, 1], [1.1, 1], [1.2, 1]]) {
    const counts = tally(200, () => kind(loop(span)));
    t.diagnostic(`${span}: ${JSON.stringify(counts)}`);
    const { ellipse = 0, none = 0, ...rest } = counts;
    assert.deepEqual(rest, {}, `${span}`);
    assert.ok(closed === 1 ? ellipse >= 180 : ellipse <= 200 * closed, `${span}: ${ellipse} ellipses, ${none} left`);
  }
});

test("an arrow whose shaft stops at the bottom of its head is an arrow", (t) => {
  // 杆子画到箭头的底边，拐到一侧的角、到尖、到另一侧，收回底边
  const rng = random(10);
  const counts = tally(200, () => {
    const shaft = rng.between(90, 300);
    const size = Math.min(60, shaft * rng.between(0.15, 0.35));
    const [w, side] = [size * rng.between(0.45, 0.7), rng.sign()];
    const path = [[0, 0], [shaft, 0], [shaft - 2, w * side], [shaft + size, 0], [shaft, -w * side], [shaft, 0]];
    const r = rng.between(-3, 3);
    const at = path.map(([x, y]) => [400 + x * Math.cos(r) - y * Math.sin(r), 400 + x * Math.sin(r) + y * Math.cos(r)]);
    const points = draw(rng, at, shaft * 0.02);
    const found = recognize(points, { width: 3 });
    return found?.type === "arrow" && dist(found.b, at[3]) < size * 0.3 ? "arrow" : (found?.type ?? "none");
  });
  t.diagnostic(JSON.stringify(counts));
  assert.ok(counts.arrow >= 180, JSON.stringify(counts));
});

// 两撇画到同一侧去了：折出去一撇，几乎沿原路折回来。停在尖上，或者冲过尖再甩出去一截
for (const [how, opens, past] of [["stops at the tip", [0.26, 0.4], [-0.1, 0.1]], ["swings past the tip", [0.32, 0.8], [0.7, 1.3]]]) {
  test(`an arrow whose barbs lie on one side is an arrow when the pen ${how}`, (t) => {
    const rng = random(13);
    const n = 200;
    const counts = tally(n, () => {
      const shaft = rng.between(130, 420);
      const long = shaft * rng.between(0.14, 0.32);
      const side = rng.sign();
      const [out, back] = [rng.between(...opens), rng.between(-0.08, 0.08)];
      const at = (far, open) => [shaft - far * Math.cos(open), far * side * Math.sin(open)];
      const path = [[0, 0], [shaft, 0], at(long, out), at(-long * rng.between(...past), out + back)];
      const r = rng.between(-3, 3);
      const placed = path.map(([x, y]) => [400 + x * Math.cos(r) - y * Math.sin(r), 400 + x * Math.sin(r) + y * Math.cos(r)]);
      const found = recognize(draw(rng, placed, shaft * 0.01), { width: 3 });
      return found?.type === "arrow" && !found.half && dist(found.b, placed[1]) < long * 0.4 ? "arrow" : (found?.type ?? "none");
    });
    t.diagnostic(JSON.stringify(counts));
    assert.ok(counts.arrow >= n * 0.9, JSON.stringify(counts));
  });
}

test("the tail a pen leaves at the end of a letter's stroke is not a barb", () => {
  // x、K、L 的一斜，收笔往回带一个小钩：写字的大小里不能变成箭头
  const rng = random(11);
  const counts = tally(400, () => {
    const long = rng.between(95, 145);
    const r = rng.between(0.9, 2.2);
    const [x, y] = [long * Math.cos(r), long * Math.sin(r)];
    const back = r + Math.PI + rng.sign() * rng.between(0.35, 1.1);
    const tail = long * rng.between(0.16, 0.3);
    return kind(draw(rng, [[300, 300], [300 + x, 300 + y], [300 + x + tail * Math.cos(back), 300 + y + tail * Math.sin(back)]], 2));
  });
  assert.equal(counts.arrow ?? 0, 0, JSON.stringify(counts));
});

test("a letter written next to a line does not make it an arrow", (t) => {
  const rng = random(12);
  const letters = Object.values(LETTERS);
  const n = 4000;
  // 在线中间写，或者在线的一端旁边写。只画一撇的要停住才算，不在这里数
  for (const [where, most] of [["middle", 0.004], ["end", 0.008]]) {
    let i = 0;
    const counts = tally(n, () => {
      const length = rng.between(60, 500);
      const r = rng.pick([0, 0, Math.PI / 2, rng.between(-3, 3)]);
      const at = (f) => [400 + length * f * Math.cos(r), 400 + length * f * Math.sin(r)];
      const height = rng.between(18, 45);
      const written = glyph(rng, letters[i++ % letters.length], height);
      const [cx, cy] = where === "middle" ? at(rng.between(0.2, 0.8)) : at(1);
      const off = where === "middle" ? 15 : 40;
      const xs = written.map((q) => q[0]);
      const ys = written.map((q) => q[1]);
      const dx = cx + rng.between(-off, off) - (Math.min(...xs) + Math.max(...xs)) / 2;
      const dy = cy + rng.between(-off, off) - (Math.min(...ys) + Math.max(...ys)) / 2;
      const moved = written.map(([x, y]) => [x + dx, y + dy]);
      const arrow = joinArrow({ a: at(0), b: at(1) }, moved, { width: 3, straight: true });
      return arrow && !arrow.half ? "arrow" : "none";
    });
    t.diagnostic(`next to a line, ${where}: ${JSON.stringify(counts)}`);
    assert.ok((counts.arrow ?? 0) <= n * most, `${where}: ${JSON.stringify(counts)}`);
  }
});

test("a v on the middle of a line and a bar across its end are not arrow heads", () => {
  const line = { a: [100, 300], b: [400, 300] };
  const steps = (path) => draw(random(1), path, 0.5);
  const heads = [
    steps([[240, 285], [250, 312], [260, 285]]), // 中间的字母 v
    steps([[400, 270], [400, 330]]), // 一端的竖线
    steps([[400, 300], [400, 360]]), // 往下拐的竖线
    steps([[400, 300], [470, 300]]), // 接着往前画
  ];
  for (const head of heads) assert.equal(joinArrow(line, head, { width: 3, straight: true }), null);
  assert.ok(joinArrow(line, steps([[380, 285], [400, 300], [380, 315]]), { width: 3, straight: true }));
});

/* --------------------------------------------------------- 摆正、拖动、画法 */

const jitter = (path) => draw(random(2), path, 2);

test("shapes that are nearly upright are set upright", () => {
  const line = recognize(jitter([[100, 100], [400, 106]]));
  assert.equal(line.a[1], line.b[1]);
  const tilted = recognize(jitter([[100, 100], [400, 150]]));
  assert.ok(Math.abs(tilted.b[1] - tilted.a[1] - 50) < 8);
  const square = recognize(jitter([[100, 100], [300, 108], [292, 304], [94, 298], [100, 100]]));
  assert.equal(square.type, "rect");
  assert.equal(Math.abs(square.r % (Math.PI / 2)), 0);
  assert.equal(square.w, square.h);
  const ring = Array.from({ length: 60 }, (_, i) => [300 + 100 * Math.cos(i / 9.4), 300 + 93 * Math.sin(i / 9.4)]);
  const circle = recognize(jitter(ring));
  assert.equal(circle.type, "ellipse");
  assert.equal(circle.a, circle.b);
  const triangle = recognize(jitter([[200, 100], [320, 296], [80, 304], [200, 100]]));
  assert.equal(triangle.type, "triangle");
  assert.ok(triangle.pts.some((p, i) => p[1] === triangle.pts[(i + 1) % 3][1]), "底边没有放平");
});

test("dragging moves the end of a line and scales the rest around the center", () => {
  const arrow = { type: "arrow", a: [0, 0], b: [100, 0], head: 20 };
  assert.deepEqual(drag(arrow, [101, 2], [101, 82]).b, [100, 80]);
  assert.deepEqual(drag(arrow, [101, 2], [151, 4]).b, [Math.hypot(150, 2), 0]); // 接近水平还是摆正
  const rect = { type: "rect", x: 50, y: 50, w: 80, h: 40, r: 0 };
  assert.deepEqual(drag(rect, [90, 50], [130, 50]), { ...rect, w: 160, h: 80 });
  const triangle = { type: "triangle", pts: [[0, 0], [60, 0], [30, 60]] };
  assert.deepEqual(drag(triangle, [60, 20], [90, 20]).pts, [[-30, -20], [90, -20], [30, 100]]);
});

test("a shape at the edge of the paper is moved inside, never squeezed out of shape", () => {
  const limits = { x0: 0, x1: 200, y0: 0, y1: Infinity };
  assert.deepEqual(keepInside({ type: "rect", x: 20, y: 60, w: 80, h: 40, r: 0 }, limits).x, 40);
  const wide = keepInside({ type: "ellipse", x: 100, y: 100, a: 200, b: 100, r: 0 }, limits);
  assert.ok(Math.abs(wide.a - 100) < 1 && Math.abs(wide.b - 50) < 1);
  assert.deepEqual(keepInside({ type: "line", a: [20, 5], b: [260, 5] }, limits).b, [200, 5]);
});

test("the outline closes exactly and marks its corners", () => {
  const shapes = [
    { type: "rect", x: 100, y: 100, w: 120, h: 70, r: 0.3 },
    { type: "ellipse", x: 100, y: 100, a: 90, b: 40, r: 0.4 },
    { type: "triangle", pts: [[0, 0], [90, 0], [40, 70]] },
  ];
  for (const shape of shapes) {
    const points = outline(shape);
    assert.deepEqual(points[0], points[points.length - 1]);
    const corners = points.filter((p, i) => i > 1 && dist(p, points[i - 1]) === 0 && dist(p, points[i - 2]) === 0);
    assert.equal(corners.length, shape.type === "triangle" ? 2 : 3);
    // 橡皮按点切断：边上的点不能隔太远
    points.slice(1).forEach((p, i) => assert.ok(dist(p, points[i]) <= 24, shape.type));
  }
  const ring = outline(shapes[1]);
  for (const [x, y] of ring) {
    const [u, v] = [(x - 100) * Math.cos(0.4) + (y - 100) * Math.sin(0.4), (y - 100) * Math.cos(0.4) - (x - 100) * Math.sin(0.4)];
    assert.ok(Math.abs(Math.hypot(u / 90, v / 40) - 1) < 0.01, "点不在椭圆上");
  }
});

test("the arrow head grows with the pen", () => {
  const points = jitter([[100, 300], [400, 300], [376, 284], [400, 300], [376, 316]]);
  const thin = recognize(points, { width: 1.5 });
  const wide = recognize(points, { width: 40 });
  assert.equal(thin.type, "arrow");
  assert.ok(wide.head > 80 && wide.head > thin.head * 2);
});

/* ------------------------------------------------------------------ 多久 */

test("judging a stroke of thousands of points takes a few milliseconds", (t) => {
  const rng = random(8);
  const long = {
    rect: draw(rng, [[0, 0], [900, 0], [900, 600], [0, 600], [0, 0]], 6),
    wave: DOODLES.波浪线(rng),
    scribble: draw(rng, Array.from({ length: 60 }, (_, i) => [i % 2 ? 300 : 0, i * 6]), 3),
  };
  for (const [name, points] of Object.entries(long)) {
    // 按着慢慢画：点补到 3000 个
    const dense = Array.from({ length: 3000 }, (_, i) => points[Math.floor((i * points.length) / 3000)]);
    recognize(dense);
    const times = Array.from({ length: 20 }, () => {
      const start = performance.now();
      recognize(dense, { width: 3 });
      return performance.now() - start;
    }).sort((a, b) => a - b);
    t.diagnostic(`${name}, 3000 points: median ${times[10].toFixed(2)} ms, worst ${times[19].toFixed(2)} ms`);
    // 平常不到 2 毫秒；留得很宽，只拦数量级的退步
    assert.ok(times[10] < 30, `${name}: ${times[10]} ms`);
  }
});
