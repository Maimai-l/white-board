// selection.js 里的纯计算：套索圈中哪些笔画、选区外框、平移缩放笔画。不开浏览器，node --test 直接跑。
//
// 用户看得到的行为（圈、拖、拉角、拷贝、删除、同步、撤销）在 tests/e2e/test_lasso.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  convexHull,
  insideFraction,
  insideLoop,
  lassoPick,
  padHull,
  selectionBounds,
  selectionHull,
  transformStroke,
} from "../../packages/inksync/inksync/web/selection.js";

const square = [0, 0, 100, 0, 100, 100, 0, 100]; // 套索：一个正方形，[x0, y0, x1, y1, …]

function line(id, x0, y0, x1, y1, extra = {}) {
  return { id, tool: "pen", color: "#000000", w: 4, p: [x0, y0, 0.5, (x0 + x1) / 2, (y0 + y1) / 2, 0.5, x1, y1, 0.5], ...extra };
}

test("a stroke is picked when more than half of its points are inside the loop", () => {
  const inside = line("in", 10, 10, 90, 90);
  const half = line("half", 50, 50, 130, 50); // 三个点（50、90、130）里两个在圈里
  const out = line("out", 120, 10, 180, 90);
  assert.equal(insideFraction(inside, square), 1);
  assert.deepEqual(lassoPick([inside, half, out], square).map((s) => s.id), ["in", "half"]);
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

test("the convex hull drops points inside and keeps the corners", () => {
  const hull = convexHull([0, 0, 10, 0, 5, 5, 10, 10, 0, 10, 4, 6]);
  const corners = [];
  for (let i = 0; i < hull.length; i += 2) corners.push(`${hull[i]},${hull[i + 1]}`);
  assert.deepEqual(corners.sort(), ["0,0", "0,10", "10,0", "10,10"]);
});

test("a padded hull keeps a margin all round", () => {
  const hull = padHull([0, 0, 10, 0, 10, 10, 0, 10], 5);
  assert.ok(insideLoop(hull, -4, 5) && insideLoop(hull, 14, 5) && insideLoop(hull, 5, -4) && insideLoop(hull, 5, 14));
  assert.ok(!insideLoop(hull, -6, 5) && !insideLoop(hull, 16, 5));
});

test("the selection outline covers every point of every stroke plus half the pen width", () => {
  const strokes = [line("a", 0, 0, 100, 0, { w: 10 }), line("b", 0, 80, 40, 120, { w: 2 })];
  const hull = selectionHull(strokes);
  for (const [x, y] of [[0, -4], [100, 4], [104, 0], [40, 120], [0, 80]]) assert.ok(insideLoop(hull, x, y), `${x},${y}`);
  assert.ok(!insideLoop(hull, 120, 0));
  assert.deepEqual(selectionHull([]), []);
});

test("a long stroke is sampled but its last point stays inside the outline", () => {
  const p = [];
  for (let i = 0; i <= 9001; i++) p.push(i / 10, Math.sin(i / 100) * 5, 0.5);
  const hull = selectionHull([{ id: "long", w: 2, p }]);
  assert.ok(insideLoop(hull, 900.05, Math.sin(90.01) * 5));
});

test("a moved stroke does not keep the outline cached for its old place", () => {
  const stroke = { ...line("a", 0, 0, 10, 0), _pts: [1], _path: {}, _bbox: { x0: 0 } };
  const moved = transformStroke(stroke, { dx: 50 });
  assert.equal(moved._pts, undefined);
  assert.equal(moved._path, undefined);
  assert.equal(moved._bbox, undefined);
  assert.ok(stroke._pts, "the original keeps its cache");
});
