// 形状识别拿公开的真人笔画量（tests/fixtures/strokes，来源和抽法写在那里的 README）。
//
// tune 是调门槛时用的，check 是另外一批人画的，两份都要过。造的笔画在 shape-fit.test.mjs。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { gunzipSync } from "node:zlib";

import { recognize } from "../../packages/inksync/inksync/web/shape-fit.js";

function load(name) {
  const text = gunzipSync(readFileSync(new URL(`../fixtures/strokes/${name}.jsonl.gz`, import.meta.url))).toString("utf8");
  return text.trim().split("\n").map((line) => {
    const { d, ...stroke } = JSON.parse(line);
    const n = d.split(" ").map(Number);
    const points = [[0, 0, 0]];
    for (let i = 0; i < n.length; i += 3) points.push(points.at(-1).map((v, k) => v + n[i + k]));
    return { ...stroke, points };
  });
}
const SETS = { tune: load("tune"), check: load("check") };

/** 每隔 ``ms`` 毫秒一个点，长边 ``size`` 像素。比原来密的，中间补上。 */
function drawn({ points }, size, ms = 16) {
  const out = [points[0]];
  for (let i = 1; i < points.length; i++) {
    const [p, q] = [points[i - 1], points[i]];
    if (ms < 16) out.push(p.map((v, k) => (v + q[k]) / 2), q);
    else if (q[2] - out.at(-1)[2] >= ms || i === points.length - 1) out.push(q);
  }
  return out.map(([x, y]) => [Math.round((x * size * 2) / 255) / 2, Math.round((y * size * 2) / 255) / 2]);
}

const kind = (points) => recognize(points, { width: 3 })?.type ?? "none";

function count(list, make) {
  const counts = {};
  for (const stroke of list) {
    const got = kind(make(stroke));
    counts[got] = (counts[got] ?? 0) + 1;
  }
  return counts;
}

// 每种图形至少认出多少：不许比这低，不是目标（量全部数据的结果在 037 的进展里）。每类只有几十笔，差一笔就是两个多
// 百分点。qd 的方和三角有没画完的、画成别的样子的，didi 的 arrow1 有两成没有头或者从尖起笔
const SHAPES = [
  ["qd", "circle", "ellipse", 0.92],
  ["qd", "square", "rect", 0.8],
  ["qd", "triangle", "triangle", 0.75],
  ["qd", "line", "line", 0.93],
  ["didi", "oval", "ellipse", 0.9],
  ["didi", "box", "rect", 0.8],
  ["didi", "diamond", "quad", 0.7],
  ["didi", "parallelogram", "quad", 0.75],
  ["didi", "arrow1", "arrow", 0.5],
];
// 平板的浏览器一帧才给一个点，写得快的时候隔 33 毫秒
const WAYS = [[80, 16], [160, 8], [160, 16], [160, 33], [320, 16]];

for (const [name, strokes] of Object.entries(SETS)) {
  for (const [from, what, want, least] of SHAPES) {
    test(`${name}: ${from} ${what} drawn by people is recognized`, (t) => {
      const list = strokes.filter((s) => s.from === from && s.kind === what);
      for (const [size, ms] of WAYS) {
        const counts = count(list, (s) => drawn(s, size, ms));
        t.diagnostic(`${size} px, ${ms} ms: ${JSON.stringify(counts)}`);
        const { [want]: right = 0, none = 0, line = 0, ...wrong } = counts;
        assert.ok(right >= list.length * least, `${size} px, ${ms} ms: ${JSON.stringify(counts)}`);
        // 变错比没变糟：认成别的图形的，比没认出来的还要少得多
        const most = list.length * (want === "rect" ? 0.1 : 0.05);
        assert.ok(Object.values(wrong).reduce((a, b) => a + b, 0) <= most, `${size} px, ${ms} ms: ${JSON.stringify(wrong)}`);
      }
    });
  }

  test(`${name}: squiggles, zigzags and stars never turn into a closed shape`, () => {
    const list = strokes.filter((s) => ["squiggle", "zigzag", "star"].includes(s.kind));
    for (const [size, ms] of WAYS) {
      const { none = 0, line = 0, ...rest } = count(list, (s) => drawn(s, size, ms));
      assert.ok(none + line >= list.length - 1, `${size} px, ${ms} ms: ${JSON.stringify(rest)}`);
      assert.ok(line <= 1, `${size} px, ${ms} ms: ${line} lines`);
    }
  });

  test(`${name}: handwriting stays as written, from normal size to six times that`, (t) => {
    // 直线和写得大的圆字母本来就是那个样子
    const letters = strokes.filter((s) => s.kind === "letter");
    const round = /^[0oOQóòöÓÒºª°%]$/;
    for (const [zoom, most, intervals] of [[1, 0, [16]], [2, 2, [16]], [4, 3, [8, 16, 33]], [6, 5, [16]]]) {
      for (const ms of intervals) {
        const wrong = [];
        for (const s of letters) {
          const got = kind(drawn(s, s.high * zoom, ms));
          if (got === "none" || got === "line" || (got === "ellipse" && round.test(s.text))) continue;
          wrong.push(`${s.text}→${got}`);
        }
        if (wrong.length) t.diagnostic(`${zoom}x, ${ms} ms: ${wrong.join(" ")}`);
        assert.ok(wrong.length <= most, `${zoom}x, ${ms} ms: ${wrong.join(" ")}`);
      }
    }
    const words = strokes.filter((s) => s.kind === "text");
    for (const size of [30, 60, 120]) {
      const { none = 0, line = 0, ellipse = 0, ...rest } = count(words, (s) => drawn(s, size));
      assert.ok(none + line + ellipse >= words.length - 1, `${size} px: ${JSON.stringify(rest)}`);
    }
  });
}
