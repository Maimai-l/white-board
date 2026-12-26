// selection.js 里的纯计算：套索圈中哪些笔画、选区外框、平移缩放笔画。不开浏览器，node --test 直接跑。
//
// 用户看得到的行为（圈、拖、拉角、拷贝、删除、同步、撤销）在 tests/e2e/test_lasso.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import { insideFraction, lassoPick, selectionBounds, transformStroke, turnStroke } from "../../packages/inksync/inksync/web/selection.js";

const square = [0, 0, 100, 0, 100, 100, 0, 100]; // 套索：一个正方形，[x0, y0, x1, y1, …]

function line(id, x0, y0, x1, y1, extra = {}) {
  return { id, tool: "pen", color: "#000000", w: 4, p: [x0, y0, 0.5, (x0 + x1) / 2, (y0 + y1) / 2, 0.5, x1, y1, 0.5], ...extra };
}

test("a stroke is picked when more than half of it is inside the loop", () => {
  const inside = line("in", 10, 10, 90, 90);
  const half = line("half", 50, 50, 130, 50); // 从 50 到 130，圈到 100
  const out = line("out", 120, 10, 180, 90);
  assert.equal(insideFraction(inside, square), 1);
  assert.deepEqual(lassoPick([inside, half, out], square).map((s) => s.id), ["in", "half"]);
});

test("how much is inside goes by length, however close together the points are", () => {
  const p = [];
  for (let x = 80; x < 100; x += 1) p.push(x, 50, 0.5); // 写得慢：20 个点才走了 20
  const slow = { ...line("slow", 0, 0, 0, 0), p: [...p, 100, 50, 0.5, 180, 50, 0.5] };
  assert.ok(Math.abs(insideFraction(slow, square) - 0.2) < 0.02);
  // 只有两个点的直线，一头在圈里
  const straight = { ...line("two", 0, 0, 0, 0), p: [70, 50, 0.5, 170, 50, 0.5] };
  assert.ok(Math.abs(insideFraction(straight, square) - 0.3) < 0.02);
  const dot = { ...line("dot", 0, 0, 0, 0), p: [50, 50, 0.5] };
  assert.deepEqual([insideFraction(dot, square), insideFraction({ ...dot, p: [150, 50, 0.5] }, square)], [1, 0]);
});

test("what is locked is not picked", () => {
  assert.deepEqual(lassoPick([line("in", 10, 10, 90, 90, { lock: 1 })], square), []);
});

test("a loop with fewer than three corners picks nothing", () => {
  assert.deepEqual(lassoPick([line("a", 1, 1, 2, 2)], [0, 0, 10, 10]), []);
});

test("the selection bounds cover the points and half the pen width", () => {
  const b = selectionBounds([line("a", 10, 20, 30, 40), line("b", 50, 5, 60, 6)]);
  assert.deepEqual(b, { x0: 8, y0: 3, x1: 62, y1: 42 });
});

test("moving shifts points and erased parts but keeps pressure and width", () => {
  const stroke = line("a", 10, 20, 30, 40, { m: [[3, 12, 22, 14, 24]] });
  const moved = transformStroke(stroke, { dx: 5, dy: -10 });
  assert.deepEqual(moved.p, [15, 10, 0.5, 25, 20, 0.5, 35, 30, 0.5]);
  assert.deepEqual(moved.m, [[3, 17, 12, 19, 14]]);
  assert.equal(moved.w, 4);
  assert.equal(moved.id, "a");
  assert.deepEqual(stroke.p[0], 10); // 原笔画不动
});

test("scaling around a corner scales points, width and erase radius together", () => {
  const stroke = line("a", 10, 10, 30, 30, { m: [[2, 12, 12]] });
  const big = transformStroke(stroke, { scale: 2, ox: 10, oy: 10 });
  assert.deepEqual(big.p.filter((_, i) => i % 3 !== 2), [10, 10, 30, 30, 50, 50]);
  assert.equal(big.w, 8);
  assert.deepEqual(big.m, [[4, 14, 14]]);
});

test("scaling keeps the width inside the limits the server accepts", () => {
  assert.equal(transformStroke(line("a", 0, 0, 1, 1, { w: 90 }), { scale: 5 }).w, 96);
  assert.equal(transformStroke(line("a", 0, 0, 1, 1, { w: 1 }), { scale: 0.1 }).w, 0.5);
});

test("a moved stroke does not keep the outline cached for its old place", () => {
  const stroke = { ...line("a", 0, 0, 10, 0), _pts: [1], _path: {}, _bbox: { x0: 0 } };
  const moved = transformStroke(stroke, { dx: 50 });
  assert.equal(moved._pts, undefined);
  assert.equal(moved._path, undefined);
  assert.equal(moved._bbox, undefined);
  assert.ok(stroke._pts, "the original keeps its cache");
});

test("turnStroke turns the ink and its rubbed out parts clockwise, four times is where it was", () => {
  const stroke = { id: "a", w: 3, p: [10, 0, 0.5, 20, 5, 0.6], m: [[2, 10, 0, 20, 5]] };
  const once = turnStroke(stroke, 0, 0);
  assert.deepEqual(once.p.map((v) => v + 0), [0, 10, 0.5, -5, 20, 0.6]);
  assert.deepEqual(once.m.map((chain) => chain.map((v) => v + 0)), [[2, 0, 10, -5, 20]]);
  let round = stroke;
  for (let i = 0; i < 4; i += 1) round = turnStroke(round, 7, 9);
  assert.deepEqual(round, stroke);
});
