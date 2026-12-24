// 整块挪过内容之后没送到的操作：网页这份实现和服务端的（inksync/moves.py）一个数不差，用同一份数据检查。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { carry, layoutIn, movesSince } from "../../packages/inksync/inksync/web/moves.js";

const cases = JSON.parse(
  readFileSync(new URL("../../packages/inksync/tests/fixtures/moves.json", import.meta.url), "utf8"),
);

test("和服务端的结果一样", () => {
  assert.ok(cases.length >= 100);
  for (const { moves, now, op, base, want } of cases) {
    assert.deepEqual(carry(op, base, moves, (id) => now.find((one) => one.id === id)), want);
  }
});

test("版面从 epoch 里认出来", () => {
  assert.equal(layoutIn("abc.123.0f0f0f0f-sign"), "0");
  assert.equal(layoutIn("abc.123.0f0f0f0f.beef-sign"), "beef");
  assert.equal(layoutIn(null), "0");
  const moves = [{ from: "0", to: "a", at: 0, dy: 1 }, { from: "a", to: "b", at: 0, dy: 2 }];
  assert.equal(movesSince({ moves }, "0").length, 2);
  assert.equal(movesSince({ moves }, "a").length, 1);
  assert.equal(movesSince({ moves }, "b").length, 0);
  assert.equal(movesSince({ moves }, "别的").length, 0);
  assert.equal(movesSince({}, "0").length, 0);
});
