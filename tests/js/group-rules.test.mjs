// 分组的规则（whiteboard/web/static/js/group-rules.js）：写在图上的一笔进不进组。
import assert from "node:assert/strict";
import { test } from "node:test";

import { groupTags, groupingOf, homeOf, regrouped, runOn } from "../../whiteboard/web/static/js/group-rules.js";

const line = (...xy) => ({ p: xy.flatMap(([x, y]) => [x, y, 0.5]) });
const PICTURE = { id: "low", n: 1, box: { x0: 0, y0: 0, x1: 100, y1: 100 } };
const ABOVE = { id: "top", n: 2, box: { x0: 50, y0: 0, x1: 150, y1: 100 } };

test("a stroke belongs to the picture that holds half of its length", () => {
  assert.equal(homeOf(line([20, 50], [80, 50]), [PICTURE]), "low");
  assert.equal(homeOf(line([60, 50], [135, 50]), [PICTURE]), "low");
  assert.equal(homeOf(line([70, 50], [160, 50]), [PICTURE]), null);
  // 慢的那一头采样点挤成一堆，不能多算
  const slow = line(...Array.from({ length: 200 }, (_, i) => [90 + i / 100, 50]), [300, 50]);
  assert.equal(homeOf(slow, [PICTURE]), null);
  assert.equal(homeOf(line([20, 20]), [PICTURE]), "low");
});

test("the topmost of several pictures counts", () => {
  assert.equal(homeOf(line([55, 50], [95, 50]), [ABOVE, PICTURE]), "top");
  assert.equal(homeOf(line([5, 50], [45, 50]), [ABOVE, PICTURE]), "low");
});

const ink = (id, home, x, from) => ({ id, home, box: { x0: x, y0: 0, x1: x + 20, y1: 20 }, from, to: from + 100 });
const written = (...inks) => inks.reduce((run, one) => runOn(run, one, 1), null);

test("strokes written in one go are judged together by the majority", () => {
  assert.equal(written(ink("a", "low", 60, 0), ink("b", "low", 70, 300), ink("c", null, 90, 600)).home, "low");
  assert.equal(written(ink("a", null, 60, 0), ink("b", null, 70, 300), ink("c", "low", 90, 600)).home, null);
  assert.equal(written(ink("a", "low", 60, 0), ink("b", null, 70, 300)).home, null, "对半时宁可漏");
});

test("a pause, a gap or a bigger mark starts over", () => {
  assert.deepEqual(written(ink("a", null, 60, 0), ink("b", "low", 70, 1200)).inks.map(({ id }) => id), ["b"]);
  assert.equal(written(ink("a", null, 200, 0), ink("b", "low", 60, 300)).home, "low");
  const circle = { id: "o", home: "low", box: { x0: 0, y0: 0, x1: 130, y1: 60 }, from: 0, to: 100 };
  const note = ink("n", null, 135, 300);
  assert.deepEqual(runOn(runOn(null, circle, 1), note, 1).inks, [note]);
});

test("grouping takes whole groups along, so there is one level", () => {
  const strokes = [{ id: "a", grp: "g" }, { id: "b", grp: "g" }, { id: "c" }, { id: "d" }];
  assert.deepEqual(groupTags(strokes, [strokes[0], strokes[2]], "new").map(({ id }) => id), ["a", "b", "c"]);
  assert.equal(groupingOf([strokes[0], strokes[1]]), "ungroup");
  assert.equal(groupingOf([strokes[1], strokes[2]]), "group");
  assert.equal(groupingOf([strokes[2], strokes[3]]), "group");
  assert.equal(groupingOf([strokes[0]]), "");
});

test("copies form a group of their own and are not locked", () => {
  let n = 0;
  const made = regrouped([{ id: 1, grp: "g", lock: 1 }, { id: 2, grp: "g" }, { id: 3, grp: "alone" }], () => `new${(n += 1)}`);
  assert.deepEqual(made, [{ id: 1, grp: "new1" }, { id: 2, grp: "new1" }, { id: 3 }]);
});
