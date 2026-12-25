// 形状识别里「先线后头」那一段（input-shape.js）：接着写好几笔，哪几笔合成箭头，哪几笔各是各的。
//
// 画布用最小的替身，笔画是 shape-samples.mjs 造的。真的页面上的行为在 tests/e2e/test_shape_kinds.py。

import assert from "node:assert/strict";
import { test } from "node:test";

import { installShape } from "../../packages/inksync/inksync/web/input-shape.js";
import { draw, random, twoStrokes } from "./shape-samples.mjs";

class Pad {
  constructor() {
    this.count = 0;
    this.board = new Map();
    this.trail = [];
    this.shapeLines = true;
    this.renderer = { hidden: new Set(), requestFull() {} };
    this.viewport = { scale: 1 };
  }

  getStroke(id) {
    return this.board.get(id);
  }

  /** 写一笔，``held``：最后停住。返回变成了什么图形，没变是 null。 */
  write(points, held) {
    const p = points.flatMap(([x, y]) => [x, y, 0.3]);
    const stroke = { id: `s${++this.count}`, tool: "pen", color: "#000", w: 3, p };
    const state = { stroke, penAt: p.slice(-3, -1), sp: 0.3, shape: null, eaten: [], pauseChecked: null };
    if (held) this.tryShape(state, 1);
    if (!state.shape) this.joinLifted(state);
    const done = state.shape ? this.shapeStroke(state) : stroke;
    this.board.set(done.id, done);
    for (const { stroke: used } of state.eaten) this.board.delete(used.id);
    this.remember(done, state.shape ? state : null);
    return state.shape?.type ?? null;
  }
}
installShape(Pad.prototype);

const dist = ([p, q]) => Math.hypot(p[0] - q[0], p[1] - q[1]);
const sides = (corners) => corners.map((p, i) => [p, corners[(i + 1) % corners.length]]);

/** 用直线一条条拼起来的图：每条边画完停一下。 */
const FIGURES = {
  triangle(rng) {
    const w = rng.between(120, 400);
    return sides([[100, 400], [100 + w, 400], [100 + w * rng.between(0, 1), 400 - w * rng.between(0.3, 1.1)]]);
  },
  parallelogram(rng) {
    const w = rng.between(150, 400);
    const h = w * rng.between(0.3, 0.7);
    const k = h * rng.between(0.3, 1);
    return sides([[100 + k, 100], [100 + k + w, 100], [100 + w, 100 + h], [100, 100 + h]]);
  },
  trapezoid(rng) {
    const w = rng.between(150, 400);
    const h = w * rng.between(0.3, 0.6);
    const k = h * rng.between(0.3, 1);
    return sides([[100, 100 + h], [100 + w, 100 + h], [100 + w - k, 100], [100 + k, 100]]);
  },
  // 先底边，再两条短的斜边：各接在底边的一头，也是一左一右，但不在同一端
  "base and two short legs"(rng) {
    const w = rng.between(150, 350);
    const l = w * rng.between(0.12, 0.4);
    const [dx, dy] = [l * 0.8, l * 0.6];
    return [[[100, 400], [100 + w, 400]], [[100 + w, 400], [100 + w - dx, 400 - dy]], [[100, 400], [100 + dx, 400 - dy]]];
  },
  angle(rng) {
    const w = rng.between(120, 350);
    const v = w * rng.between(0.3, 1);
    const a = rng.between(0.35, 1.3);
    return [[[100, 400], [100 + w, 400]], [[100, 400], [100 + v * Math.cos(a), 400 - v * Math.sin(a)]]];
  },
};

for (const [name, figure] of Object.entries(FIGURES)) {
  // 第一条总要停住变直，后面的停不停都一样
  for (const held of [true, false]) {
    test(`${name} put together from straight lines has no arrow in it, ${held ? "" : "no "}pauses`, () => {
      const rng = random(3);
      for (let i = 0; i < 600; i++) {
        const pad = new Pad();
        const got = figure(rng).map((side, k) => pad.write(draw(rng, side, dist(side) * 0.015), held || k === 0));
        assert.ok(!got.includes("arrow"), `第 ${i} 个：${got}`);
      }
    });
  }
}

test("two barbs make an arrow whether or not the pen pauses on them", (t) => {
  for (const held of [[false, false], [true, false], [false, true], [true, true]]) {
    const rng = random(7);
    const n = 400;
    let joined = 0;
    for (let i = 0; i < n; i++) {
      const { shaft, head } = twoStrokes(rng, "barbs");
      const pad = new Pad();
      assert.equal(pad.write(draw(rng, [shaft.a, shaft.b], 3), true), "line");
      assert.notEqual(pad.write(head[0], held[0]), "arrow", "一撇就合成了");
      if (pad.write(head[1], held[1]) === "arrow" && pad.board.size === 1) joined += 1;
    }
    t.diagnostic(`停住 ${held}: ${joined}/${n}`);
    assert.ok(joined >= n * 0.94, `停住 ${held}：${joined}/${n}`);
  }
});
