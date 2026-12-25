// 合并文字框：网页这份实现和服务端的（inksync/textmerge.py）结果一个字不差，用同一份数据检查。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { applyStep, mergeBox, mergeText } from "../../packages/inksync/inksync/web/textmerge.js";

const vectors = JSON.parse(
  readFileSync(new URL("../../packages/inksync/tests/fixtures/textmerge.json", import.meta.url), "utf8"),
);
const box = (x, more = {}) => ({ id: "t", tool: "text", color: "#000", p: [0, 0, 0, 100, 20, 0], fs: 18, x, ...more });

test("和服务端的结果一样", () => {
  assert.ok(vectors.length >= 100);
  for (const [base, cur, mine, want] of vectors) assert.deepEqual(mergeBox(base, cur, mine), want);
});

test("光标留在原来那个字的后面", () => {
  const caret = (cur, mine, offset) => {
    const merged = mergeText(box("买牛奶"), box(cur), box(mine));
    const at = merged.caret(offset);
    return `${merged.text.slice(0, at)}|${merged.text.slice(at)}`;
  };
  assert.equal(caret("买两盒牛奶", "买牛奶和鸡蛋", 6), "买两盒牛奶和鸡蛋|");
  assert.equal(caret("买两盒牛奶", "买牛奶和鸡蛋", 1), "买|两盒牛奶和鸡蛋");
  assert.equal(caret("买两盒牛奶", "买三盒牛奶", 3), "买两盒三盒|牛奶");
  assert.equal(caret("买两盒牛奶", "买两盒牛奶", 2), "买两|盒牛奶"); // 两边写得一样
  assert.equal(caret("奶", "买牛奶", 2), "|奶"); // 光标前面的字被别人删了
  assert.equal(caret("😀买牛奶", "买牛奶", 0), "|😀买牛奶");
});

test("没回执的一步算上去之后的样子", () => {
  const base = { t: box("旧") };
  const update = { op: { op: "update", strokes: [box("旧一")] }, base };
  const remove = { op: { op: "remove", ids: ["t"] }, base };
  assert.equal(applyStep(box("旧二"), update, "t").x, "旧二一");
  assert.equal(applyStep(null, update, "t").x, "旧一");
  assert.equal(applyStep(null, { ...update, base: { t: box("旧一") } }, "t"), null);
  assert.equal(applyStep(box("旧"), remove, "t"), null);
  assert.equal(applyStep(box("旧二"), remove, "t").x, "旧二");
  assert.equal(applyStep(box("旧"), { op: { op: "clear" } }, "t"), null);
  const tag = { op: { op: "tag", tags: [{ id: "t", grp: "g" }] } };
  assert.equal(applyStep(box("旧"), tag, "t").grp, "g");
  assert.equal(applyStep({ ...box("旧"), grp: "g" }, update, "t").grp, "g");
  assert.equal(applyStep({ ...box("旧"), grp: "g" }, { ...update, base: null }, "t").grp, "g");
  assert.equal(applyStep(null, { op: { op: "restore", strokes: [box("回来")] } }, "t").x, "回来");
  assert.equal(applyStep(box("旧"), { op: { op: "mask", masks: [] } }, "t").x, "旧");
  // 旧的服务端不会合并：后送到的盖掉先送到的
  assert.equal(applyStep(box("旧二"), update, "t", false).x, "旧一");
  assert.equal(applyStep(null, update, "t", false), null);
  assert.equal(applyStep(box("旧二"), remove, "t", false), null);
});
