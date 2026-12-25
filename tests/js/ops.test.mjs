// ops.js：一步动了很多笔时切成几条发（docs/backlog/033-silent-data-loss.md 的 A3）。

import assert from "node:assert/strict";
import { test } from "node:test";

import { fitted, replaySteps, splitOp, withoutStrokes } from "../../packages/inksync/inksync/web/ops.js";

const ids = (count) => [...Array(count)].map((_, i) => `s${i}`);
const strokes = (count, points = 2) => ids(count).map((id) => ({ id, tool: "pen", p: Array(points * 3).fill(0.12345678901234) }));

test("平常的操作原样发一条", () => {
  for (const op of [
    { op: "add", strokes: strokes(1) },
    { op: "restore", strokes: strokes(1000) },
    { op: "remove", ids: ids(2000) },
    { op: "clear" },
    { op: "meta", meta: { name: "a" } },
  ]) {
    const parts = splitOp(op);
    assert.equal(parts.length, 1);
    assert.equal(parts[0], op);
  }
});

for (const [kind, key, most] of [["add", "strokes", 2000], ["restore", "strokes", 2000], ["update", "strokes", 2000], ["mask", "masks", 2000], ["remove", "ids", 5000]]) {
  test(`${kind}：一万多项切成几条，每条旧版本的服务端也收得全，顺序不变`, () => {
    const items = key === "ids" ? ids(12345) : key === "masks" ? ids(12345).map((id) => ({ id, m: [] })) : strokes(12345);
    const parts = splitOp({ op: kind, [key]: items });
    assert.ok(parts.length > 1 && parts.every((part) => part.op === kind && part[key].length && part[key].length <= most));
    assert.deepEqual(parts.flatMap((part) => part[key]), items);
  });
}

test("点很多的笔画：没有一条消息超过服务端的 8 MB", () => {
  const items = strokes(40, 20000);
  const parts = splitOp({ op: "update", strokes: items });
  assert.ok(parts.every((part) => JSON.stringify(part).length < 8 * 1024 * 1024));
  assert.equal(parts.flatMap((part) => part.strokes).length, 40);
});

test("遮罩、很长的文字也算进大小", () => {
  const masks = ids(200).map((id) => ({ id, m: [Array(2001).fill(123.45678901234)] }));
  assert.ok(splitOp({ op: "mask", masks }).every((part) => JSON.stringify(part).length < 8 * 1024 * 1024));
  const texts = ids(100).map((id) => ({ id, tool: "text", p: [0, 0, 0, 1, 1, 0], x: "字".repeat(20000) }));
  assert.ok(splitOp({ op: "add", strokes: texts }).every((part) => Buffer.byteLength(JSON.stringify(part)) < 8 * 1024 * 1024));
});

test("删掉、改掉很多大文字框：跟着发的原来的样子也算进大小", () => {
  const texts = ids(200).map((id) => ({ id, tool: "text", p: [0, 0, 0, 1, 1, 0], x: "字".repeat(19000) }));
  const base = new Map(texts.map((one) => [one.id, one]));
  for (const op of [{ op: "remove", ids: ids(200) }, { op: "update", strokes: texts }]) {
    const parts = splitOp(op, base);
    for (const part of parts) {
      const moved = part.ids || part.strokes.map(({ id }) => id);
      const message = { op: part, base: Object.fromEntries(moved.map((id) => [id, base.get(id)])) };
      assert.ok(Buffer.byteLength(JSON.stringify(message)) < 8 * 1024 * 1024);
    }
    assert.deepEqual(parts.flatMap((part) => part.ids || part.strokes.map(({ id }) => id)), ids(200));
  }
});

const LIMIT = 8 * 1024 * 1024; // 服务端一条消息的上限
const photo = (id, src) => ({ id, tool: "photo", color: "#000000", w: 1, p: [0, 0, 0, 9, 9, 0], n: 1, dev: "", src });

test("不认识的内容自己的字段也算进大小，不管套在哪一层", () => {
  const big = "图".repeat(300_000);
  for (const field of [big, [big], { one: { two: big } }, Array(60_000).fill(123.45678901234), { [big]: null }]) {
    const items = ids(20).map((id) => photo(id, field));
    const parts = splitOp({ op: "restore", strokes: items });
    assert.ok(parts.every((part) => Buffer.byteLength(JSON.stringify(part)) < LIMIT));
    assert.deepEqual(parts.flatMap((part) => part.strokes), items);
  }
});

test("一样东西自己就太大：发送时不带它自己的字段，由服务端照它记得的补上", () => {
  const [small, large] = [photo("small", "x".repeat(2_000_000)), { ...photo("large", "x".repeat(9_000_000)), m: "kept" }];
  assert.equal(fitted({ op: "restore", strokes: [small] }).strokes[0], small, "放得下的原样发");
  const op = { op: "restore", strokes: [large] };
  const { src, m, ...bare } = large;
  assert.deepEqual(fitted(op), { op: "restore", strokes: [bare] });
  assert.equal(op.strokes[0], large, "队列里的那份不变");
  for (const plain of [{ op: "clear" }, { op: "remove", ids: ["a"] }, { op: "add", strokes: strokes(3) }]) {
    assert.equal(fitted(plain), plain);
  }
});

test("分组和锁定只有 tag 改：挪动、改字不动它们，不管带没带", () => {
  const now = new Map([["a", { id: "a", tool: "pen", p: [0, 0, 1], n: 3, grp: "g1", lock: 1 }]]);
  replaySteps(now, [{ op: "update", strokes: [{ id: "a", tool: "pen", p: [9, 0, 1], grp: "old" }] }]);
  assert.deepEqual(now.get("a"), { id: "a", tool: "pen", p: [9, 0, 1], n: 3, grp: "g1", lock: 1 });
  replaySteps(now, [{ op: "tag", tags: [{ id: "a", grp: null }, { id: "gone", grp: "g2" }] }]);
  assert.deepEqual(now.get("a"), { id: "a", tool: "pen", p: [9, 0, 1], n: 3, lock: 1 });
  assert.equal(now.has("gone"), false);
});

test("删掉的笔画从还没发出去的 tag 里去掉", () => {
  const op = { op: "tag", tags: [{ id: "a", grp: "g" }, { id: "b", grp: "g" }] };
  assert.deepEqual(withoutStrokes(op, new Set(["a"])).tags, [{ id: "b", grp: "g" }]);
  assert.equal(withoutStrokes(op, null), null);
});
