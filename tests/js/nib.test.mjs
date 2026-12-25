// 笔尖扫过的地方都要有墨：钢笔、马克笔是圆笔尖，荧光笔是竖着放的扁笔尖。
//
// 屏幕上按 nonzero 填充轮廓，绕向相反的两块会抵消成一个洞，所以这里直接算每个点的绕数。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  inkAlpha,
  inkBlend,
  strokeBBox,
  strokeHit,
  strokeOutline,
  strokeRadius,
  strokeSweep,
} from "../../packages/inksync/inksync/web/stroke.js";
import { outline } from "../../packages/inksync/inksync/web/shape-fit.js";
import { getStrokePoints } from "../../packages/inksync/inksync/web/vendor/perfect-freehand.js";

const file = new URL("../fixtures/outlines/samples.json", import.meta.url);
const { cases } = JSON.parse(readFileSync(file, "utf8"));
const strokeOf = (sample) => ({ id: "x", color: "#fed031", ...sample });
const highlight = (p, w = 30) => ({ id: "h", tool: "highlighter", color: "#fed031", w, p });

/** 一圈点围着 (x, y) 绕了几圈。 */
function winding(polygon, x, y) {
  let turns = 0;
  polygon.forEach(([ax, ay], i) => {
    const [bx, by] = polygon[(i + 1) % polygon.length];
    if (ay <= y === by <= y) return;
    const side = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    if (by > ay ? side > 0 : side < 0) turns += by > ay ? 1 : -1;
  });
  return turns;
}

/** 轮廓点连成曲线（和 stroke.js 一样，穿过相邻两点的中点），每段取几个点。 */
function curveOf(pts) {
  const out = [pts[0]];
  let from = pts[0];
  for (let i = 1; i + 1 < pts.length; i++) {
    const c = pts[i];
    const to = [(c[0] + pts[i + 1][0]) / 2, (c[1] + pts[i + 1][1]) / 2];
    for (const t of [0.25, 0.5, 0.75, 1]) {
      const u = 1 - t;
      out.push([0, 1].map((k) => u * u * from[k] + 2 * u * t * c[k] + t * t * to[k]));
    }
    from = to;
  }
  return out;
}

const ROUND = ["turn-back", "sharp-corners", "one-point-each-way", "loop-smaller-than-the-nib", "tap", "recorded-fast", "recorded-hook"];

for (const name of ROUND) {
  test(`圆笔尖经过的地方都有墨，中间没有洞：${name}`, () => {
    const stroke = strokeOf(cases.find((one) => one.name === name));
    const shape = curveOf(strokeOutline(stroke));
    const { p, tool, w } = stroke;
    let missing = 0;
    let checked = 0;
    // 笔尖走的是平滑之后的路径，粗细是那里的压感；轮廓连成穿过中点的曲线，中心线也一样
    const samples = [];
    for (let i = 0; i < p.length; i += 3) samples.push([p[i], p[i + 1], strokeRadius(tool, w, p[i + 2])]);
    const way = getStrokePoints(samples, { size: 1, streamline: 0.5, last: true });
    for (let i = 0; i < way.length; i++) {
      const before = way[Math.max(0, i - 1)].point;
      const after = way[Math.min(way.length - 1, i + 1)].point;
      const inner = i > 0 && i + 1 < way.length;
      const point = way[i].point.map((v, k) => (inner ? (before[k] + 6 * v + after[k]) / 8 : v));
      const r = way[i].pressure / 2;
      for (let k = 0; k < 12; k++) {
        const a = (k * Math.PI) / 6 + 0.01;
        checked += 1;
        if (!winding(shape, point[0] + r * Math.cos(a), point[1] + r * Math.sin(a))) missing += 1;
      }
    }
    assert.ok(missing <= checked * 0.01, `${checked} 处里有 ${missing} 处没有墨`);
  });
}

test("原路折回去的地方，笔画外侧是完整的圆，没有疙瘩", () => {
  // 右端折回来，偏一点角度；折点是 (100, 0)，半径 10
  const p = [];
  for (let i = 0; i <= 20; i++) p.push(i * 5, 0, 1);
  for (let i = 1; i <= 20; i++) p.push(100 - i * 5, i * 1.5, 1);
  const shape = curveOf(strokeOutline({ id: "x", tool: "marker", color: "#000", w: 20, p }));
  const tip = Math.max(...shape.map(([x]) => x));
  for (let a = -80; a <= 80; a += 10) {
    const at = (r) => winding(shape, tip - 10 + r * Math.cos((a * Math.PI) / 180), r * Math.sin((a * Math.PI) / 180));
    assert.ok(at(8.8), `${a}° 方向上缺墨`);
    if (a < 60) assert.equal(at(11.5), 0, `${a}° 方向上凸出来`);
  }
});

const inSweep = (runs, x, y) => runs.map((run) => run.some((polygon) => winding(polygon, x, y) !== 0));

test("点一个点：大小看最重的那一下，不看落笔和抬笔", () => {
  const dot = strokeBBox({ id: "d", tool: "pen", color: "#000", w: 13, p: [0, 0, 0.004, 0.4, 0.3, 0.12, 1.2, 0.9, 0.01] });
  assert.ok(dot.y1 - dot.y0 >= 2 * strokeRadius("pen", 13, 0.12) - 0.1, JSON.stringify(dot));
});

test("还没有点的笔画不出错：对端刚落笔时就是这样", () => {
  for (const tool of ["pen", "marker", "highlighter"]) {
    const empty = { id: "e", tool, color: "#000", w: 13, p: [] };
    assert.deepEqual(tool === "highlighter" ? strokeSweep(empty) : strokeOutline(empty), []);
    strokeBBox({ ...empty });
  }
});

test("点特别多、来回特别乱的荧光笔也算得出来", () => {
  const p = [];
  for (let i = 0; i < 20000; i++) p.push(300 * Math.sin(i * 2.1), 300 * Math.cos(i * 1.3), 0.5);
  assert.ok(strokeBBox(highlight(p, 12)).x1 > 200);
});

test("荧光笔竖着放：横着画是粗的，竖着画是细的", () => {
  const across = strokeBBox(highlight([0, 0, 0.5, 50, 0, 0.5, 100, 0, 0.5]));
  assert.ok(Math.abs(across.y1 - across.y0 - 30) < 0.5, JSON.stringify(across));
  const down = strokeBBox(highlight([0, 0, 0.5, 0, 50, 0.5, 0, 100, 0.5]));
  const thickness = down.x1 - down.x0;
  assert.ok(thickness > 6 && thickness < 9, String(thickness));
});

test("荧光笔往回涂叠成两层，一直往前走只有一层", () => {
  const there = Array.from({ length: 20 }, (_, i) => [i * 8, i % 2, 0.5]);
  const back = Array.from({ length: 20 }, (_, i) => [152 - i * 8, 6, 0.5]);
  assert.equal(strokeSweep(highlight(there.flat())).length, 1);
  const runs = strokeSweep(highlight([...there, ...back].flat()));
  assert.deepEqual(inSweep(runs, 80, 3), [true, true]);
  assert.deepEqual(inSweep(runs, 80, 18.5), [false, true]);
});

test("荧光笔的橡皮命中看笔尖的形状", () => {
  const down = highlight([0, 0, 0.5, 0, 50, 0.5, 0, 100, 0.5]);
  assert.ok(strokeHit(down, 0, 50, 1));
  assert.ok(!strokeHit(down, 9, 50, 1), "竖线只有 8 宽，旁边 9 个单位的地方没有墨");
});

test("荧光笔画的规整图形用圆笔尖，橡皮命中也按圆笔尖算", () => {
  // 40 宽的笔画一个矩形，四条边都是 20 粗：离边 10 以内有墨
  const box = highlight(outline({ type: "rect", x: 150, y: 100, w: 300, h: 200, r: 0 }, { flat: true }).flatMap((q) => [...q, 0.5]), 40);
  for (const [x, y, dx, dy] of [[150, 0, 0, -1], [150, 200, 0, 1], [0, 100, -1, 0], [300, 100, 1, 0]]) {
    assert.ok(strokeHit(box, x + dx * 9, y + dy * 9, 1), `(${x}, ${y}) 边上的墨擦不到`);
    for (const away of [13, -13]) {
      assert.ok(!strokeHit(box, x + dx * away, y + dy * away, 1), `(${x}, ${y}) 旁边没有墨的地方也算擦到了`);
    }
  }
});

test("荧光笔深颜色更淡，深色纸上换一种混色", () => {
  const of = (color) => inkAlpha({ tool: "highlighter", color });
  assert.equal(of("#fed031"), 0.8);
  assert.equal(of("#000000"), 0.3);
  assert.equal(inkBlend({ tool: "highlighter" }, false), "darken");
  assert.equal(inkBlend({ tool: "highlighter" }, true), "lighten");
  assert.equal(inkBlend({ tool: "pen" }, true), "source-over");
});
