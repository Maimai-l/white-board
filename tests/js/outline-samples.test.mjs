// 笔迹轮廓的标准样例，屏幕这一边：stroke.js 画出来的必须和 tests/fixtures/outlines/samples.json 一样。
//
// 同一份样例也用来测导出（tests/test_outline_parity.py）和以后的原生实现。这里红了，说明屏幕上的
// 笔迹变了样，已经写好的白板打开也会跟着变。不要重新生成样例，见样例旁边的 make.py。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { TOOLS, strokeOutline, strokePaths, strokeSweep } from "../../packages/inksync/inksync/web/stroke.js";

const file = new URL("../fixtures/outlines/samples.json", import.meta.url);
const { cases, tolerance, tools } = JSON.parse(readFileSync(file, "utf8"));

const strokeOf = ({ tool, w, cut, tip, p }) => ({ id: "x", color: "#000000", tool, w, cut, tip, p });

function assertClose(got, want, what) {
  assert.equal(got.length, want.length, `${what}：${got.length} 个数，应该是 ${want.length} 个`);
  want.forEach((v, i) => assert.ok(Math.abs(got[i] - v) <= tolerance, `${what}：${got[i]}，应该是 ${v}`));
}

for (const sample of cases) {
  test(`标准样例 ${sample.name}：屏幕上的轮廓没有变`, () => {
    if (sample.sweep) {
      const sweep = strokeSweep(strokeOf(sample));
      const shape = (runs) => runs.map((polygons) => polygons.map((points) => points.length));
      assert.deepEqual(shape(sweep), shape(sample.sweep), "几层、每层几个多边形、各几个点");
      assertClose(sweep.flat(3), sample.sweep.flat(3), "坐标");
      return;
    }
    const outline = strokeOutline(strokeOf(sample));
    assert.equal(outline.length, sample.outline.length, "轮廓的点数");
    sample.outline.forEach((point, i) => assertClose(outline[i], point, `第 ${i} 个点`));
  });
}

test("轮廓点连成路径的方法和标准样例一样", (t) => {
  // node 里没有 Path2D，用一个只记下调用的替身
  globalThis.Path2D = class {
    cmds = [];
    moveTo(...v) {
      this.cmds.push(["M", ...v]);
    }
    quadraticCurveTo(...v) {
      this.cmds.push(["Q", ...v]);
    }
    closePath() {
      this.cmds.push(["Z"]);
    }
  };
  t.after(() => delete globalThis.Path2D);
  const drawn = cases.filter((sample) => sample.path);
  assert.ok(drawn.length);
  for (const sample of drawn) {
    const [{ cmds }] = strokePaths(strokeOf(sample));
    assert.deepEqual(cmds.map((c) => c[0]), sample.path.map((c) => c[0]), sample.name);
    cmds.forEach((cmd, i) => assertClose(cmd.slice(1), sample.path[i].slice(1), `${sample.name} 第 ${i} 段`));
  }
});

test("各种笔的不透明度和标准样例一样", () => {
  assert.deepEqual(Object.fromEntries(Object.entries(TOOLS).map(([k, v]) => [k, { alpha: v.alpha }])), tools);
});
