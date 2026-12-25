// shape.js 里的纯计算：停顿判定、直线容差。其余图形见 shape-fit.test.mjs。不开浏览器，node --test 直接跑。
//
// 用户看得到的行为（停住变规整、两端同步、撤销）在 tests/e2e/test_shapes.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import {
  LINE_DETOUR,
  LINE_MIN_PX,
  LINE_TOLERANCE,
  PAUSE_MS,
  PAUSE_RADIUS_PX,
  PauseTracker,
  isLine,
} from "../../packages/inksync/inksync/web/shape.js";

/** 从 (x0, y0) 到 (x1, y1) 的一条弧：中点向法线方向鼓出 ``bulge``（占连线长度的比例）。 */
function arc(x0, y0, x1, y1, bulge = 0, count = 40, pressure = (i) => 0.5) {
  const p = [];
  const len = Math.hypot(x1 - x0, y1 - y0);
  const nx = -(y1 - y0) / len;
  const ny = (x1 - x0) / len;
  for (let i = 0; i < count; i++) {
    const t = i / (count - 1);
    const off = 4 * bulge * len * t * (1 - t); // 抛物线，中点正好鼓出 bulge × 长度
    p.push(x0 + (x1 - x0) * t + nx * off, y0 + (y1 - y0) * t + ny * off, pressure(i));
  }
  return p;
}

/* ------------------------------------------------------------ 停顿 */

test("a pen that stays put for the pause time is paused", () => {
  const pause = new PauseTracker();
  pause.reset(0, 0, 1000);
  assert.equal(pause.feed(100, 0, 1100), false); // 走开了，锚点挪到这里
  // 之后一直在原地附近晃（小于半径），时间到了才算停住
  assert.equal(pause.feed(101, 1, 1300), false);
  assert.equal(pause.feed(99, -1, 1599), false);
  assert.equal(pause.held(1599), false);
  assert.equal(pause.held(1100 + PAUSE_MS), true);
  assert.equal(pause.feed(100, 2, 1100 + PAUSE_MS), true);
});

test("the pause counts even when no sample arrives while the pen is still", () => {
  // 鼠标停住不再发事件：下一个事件（或抬笔）的时间戳就够判断
  const pause = new PauseTracker();
  pause.reset(10, 10, 0);
  pause.feed(80, 10, 200);
  assert.equal(pause.held(200 + PAUSE_MS - 1), false);
  assert.equal(pause.held(200 + PAUSE_MS + 100), true);
});

test("moving on after a full pause still reports the pause once", () => {
  const pause = new PauseTracker();
  pause.reset(0, 0, 0);
  pause.feed(50, 0, 100);
  // 停够了之后才走开：这一下报停住，然后锚点换到新位置，重新计时
  assert.equal(pause.feed(90, 0, 100 + PAUSE_MS + 50), true);
  assert.equal(pause.feed(91, 0, 100 + PAUSE_MS + 60), false);
});

test("drifting beyond the radius restarts the pause", () => {
  const pause = new PauseTracker();
  pause.reset(0, 0, 0);
  let t = 0;
  // 慢慢挪，每次都挪出半径：永远不算停住
  for (let i = 1; i < 40; i++) {
    t += 100;
    assert.equal(pause.feed(i * (PAUSE_RADIUS_PX + 1), 0, t), false);
  }
});

test("a short hesitation is not a pause", () => {
  const pause = new PauseTracker();
  pause.reset(0, 0, 0);
  pause.feed(100, 0, 100);
  pause.feed(100, 0, 400);
  assert.equal(pause.held(400), false);
  assert.equal(pause.feed(160, 0, 420), false);
});

/* ------------------------------------------------------------ 容差 */

test("a straight or slightly curved stroke is a line", () => {
  assert.equal(isLine(arc(0, 0, 300, 0)), true);
  assert.equal(isLine(arc(0, 0, 300, 120, 0.05)), true);
  assert.equal(isLine(arc(0, 0, 300, 0, LINE_TOLERANCE * 0.9)), true);
});

test("a clearly curved stroke is not a line", () => {
  assert.equal(isLine(arc(0, 0, 300, 0, LINE_TOLERANCE * 1.3)), false);
  assert.equal(isLine(arc(0, 0, 300, 0, 0.4)), false);
});

test("a hook at the end is not a line", () => {
  const p = arc(0, 0, 300, 0);
  p.push(300, 30, 0.5, 280, 50, 0.5);
  assert.equal(isLine(p), false);
});

test("scribbling back and forth along a line is not a line", () => {
  const p = [...arc(0, 0, 300, 0, 0, 20), ...arc(300, 0, 0, 0, 0, 20), ...arc(0, 0, 300, 0, 0, 20)];
  assert.ok(900 > 300 * LINE_DETOUR);
  assert.equal(isLine(p), false);
});

/** 沿 x 轴的波浪：``height`` 是偏离连线的高度，``humps`` 是峰和谷一共几个。 */
function wave(length, height, humps, count = 97) {
  const p = [];
  for (let i = 0; i < count; i++) {
    const t = i / (count - 1);
    p.push(length * t, height * Math.sin(Math.PI * humps * t), 0.5);
  }
  return p;
}

test("a wave drawn on purpose is not a line, even a low one", () => {
  assert.equal(isLine(wave(330, 14, 6)), false);
  assert.equal(isLine(wave(330, 7, 8)), false);
  assert.equal(isLine(wave(80, 6, 5)), false);
  // 按屏幕算：缩小到一半看，同一条波浪的世界坐标大一倍
  assert.equal(isLine(wave(660, 14, 8), 0.5), false);
});

test("a shaky hand still draws a line", () => {
  assert.equal(isLine(wave(330, 2.5, 20)), true); // 抖得多但很小
  assert.equal(isLine(wave(330, 9, 2)), true); // 弯成一个 S
  assert.equal(isLine(wave(330, 12, 1)), true);
});

test("a tiny stroke is not a line, measured on screen", () => {
  const p = arc(0, 0, LINE_MIN_PX - 2, 0);
  assert.equal(isLine(p, 1), false);
  // 同一笔放大两倍看就够长了
  assert.equal(isLine(p, 2), true);
  assert.equal(isLine([5, 5, 0.5]), false);
});

test("short lines get a few pixels of slack for hand jitter", () => {
  // 30 像素长、中间抖了 3.5 像素：比例上超了，绝对余量之内
  const p = [0, 0, 0.5, 15, 3.5, 0.5, 30, 0, 0.5];
  assert.equal(isLine(p, 1), true);
  // 放大四倍看，同样的世界坐标偏差在屏幕上是 14 像素，比例也超了
  assert.equal(isLine(p, 4), false);
});

test("a line that turns sharply on the way is not a line", () => {
  // 大括号的尖、长线末尾很小的箭头：离连线都不到一成，拉直就把它们抹掉了
  const along = (points) => points.flatMap(([x, y]) => [x, y, 0.5]);
  const brace = [[0, 0], [60, 3], [118, 5], [128, -11], [138, 5], [200, 3], [256, 0]];
  assert.equal(isLine(along(brace)), false);
  const head = [[0, 0], [150, 1], [300, 0], [288, 7], [300, 0], [288, -7]];
  assert.equal(isLine(along(head)), false);
  // 同样远的偏差，慢慢弯过去的还是线
  assert.equal(isLine(along([[0, 0], [60, 7], [128, 11], [196, 7], [256, 0]])), true);
});
