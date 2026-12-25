// 笔的采样怎么变成笔迹：用网页自己的 input.js 算出标准答案，存成 pen.json，给 PenTests.swift 对照。
//
//     node native-canvas/Tests/fixtures/pen.mjs            # 重新生成
//     node native-canvas/Tests/fixtures/pen.mjs --check    # 只核对：网页的规则改了、答案旧了就失败
//
// 采样走外壳交给网页的那条路（receiveShell）：Pencil 的原始数据、力度更新、预测点都在里面。

import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const web = new URL("../../../packages/inksync/inksync/web/", import.meta.url);
const stage = { addEventListener() {}, contains: () => true, setPointerCapture() {}, releasePointerCapture() {},
  getBoundingClientRect: () => ({ left: 0, top: 0 }) };
Object.assign(globalThis, { window: globalThis, addEventListener() {}, getSelection: () => null });
globalThis.document = { elementFromPoint: () => stage, getElementById: () => null, addEventListener() {} };
const { InputController } = await import(new URL("input.js", web));
const { Viewport } = await import(new URL("viewport.js", web));

let seed = 7;
const random = () => ((seed = (seed * 48271) % 2147483647) / 2147483647);
const round = (v) => Math.round(v * 1e6) / 1e6;

/** 像手写的一笔：240 次每秒的采样，一批几个，力度先是估计值、晚几批再更新。 */
function batches({ count, jitter = 0, silent = false, still = 0 }) {
  const out = [];
  let [x, y, angle, force] = [100 + random() * 300, 100 + random() * 300, random() * 6, 0.02];
  let time = 5;
  const all = [];
  for (let i = 0; i < count + still; i++) {
    angle += (random() - 0.5) * 0.6;
    const step = i < count ? 0.4 + random() * 4 : 0;
    x += Math.cos(angle) * step + (random() - 0.5) * jitter;
    y += Math.sin(angle) * step + (random() - 0.5) * jitter;
    force = Math.max(0, Math.min(0.3, force + (random() - 0.48) * 0.012));
    time += 1 / 240;
    const f = silent || (i > 6 && random() < 0.05) ? 0 : force * 4.166;
    all.push({ t: round(time), x: round(x), y: round(y), f: round(f), fmax: 4.166, alt: round(0.6 + random() * 0.9), az: 0 });
  }
  let at = 0;
  let late = [];
  while (at < all.length) {
    const take = Math.min(all.length - at, at === 0 ? 1 : 1 + Math.floor(random() * 4));
    const samples = all.slice(at, at + take).map((s, i) => {
      const n = at + i;
      const ph = n === 0 ? "down" : n === all.length - 1 ? "up" : "move";
      return { ...s, id: 1, ph, k: "real", ui: n % 2 ? n : null, est: n % 2 ? ["force"] : [] };
    });
    at += take;
    const updates = late;
    late = samples.filter((s) => s.ui !== null).map((s) => ({ ui: s.ui, f: round(s.f * (0.8 + random() * 0.4)), alt: s.alt, az: 0 }));
    const next = all.slice(at, at + 3).map(({ t, x: px, y: py, f, fmax, alt, az }) => ({ t, x: px, y: py, f, fmax, alt, az }));
    out.push({ samples, updates, pred: next.length ? { id: 1, samples: next } : null });
  }
  return out;
}

function run({ tool, width, view, limits, input }) {
  const viewport = new Viewport();
  [viewport.scale, viewport.x, viewport.y] = view;
  let live = null;
  let done = null;
  const controller = new InputController({
    stage, viewport, renderer: { setLive: (_, stroke) => (live = stroke) },
    getTool: () => ({ tool, color: "#1b1b1f", width }),
    getLimits: () => limits,
    hooks: { onStrokeStart() {}, onLivePoints() {}, onStrokeEnd: (stroke) => (done = stroke) },
    strokePrefix: "x", device: "x",
  });
  controller.setShell({ active: true, version: "x", bridge: 1 });
  const shown = [];
  for (const batch of input) {
    controller.receiveShell(batch);
    if (!done) shown.push(live.p.map(round));
  }
  return { stroke: { tool: done.tool, w: done.w, p: done.p.map(round) }, shown };
}

const cases = [
  { name: "pen", tool: "pen", width: 3, view: [1, 0, 0], limits: null, input: batches({ count: 60 }) },
  { name: "zoomed-out-jittery", tool: "pen", width: 5, view: [0.35, 40, -20], limits: null, input: batches({ count: 80, jitter: 2 }) },
  { name: "zoomed-in-marker", tool: "marker", width: 8, view: [3.2, -300, 120.5], limits: null, input: batches({ count: 50 }) },
  { name: "highlighter-at-the-edge", tool: "highlighter", width: 3, view: [1.5, 0, 0], limits: { x0: 60, y0: 60, x1: 200, y1: 210 },
    input: batches({ count: 70 }) },
  { name: "no-pressure", tool: "pen", width: 3, view: [1, 0, 0], limits: null, input: batches({ count: 30, silent: true }) },
  { name: "rests-before-lifting", tool: "pen", width: 13, view: [2, 10, 10], limits: null, input: batches({ count: 30, jitter: 0.5, still: 12 }) },
  { name: "tap", tool: "pen", width: 3, view: [1, 0, 0], limits: null, input: batches({ count: 2 }) },
].map((one) => ({ ...one, ...run(one) }));

const text = `[\n${cases.map((one) => JSON.stringify(one)).join(",\n")}\n]\n`;
const file = fileURLToPath(new URL("pen.json", import.meta.url));
if (process.argv.includes("--check")) {
  if (readFileSync(file, "utf8") !== text) {
    console.error("网页算出来的和 pen.json 不一样：Pen.swift 要照着 input.js 改，再重新生成 pen.json");
    process.exit(1);
  }
  console.log(`${cases.length} 条都和网页一样`);
} else {
  writeFileSync(file, text);
  console.log(`写好 ${cases.length} 条，${text.length} 字节`);
}
process.exit(0);
