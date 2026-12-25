// 内容种类登记表（kinds.js）：登记一种新内容，发送、存本机、套索、缩放、橡皮、比较就都认它。
// 用只在测试里登记的「印章」（tests/stamp_kind.js）；浏览器里的同步、撤销、导出在 tests/e2e/test_content_kinds.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import { COMMON, kindOf, register, sameExtras } from "../../packages/inksync/inksync/web/kinds.js";
import { carry } from "../../packages/inksync/inksync/web/moves.js";
import { lassoPick, selectionBounds, transformStroke } from "../../packages/inksync/inksync/web/selection.js";
import { drawStroke, eraseKind, strokeBBox, strokeHit } from "../../packages/inksync/inksync/web/stroke.js";
import { plainStroke } from "../../packages/inksync/inksync/web/util.js";
import { stamp } from "../stamp_kind.js";

register(stamp);

const STAMP = { id: "s", tool: "stamp", color: "#e03131", w: 1, p: [100, 100, 0, 300, 200, 0], src: "one", n: 1, dev: "mac" };
const INK = { id: "i", tool: "pen", color: "#000000", w: 4, p: [0, 0, 0.5, 50, 0, 0.5, 100, 0, 0.5], n: 2, dev: "mac" };
const TEXT = { id: "t", tool: "text", color: "#000000", w: 1, p: [0, 0, 0, 100, 20, 0], x: "ab", fs: 18, lh: 25, n: 3, dev: "mac" };

test("the fields of a new kind are sent, and what the page only draws with is not", () => {
  assert.deepEqual(plainStroke({ ...STAMP, _bbox: {}, other: 1 }), STAMP);
  assert.equal(sameExtras(STAMP, { ...STAMP }), true);
  assert.equal(sameExtras(STAMP, { ...STAMP, src: "two" }), false);
});

test("the lasso takes a new kind by its box, and moving or resizing it moves its corners", () => {
  assert.deepEqual(strokeBBox({ ...STAMP }), { x0: 100, y0: 100, x1: 300, y1: 200, r: 0 });
  // 圈住左边六成：框的九个点里有六个在里面。只圈到左边一条的不算
  assert.equal(lassoPick([{ ...STAMP }], [90, 90, 220, 90, 220, 210, 90, 210]).length, 1);
  assert.equal(lassoPick([{ ...STAMP }], [90, 90, 120, 90, 120, 210, 90, 210]).length, 0);
  const moved = transformStroke(STAMP, { dx: 10, dy: 20 });
  assert.deepEqual(moved.p, [110, 120, 0, 310, 220, 0]);
  const bigger = transformStroke(STAMP, { scale: 2, ox: 100, oy: 100 });
  assert.deepEqual([bigger.p, bigger.w, bigger.src], [[100, 100, 0, 500, 300, 0], 1, "one"]);
  assert.equal(selectionBounds([{ ...STAMP }]).x1, 300);
});

test("both erasers leave a kind that has no eraser of its own", () => {
  for (const stroke of [{ ...STAMP }, { ...TEXT }]) {
    const [x, y] = stroke.p;
    assert.equal(strokeHit(stroke, x, y, 20), false);
    assert.equal(eraseKind(stroke, x, y, x + 5, y, 20), null);
  }
  assert.equal(eraseKind({ ...INK }, 0, 0, 5, 0, 20), "bite");
});

test("a field every kind may carry is sent, compared and kept when the thing is resized", () => {
  COMMON.push("grp");
  try {
    for (const stroke of [INK, STAMP, TEXT]) {
      const grouped = { ...stroke, grp: "g1" };
      assert.equal(plainStroke(grouped).grp, "g1");
      assert.equal("grp" in plainStroke(stroke), false);
      assert.equal(sameExtras(stroke, grouped), false);
      assert.equal(transformStroke(grouped, { scale: 2, ox: 0, oy: 0 }).grp, "g1");
    }
  } finally {
    COMMON.pop();
  }
});

test("ink and text keep their own fields and nothing of each other's", () => {
  assert.equal(kindOf(INK).traced, true);
  assert.deepEqual(Object.keys(plainStroke({ ...INK, cut: 1, m: [[8, 1, 1, 2, 2]], tip: 6, src: "no" })), [
    "id", "tool", "color", "w", "p", "n", "dev", "cut", "m", "tip",
  ]);
  assert.deepEqual(plainStroke({ ...TEXT, src: "no" }), TEXT);
});

const PHOTO = {
  id: "p", tool: "photo", color: "#e03131", w: 300, p: [0, 0, 0, 90, 90, 0], n: 4, dev: "ipad",
  src: "assets/1.png", crop: [0, 0.25, 1, 1], alt: null, flip: false, turn: 0, edit: { light: 0.5, steps: [] },
};

test("a kind only a later version has keeps every field and cannot be picked or erased", () => {
  assert.deepEqual(plainStroke({ ...PHOTO, _bbox: {}, _path: 1 }), PHOTO);
  assert.deepEqual(plainStroke(transformStroke(PHOTO, { dx: 10, dy: 0 })), { ...PHOTO, p: [10, 0, 0, 100, 90, 0] });
  assert.deepEqual(strokeBBox({ ...PHOTO }), { x0: 0, y0: 0, x1: 90, y1: 90, r: 0 });
  assert.deepEqual(lassoPick([{ ...PHOTO }], [-10, -10, 200, -10, 200, 200, -10, 200]), []);
  assert.equal(strokeHit({ ...PHOTO }, 45, 45, 20), false);
  assert.equal(eraseKind({ ...PHOTO }, 45, 45, 50, 50, 20), null);
  assert.equal(sameExtras(PHOTO, { ...PHOTO, _bbox: {} }), true);
  assert.equal(sameExtras(PHOTO, { ...PHOTO, edit: { light: 0.6, steps: [] } }), false);
  drawStroke(null, { ...PHOTO }); // 不碰画布
});

test("an unknown tool with no fields of its own is still a pen", () => {
  assert.equal(kindOf({ ...INK, tool: "crayon", _bbox: {} }), kindOf(INK));
});

test("a copy that lost its own fields is not the same as the whole one, whichever comes first", () => {
  const { src, crop, alt, flip, turn, edit, ...bare } = PHOTO;
  assert.equal(sameExtras(PHOTO, bare), false);
  assert.equal(sameExtras(bare, PHOTO), false);
  // 登记过的种类也一样：另一份的字段按它自己那一种算
  assert.equal(sameExtras({ ...INK }, { ...TEXT }), false);
  assert.equal(sameExtras({ ...TEXT }, { ...INK }), false);
  assert.equal(sameExtras({ ...PHOTO }, { ...PHOTO, edit: { steps: [], light: 0.5 } }), true);
});

test("whatever a later version keeps in m and cut is sent back as it came", () => {
  for (const m of [[[8, 1, 1, 2, 2]], [], "x", { soft: [1, 2] }, null]) {
    const odd = { ...PHOTO, m, cut: 9 };
    assert.deepEqual(plainStroke(odd), odd);
    assert.equal(sameExtras(odd, { ...odd, m: [[9, 1, 1, 2, 2]] }), false);
    const { op } = carry({ op: "restore", strokes: [odd] }, null, [{ from: "a", to: "b", at: -100, dy: 10 }], () => null);
    assert.deepEqual(op.strokes[0].p, [0, 10, 0, 90, 100, 0]);
    assert.deepEqual(op.strokes[0].cut, 9);
    if (typeof m === "string" || !Array.isArray(m)) assert.deepEqual(op.strokes[0].m, m);
  }
});
