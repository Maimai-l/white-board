// local-preview.js：拖着、裁着的东西原来是什么样，做到一半内容从外面变了时以谁为准。

import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

import { BoardState } from "../../packages/inksync/inksync/web/boardstate.js";

// 白板的模块按网址引用 /inksync/…，这里换成仓库里的文件
const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
register(
  "data:text/javascript," +
    encodeURIComponent(
      `export const resolve = (name, context, next) => next(name.startsWith("/inksync/") ? ${JSON.stringify(web)} + name.slice(9) : name, context);`
    )
);

const { LocalPreview } = await import("../../whiteboard/web/static/js/local-preview.js");

const ink = (id, x, more = {}) => ({ id, tool: "pen", color: "#000000", w: 2, p: [x, 0, 0.5, x + 10, 0, 0.5], ...more });
const at = (state, id) => state.byId.get(id).p[0];

function dragging(...ids) {
  const state = new BoardState();
  state.reset({ id: "b" }, [ink("a", 0), ink("b", 100)]);
  const held = new LocalPreview({ state });
  held.hold(ids);
  held.show(held.bases().map((one) => ({ ...one, p: one.p.map((v, i) => (i % 3 === 0 ? v + 50 : v)) })));
  return { state, held };
}

test("letting go puts back what was there", () => {
  const { state, held } = dragging("a", "b");
  assert.deepEqual([at(state, "a"), at(state, "b")], [50, 150]);
  assert.deepEqual(held.disturbed(), { gone: [], changed: [], again: [] });
  held.restore();
  assert.deepEqual([at(state, "a"), at(state, "b")], [0, 100]);
  assert.deepEqual(held.bases(), []);
});

test("what somebody else changed meanwhile is neither shown over nor put back", () => {
  const { state, held } = dragging("a", "b");
  state.update([ink("a", 700)]);
  held.show([ink("a", 60)]);
  assert.equal(at(state, "a"), 700);
  held.restore();
  assert.deepEqual([at(state, "a"), at(state, "b")], [700, 100]);
});

test("a change made in place counts: the eraser on another device sets the mask on the same object", () => {
  const { state, held } = dragging("a");
  state.byId.get("a").m = [[1, 2, 3]];
  const { changed } = held.disturbed();
  assert.deepEqual(changed.map(([, now]) => now.m), [[[1, 2, 3]]]);
  held.restore();
  assert.ok(state.byId.get("a").m, "擦掉的又回来了");
  assert.equal(at(state, "a"), 0, "别的设备擦了一块，拖到一半的位置留在了板上");
});

test("the same board fetched again is no change, and the gesture can go on", () => {
  const { state, held } = dragging("a");
  state.reset({ id: "b" }, [ink("a", 0, { n: 7, dev: "mac" }), ink("b", 100)]);
  assert.deepEqual(held.disturbed(), { gone: [], changed: [], again: ["a"] });
  held.show([ink("a", 60)]);
  assert.equal(at(state, "a"), 60);
  held.restore();
  assert.equal(at(state, "a"), 0);
});

test("places rounded by the server are no change, a real move is", () => {
  const { state, held } = dragging("a");
  state.reset({ id: "b" }, [ink("a", 0.06, { n: 7 }), ink("b", 100)]);
  assert.deepEqual(held.disturbed(), { gone: [], changed: [], again: ["a"] });
  state.reset({ id: "b" }, [ink("a", 1, { n: 7 }), ink("b", 100)]);
  assert.equal(held.disturbed().changed.length, 1);
});

test("the final stacking number arriving with the receipt is no change", () => {
  const { state, held } = dragging("a");
  state.add([ink("a", 0, { n: 40 })]);
  assert.deepEqual(held.disturbed(), { gone: [], changed: [], again: [] });
});

test("a board with other content, or without the item", () => {
  const { state, held } = dragging("a", "b");
  state.reset({ id: "b" }, [ink("b", 300)]);
  const { gone, changed } = held.disturbed();
  assert.deepEqual(gone, ["a"]);
  assert.deepEqual(changed.map(([was, now]) => [was.p[0], now.p[0]]), [[100, 300]]);
  held.restore();
  assert.deepEqual([...state.byId.keys()], ["b"]);
  assert.equal(at(state, "b"), 300);
});

test("grouping, ungrouping or locking on another device does not interrupt the gesture, and is not undone by it", () => {
  const { state, held } = dragging("a", "b");
  state.mark([{ id: "a", grp: "g" }, { id: "b", lock: 1 }]);
  assert.deepEqual(held.disturbed(), { gone: [], changed: [], again: [] });
  held.show(held.bases().map((one) => ({ ...one, p: one.p.map((v, i) => (i % 3 === 0 ? v + 80 : v)) })));
  assert.deepEqual([at(state, "a"), state.byId.get("a").grp, state.byId.get("b").lock], [80, "g", 1]);
  held.restore();
  assert.deepEqual([at(state, "a"), state.byId.get("a").grp, state.byId.get("b").lock], [0, "g", 1]);
});
