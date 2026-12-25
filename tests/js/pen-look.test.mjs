// 钢笔的样子：两头收尖、以前写的笔画怎么认、正在写的笔画怎么一点点接着算。不开浏览器。

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  PEN_TIP,
  clearStrokeCache,
  inkBox,
  startGrowing,
  stopGrowing,
  strokeOutline,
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
  assert.equal(old((i) => 0.03 + 0.02 * Math.sin(i / 3)), 0, "iPad Safari 写的，读数都很小");
  assert.equal(old((i) => (i ? wobble(i) : 1)), 0, "鼠标和手指写的，开头是整粗");
  assert.equal(old(() => 0.3), 0, "力度处处一样：形状识别画的，或者笔不带压感");
  assert.equal(old(wobble, { cut: 1 }), 0, "开头断过，看不出是哪种");
  assert.equal(old(wobble, { cut: 2 }), PEN_TIP, "断的是收笔那头，看得出来");
  assert.equal(old(wobble, { tool: "marker" }), 0, "马克笔等粗");
  assert.equal(strokeTip(line(40, 4, () => 0.01)), PEN_TIP, "带着记号的不用认");
});

test("以前用鼠标和 Safari 写的笔画粗细没有变", () => {
  // 旧曲线：压感先按膝点展开，再算粗细
  const before = (p) => 10 * (0.2 + 0.8 * ((p * 1.05) / (p + 0.05)) ** 1.2);
  const safari = line(40, 4, (i) => (i % 2 ? 0.03 : 0.0301), { tip: undefined });
  assert.ok(Math.abs(thickness(safari, 78) - before(0.03)) < 0.05);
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
