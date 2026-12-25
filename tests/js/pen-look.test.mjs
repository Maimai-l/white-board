// 钢笔的样子：两头收尖、以前写的笔画怎么认、正在写的笔画怎么一点点接着算。不开浏览器。

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  PEN_TIP,
  clearStrokeCache,
  eraseKind,
  inkBox,
  keepLook,
  startGrowing,
  stopGrowing,
  strokeHit,
  strokeOutline,
  strokeRadius,
  strokeTip,
} from "../../packages/inksync/inksync/web/stroke.js";

const FORCE = 0.35;
/** 横着的一笔，每 ``step`` 一个点。``force``：第几个点多重。 */
function line(count, step = 4, force = () => FORCE, fields = {}) {
  const p = [];
  for (let i = 0; i < count; i++) p.push(i * step, 0, force(i));
  return { id: "s", tool: "pen", color: "#000000", w: 10, p, tip: PEN_TIP, ...fields };
}

/** 横着的一笔在 ``x`` 处有多粗：轮廓在那里最高和最低差多少。 */
function thickness(stroke, x) {
  const pts = strokeOutline(stroke);
  const ys = pts.flatMap(([ax, ay], i) => {
    const [bx, by] = pts[(i + 1) % pts.length];
    return ax <= x === bx <= x ? [] : [ay + ((x - ax) / (bx - ax)) * (by - ay)];
  });
  return Math.max(...ys) - Math.min(...ys);
}

const wobble = (i) => 0.3 + 0.1 * Math.sin(i / 3);

test("起笔、收笔收尖，中间不动", () => {
  const stroke = line(40);
  const middle = thickness(stroke, 78);
  assert.ok(Math.abs(middle - 10 * (0.55 + 1.1 * FORCE)) < 0.01, String(middle));
  // 线宽 10：起笔收到 0.6 倍，收笔 0.65 倍，收笔那一段长一些
  assert.ok(Math.abs(thickness(stroke, 0.1) - 6) < 0.3, String(thickness(stroke, 0.1)));
  assert.ok(Math.abs(thickness(stroke, 155.9) - 6.5) < 0.3, String(thickness(stroke, 155.9)));
  assert.ok(thickness(stroke, 156 - 12) < thickness(stroke, 12) - 0.1);
  assert.ok(Math.abs(thickness(stroke, 20) - middle) < 0.01);
  assert.ok(Math.abs(thickness(stroke, 130) - middle) < 0.01);
});

test("用力轻、已经够细的两头不再收，不会成针尖", () => {
  const light = line(40, 4, () => 0.02);
  for (const x of [0.2, 78, 155.8]) assert.ok(Math.abs(thickness(light, x) - 10 * (0.55 + 1.1 * 0.02)) < 0.06, String(x));
});

test("切出来的断口不收尖", () => {
  for (const [cut, x] of [
    [1, 1],
    [2, 155],
  ]) {
    assert.ok(Math.abs(thickness(line(40, 4, undefined, { cut }), x) - thickness(line(40), 78)) < 0.01, String(cut));
  }
});

test("点一个点、很短的一笔不变小", () => {
  const box = (stroke) => {
    const ys = strokeOutline(stroke).map(([, y]) => y);
    return Math.max(...ys) - Math.min(...ys);
  };
  assert.ok(box(line(1, 1, () => 0.05)) >= 8.4);
  assert.ok(box(line(3, 0.4, (i) => [0.05, 0.3, 0.02][i])) >= 8.4);
});

test("以前写的笔画没有记号，从点上认", () => {
  const old = (force, fields) => strokeTip(line(40, 4, force, { tip: undefined, ...fields }));
  assert.equal(old(wobble), PEN_TIP, "外壳写的");
  assert.equal(old((i) => 0.03 + 0.02 * Math.sin(i / 3)), PEN_TIP, "iPad Safari 写的，读数小，也是笔写的");
  assert.equal(old((i) => (i ? wobble(i) : 1)), 0, "鼠标和手指写的，开头是整粗");
  assert.equal(old(() => 0.3), 0, "力度处处一样：形状识别画的，或者笔不带压感");
  assert.equal(old(wobble, { cut: 1 }), 0, "开头断过，看不出是哪种");
  assert.equal(old(wobble, { cut: 2 }), PEN_TIP, "断的是收笔那头，看得出来");
  assert.equal(old(wobble, { tool: "marker" }), 0, "马克笔等粗");
  assert.equal(strokeTip(line(40, 4, () => 0.01)), PEN_TIP, "带着记号的不用认");
});

test("以前用鼠标写的笔画粗细没有变", () => {
  // 旧曲线：压感先按膝点展开，再算粗细
  const before = (p) => 10 * (0.2 + 0.8 * ((p * 1.05) / (p + 0.05)) ** 1.2);
  const mouse = line(40, 4, (i) => (i ? 0.2 : 1), { tip: undefined });
  assert.ok(Math.abs(thickness(mouse, 78) - before(0.2)) < 0.01);
});

test("正在写的笔画接着上次的算，和从头算的一模一样", () => {
  const point = (i) => [3 * i + 9 * Math.sin(i / 5), 40 * Math.sin(i / 9), wobble(i)];
  const live = startGrowing(line(0));
  const fresh = (stroke) => strokeOutline(stopGrowing({ ...line(0), p: [...stroke.p] }));
  const open = (stroke) => strokeOutline(startGrowing({ ...line(0), p: [...stroke.p] }));
  for (let i = 0; i < 400; i++) {
    live.p.push(...point(i));
    clearStrokeCache(live, i);
    if (i % 7 === 3 && i > 20) {
      // 外壳后到的力度：改几个点以前的
      live.p[(i - 9) * 3 + 2] *= 0.9;
      clearStrokeCache(live, i - 9);
    }
    if (i % 3 === 0) assert.deepEqual(strokeOutline(live), open(live), `第 ${i} 个点`);
  }
  const before = strokeOutline(live);
  stopGrowing(live);
  const after = strokeOutline(live);
  assert.deepEqual(after, fresh(live), "抬笔以后");
  // 抬笔只动末尾收尖的那一段
  const end = live.p.at(-3);
  const settled = (pts) => pts.filter(([x]) => x < end - 45).length;
  assert.equal(settled(before), settled(after));
  assert.notDeepEqual(before, after);
});

test("读数突跳、掉到 0，粗细也只慢慢变", () => {
  const steady = thickness(line(40), 78);
  for (const wrong of [0, 1]) {
    const stroke = line(40, 1.5, (i) => (i === 20 ? wrong : FORCE));
    const widths = [];
    for (let x = 12; x < 40; x += 0.5) widths.push(thickness(stroke, x));
    for (let i = 4; i < widths.length; i++) {
      assert.ok(Math.abs(widths[i] - widths[i - 4]) < 0.1 * steady, `读数 ${wrong}：${widths[i - 4]} → ${widths[i]}`);
    }
  }
});

test("包围盒框得住整条轮廓", () => {
  for (const stroke of [line(1, 1, () => 0.01), line(3, 0.4), line(40, 9, () => 1), line(40, 9, wobble)]) {
    const box = inkBox(stroke);
    for (const [x, y] of strokeOutline(stroke)) {
      assert.ok(x >= box.x0 - box.r - 1e-9 && x <= box.x1 + box.r + 1e-9, `${x}`);
      assert.ok(y >= box.y0 - box.r - 1e-9 && y <= box.y1 + box.r + 1e-9, `${y}`);
    }
  }
});

test("还没有点的一笔，橡皮碰不到，也不报错", () => {
  for (const tool of ["pen", "marker", "highlighter"]) {
    const empty = () => ({ id: "s", tool, color: "#000000", w: 3, p: [] });
    assert.equal(strokeHit(empty(), 0, 0, 5), false, tool);
    assert.equal(eraseKind(empty(), 0, 0, 1, 1, 5), null, tool);
  }
});

test("橡皮来回动，不用每次把整笔的路径重算一遍", () => {
  const stroke = line(500, 4, wobble);
  let reads = 0;
  stroke.p = new Proxy(stroke.p, {
    get: (p, key, self) => {
      if (key !== "length") reads += 1;
      return Reflect.get(p, key, self);
    },
  });
  assert.ok(strokeHit(stroke, 1000, 3, 2));
  assert.ok(reads > 1000);
  reads = 0;
  for (let x = 900; x < 1000; x++) {
    assert.ok(strokeHit(stroke, x, 3, 2) && !strokeHit(stroke, x, 12, 2));
    assert.equal(eraseKind(stroke, x, -20, x + 1, 20, 2), "bite");
  }
  assert.ok(reads < 10, String(reads));
});

test("写着的时候碰过一次，后来写的那一截照样碰得到", () => {
  const whole = line(60, 4, wobble);
  const stroke = startGrowing({ ...whole, p: whole.p.slice(0, 90) });
  assert.ok(strokeHit(stroke, 100, 0, 1) && !strokeHit(stroke, 200, 0, 1));
  stroke.p.push(...whole.p.slice(90));
  clearStrokeCache(stroke, 30);
  assert.ok(strokeHit(stroke, 200, 0, 1));
  stopGrowing(stroke);
  for (let x = 0; x < 240; x += 7) {
    for (const y of [4, 6, 8]) assert.equal(strokeHit(stroke, x, y, 1), strokeHit({ ...whole }, x, y, 1), `${x},${y}`);
  }
});

test("很短的一笔切掉一头，剩下那头还是那么粗", () => {
  for (const [length, force, within] of [
    [14, 0.35, 0.01],
    [14, 0.05, 0.2],
    [20, 0.35, 0.8],
    [45, 0.35, 0.01],
  ]) {
    const whole = line(length + 1, 1, () => force);
    const kept = { ...whole, p: whole.p.slice() };
    keepLook(kept);
    const rest = line(0, 1, undefined, { tip: kept.tip, p: kept.p.slice(6 * 3), cut: 1 });
    for (const x of [length - 0.5, length - 3]) {
      const [was, now] = [thickness(whole, x), thickness(rest, x)];
      assert.ok(Math.abs(was - now) < within, `长 ${length}，力度 ${force}，${x} 处：${was} 变成 ${now}`);
    }
  }
});

test("长的一笔切完只剩一小截，收笔还是原来的样子", () => {
  const whole = line(60);
  const kept = { ...whole };
  keepLook(kept);
  const rest = line(0, 4, undefined, { tip: kept.tip, p: kept.p.slice(56 * 3), cut: 1 });
  for (const x of [227, 232, 235.5]) assert.ok(Math.abs(thickness(whole, x) - thickness(rest, x)) < 0.05, String(x));
  // 再切一次也不变
  keepLook(rest);
  assert.equal(rest.tip, PEN_TIP);
});

// ---------------------------------------------------------------- 采样稀的笔画（iPadOS 15 的 Safari，一帧一个点）

const SPARSE = PEN_TIP | 8;
/** 一段圆弧，每隔 ``step`` 弧度一个点，位置取整到 1/8（白板存的精度）。 */
const bow = (r, step, count) =>
  Array.from({ length: count }, (_, i) => [
    Math.round(8 * r * Math.cos(i * step)) / 8, Math.round(8 * r * Math.sin(i * step)) / 8, 0.35,
  ]).flat();

test("采样稀的弯是圆的：每个地方离真正的弧都很近，没有折角", () => {
  // 半径 40，每个点隔 20 个单位；直线连起来，两点中间会塌进去 1.25
  const stroke = line(0, 1, undefined, { w: 3, tip: SPARSE, p: bow(40, 0.5, 11) });
  const half = strokeRadius("pen", 3, 0.35, SPARSE);
  const inside = strokeOutline(stroke).map(([x, y]) => 40 - half - Math.hypot(x, y));
  assert.ok(Math.max(...inside) < 0.85, String(Math.max(...inside)));
  const middle = strokeOutline(stroke).filter(([x, y]) => Math.abs(Math.atan2(y, x) - 1.5) < 0.8);
  assert.ok(middle.length > 20);
  assert.ok(Math.max(...middle.map(([x, y]) => 40 - half - Math.hypot(x, y))) < 0.5);
});

test("采样稀不稀：新写的看记号，以前写的看点距", () => {
  const shape = (fields) => JSON.stringify(strokeOutline(line(0, 1, undefined, { w: 3, ...fields })));
  const far = bow(40, 0.5, 11).map((v, i) => (i % 3 === 2 ? 0.3 + i / 1000 : v));
  assert.equal(shape({ p: far, tip: undefined }), shape({ p: far, tip: SPARSE }));
  assert.notEqual(shape({ p: far, tip: undefined }), shape({ p: far, tip: PEN_TIP }));
  const near = bow(40, 0.02, 60).map((v, i) => (i % 3 === 2 ? 0.3 + i / 1000 : v));
  assert.equal(shape({ p: near, tip: undefined }), shape({ p: near, tip: PEN_TIP }));
});

test("采样稀的一笔，轻重没有被抹平", () => {
  const p = bow(200, 0.1, 10).map((v, i) => (i % 3 === 2 ? 0.1 + (0.5 * i) / 30 : v));
  const pts = strokeOutline(line(0, 1, undefined, { w: 3, tip: SPARSE, p }));
  const at = (angle) => {
    const r = pts.filter(([x, y]) => Math.abs(Math.atan2(y, x) - angle) < 0.03).map(([x, y]) => Math.hypot(x, y));
    return Math.max(...r) - Math.min(...r);
  };
  assert.ok(at(0.75) / at(0.12) > 1.4, `${at(0.12)} ${at(0.75)}`);
});

test("采样稀的一笔擦断以后，剩下的还在原来的线上", () => {
  const whole = line(0, 1, undefined, { w: 3, tip: SPARSE, p: bow(40, 0.5, 11) });
  const kept = { ...whole, p: [...whole.p] };
  keepLook(kept);
  assert.equal(kept.tip, PEN_TIP);
  const n = kept.p.length / 3;
  const rest = line(0, 1, undefined, { w: 3, tip: kept.tip, cut: 1, p: kept.p.slice(Math.round(n / 3) * 3) });
  const before = strokeOutline(whole);
  for (const [x, y] of strokeOutline(rest).slice(5, -5)) {
    const d = Math.min(...before.map(([a, b]) => Math.hypot(a - x, b - y)));
    assert.ok(d < 1.2, `${x} ${y} ${d}`);
  }
});

test("几千个稀的点也很快，重复的点、只有一两个点都不出错", () => {
  const long = line(0, 1, undefined, { tip: SPARSE, p: bow(4000, 0.005, 5000) });
  const start = performance.now();
  assert.ok(strokeOutline(long).every((p) => p.every(Number.isFinite)));
  assert.ok(performance.now() - start < 1000);
  for (const p of [[1, 1, 0.3], [1, 1, 0.3, 1, 1, 0.4], [1, 1, 0.3, 9, 9, 0.4], [1, 1, 0.3, 9, 9, 0.3, 9, 9, 0.2, 1, 1, 0.1]]) {
    for (const tool of ["pen", "marker"]) {
      assert.ok(strokeOutline(line(0, 1, undefined, { tool, tip: SPARSE, p })).flat().every(Number.isFinite));
    }
  }
});
