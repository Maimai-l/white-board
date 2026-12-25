// 文字框的纯计算：分行、粗体分段、包围盒（node 里没有 DOM，换行只看 br 和硬换行）。
import assert from "node:assert/strict";
import { test } from "node:test";

import { lassoPick, selectionBounds, transformStroke } from "../../packages/inksync/inksync/web/selection.js";
import { strokeBBox, strokeHit, splitStroke } from "../../packages/inksync/inksync/web/stroke.js";
import { LINE_HEIGHT, PAD_Y, baselineAt, runsOf, textBBox, textLayout, textLines, wellFormed } from "../../packages/inksync/inksync/web/text.js";

const box = (extra = {}) => ({
  id: "t1",
  tool: "text",
  color: "#1b1b1f",
  w: 1,
  p: [100, 100, 0, 300, 140, 0],
  x: "牛顿第二定律\nF = ma",
  fs: 20,
  ...extra,
});

test("hard breaks and stored wraps both start lines", () => {
  const lines = textLines(box({ br: [3] }));
  assert.deepEqual(lines, [
    { start: 0, end: 3 },
    { start: 3, end: 6 },
    { start: 7, end: 13 },
  ]);
});

test("wrap positions that do not fit the text are ignored", () => {
  assert.equal(textLines(box({ br: [3, 2] })).length, 2);
  assert.equal(textLines(box({ br: [99] })).length, 2);
});

test("bold ranges split a line into runs", () => {
  assert.deepEqual(runsOf(box({ b: [2, 4] }), 0, 6), [
    { start: 0, end: 2, bold: false },
    { start: 2, end: 4, bold: true },
    { start: 4, end: 6, bold: false },
  ]);
});

const slices = (stroke) => textLines(stroke).map(({ start, end }) => stroke.x.slice(start, end));

test("a wrap position inside an emoji counts as the start of that emoji", () => {
  assert.deepEqual(slices(box({ x: "一😀二", br: [2] })), ["一", "😀二"]);
  assert.deepEqual(slices(box({ x: "一👍🏽二", br: [3] })), ["一", "👍🏽二"]);
  assert.deepEqual(slices(box({ x: "👨\u200d👩\u200d👧二", br: [3, 8] })), ["👨\u200d👩\u200d👧", "二"]);
  assert.deepEqual(slices(box({ x: "一❤\ufe0f二", br: [2, 3] })), ["一", "❤\ufe0f", "二"]);
  assert.deepEqual(slices(box({ x: "🇨🇳🇯🇵", br: [6] })), ["🇨🇳", "🇯🇵"]);
});

test("a bold range that ends inside an emoji leaves the emoji whole", () => {
  const bold = (x, b) =>
    runsOf(box({ x, b }), 0, x.length).filter((run) => run.bold).map((run) => x.slice(run.start, run.end));
  assert.deepEqual(bold("好😀的", [0, 2]), ["好"]);
  assert.deepEqual(bold("好😀的", [2, 4]), ["😀的"]);
  assert.deepEqual(bold("😀😃好的", [4, 5]), ["好"]);
});

test("thousands of positions in one box are laid out in time that follows the length", () => {
  for (const x of ["🇨".repeat(20000), "👨\u200d".repeat(10000), "一".repeat(20000)]) {
    const all = Array.from({ length: x.length }, (_, i) => i);
    const stroke = box({ x, b: all, br: all.slice(1) });
    const began = process.cpuUsage().user;
    const { lines, bold } = textLayout(stroke);
    const runs = lines.flatMap((line) => runsOf(stroke, line.start, line.end, bold));
    const took = (process.cpuUsage().user - began) / 1e6;
    assert.equal(runs.map((run) => x.slice(run.start, run.end)).join(""), x);
    assert.ok(took < 2, `took ${took} s`);
  }
});

test("the box grows downward to fit its lines but never shrinks below the drawn size", () => {
  const tall = textBBox(box({ br: [3] }));
  assert.equal(tall.y1, 100 + 3 * 20 * LINE_HEIGHT + 2 * 20 * PAD_Y);
  const roomy = textBBox(box({ p: [100, 100, 0, 300, 400, 0] }));
  assert.equal(roomy.y1, 400);
  assert.equal(strokeBBox(box()).x1, 300);
});

test("a box with its own line spacing uses it for its rows, its size and its first line", () => {
  const ruled = box({ lh: 50 });
  assert.equal(textLayout(ruled).lineHeight, 50);
  assert.equal(textBBox(ruled).y1, 100 + 2 * 50 + 2 * 20 * PAD_Y);
  assert.equal(baselineAt(ruled, 1) - baselineAt(ruled), 50);
  // 多出来的上下平分
  assert.ok(Math.abs(baselineAt(ruled) - baselineAt(box()) - (50 - 20 * LINE_HEIGHT) / 2) < 1e-9);
  assert.equal(transformStroke(ruled, { scale: 0.5 }).lh, 25);
  assert.equal(textLayout(box({ lh: 19 })).lineHeight, 20 * LINE_HEIGHT); // 比字号还小：放不下一行，照字号
  assert.equal("lh" in transformStroke(box(), { scale: 0.5 }), false);
});

test("the eraser passes over text boxes", () => {
  assert.equal(strokeHit(box(), 150, 110, 10), false);
  assert.equal(splitStroke(box(), 90, 110, 320, 110, 10), null);
});

test("the lasso picks a text box by its area and scales its type", () => {
  const loop = [90, 90, 320, 90, 320, 200, 90, 200];
  assert.equal(lassoPick([box()], loop).length, 1);
  assert.equal(lassoPick([box()], [90, 90, 120, 90, 120, 120, 90, 120]).length, 0);
  const bounds = selectionBounds([box()]);
  assert.equal(bounds.x0, 100);
  assert.equal(bounds.y1, textBBox(box()).y1);
  const bigger = transformStroke(box({ br: [3] }), { scale: 2, ox: 100, oy: 100 });
  assert.equal(bigger.fs, 40);
  assert.deepEqual(bigger.p, [100, 100, 0, 500, 180, 0]);
  assert.deepEqual(bigger.br, [3]);
});

test("copies made for undo, caching and the network keep the text fields", async () => {
  const { plainStroke } = await import("../../packages/inksync/inksync/web/util.js");
  const plain = plainStroke({ ...box({ b: [0, 2], br: [3], lh: 31 }), _layout: {}, _bbox: {} });
  assert.equal(plain.x, "牛顿第二定律\nF = ma");
  assert.equal(plain.fs, 20);
  assert.equal(plain.lh, 31);
  assert.deepEqual(plain.b, [0, 2]);
  assert.deepEqual(plain.br, [3]);
  assert.equal(plain._layout, undefined);
});

test("半个表情换成「�」，长度不变；完整的不动", () => {
  assert.equal(wellFormed("a\ud83db\ude00c😀\ud83d"), "a�b�c😀�");
  assert.equal(wellFormed("\ud83d\ud83d\ude00"), "�😀");
});
