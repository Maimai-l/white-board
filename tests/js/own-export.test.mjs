// own-export.js：iPad 自己导出时，每一页画什么。画出来的样子由 test_export_*.py（WB_E2E_OWN=1）对着屏幕比。

import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

// 白板的模块按网址引用 /inksync/…，这里换成仓库里的文件
const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
register(
  "data:text/javascript," +
    encodeURIComponent(
      `export const resolve = (name, context, next) => next(name.startsWith("/inksync/") ? ${JSON.stringify(web)} + name.slice(9) : name, context);`,
    ),
);
const { baseName, drawing, ownExport } = await import("../../whiteboard/web/static/js/own-export.js");
const { crc32, zipped } = await import("../../whiteboard/web/static/js/zip.js");

const pen = (more = {}) => ({ id: "a", tool: "pen", color: "#112233", w: 4, p: [10, 20, 0.5, 60, 20, 0.5, 110, 20, 0.5], ...more });
const PAGE = { x: 0, y: 0, w: 200, h: 300, paper: [272, 372], margin: 36 };
const PLAIN = { background: { pattern: "blank" } };
const DOC = {
  meta: { ...PLAIN, data: { doc: { type: "pdf", name: "资料/卷子.v2.pdf", pages: [[200, 300], [200, 300], [200, 300]], src: [2, null, 0] } } },
  layers: [0, 330, 660].map((y) => ({ x: 0, y, width: 200, height: 300, sheet: true })),
};
const DOC_PAGES = DOC.layers.map(({ y }) => ({ x: 0, y, w: 200, h: 300, paper: [200, 300], margin: 0 }));

function read(bytes) {
  const length = new DataView(bytes.buffer).getUint32(0, true);
  const order = JSON.parse(new TextDecoder().decode(bytes.subarray(4, 4 + length)));
  return { ...order, points: new Float32Array(bytes.slice(4 + length).buffer) };
}

const drawn = (state, asked) => read(drawing({ layers: [], ...state }, { board: "b1", format: "pdf", pages: [PAGE], chosen: [0], ...asked }));

test("ink is placed from the frame's corner, in paint order", () => {
  const second = pen({ id: "b", tool: "highlighter", color: "#ffcc00", w: 20 });
  const { pages, points } = drawn({ meta: PLAIN, strokes: [pen(), second] }, { pages: [{ ...PAGE, x: 5, y: 15 }] });
  const [{ at, back, draw }] = pages;
  assert.deepEqual(at, [1, 36, 36]);
  assert.equal(back, "#ffffff"); // 荧光笔要和纸色混
  assert.deepEqual(draw.map(({ fill, blend }) => [fill, blend]), [["#112233", 0], ["#ffcc00", 1]]);
  const [from, count] = draw[0].paths[0];
  const path = points.subarray(from, from + count);
  assert.equal(path[0], 0);
  assert.ok(Math.abs(path[1] - 5) < 4 && Math.abs(path[2] - 5) < 4, "从页框的左上角算起");
  assert.equal(path[path.length - 1], 4);
});

test("only the strokes on a page are sent with it", () => {
  const far = pen({ id: "far", p: [10, 900, 0.5, 60, 900, 0.5] });
  const pages = [PAGE, { ...PAGE, y: 800 }];
  const order = drawn({ meta: PLAIN, strokes: [pen(), far] }, { pages, chosen: [1, 0] });
  assert.deepEqual(order.pages.map((page) => page.draw.length), [1, 1]);
  assert.equal(order.pages[0].back, null);
});

test("a document's page says which page of the original it is on", () => {
  const strokes = [pen(), pen({ id: "b", p: [10, 700, 0.5, 60, 700, 0.5] })];
  const { pages } = drawn({ ...DOC, strokes }, { pages: DOC_PAGES, chosen: [0, 1, 2] });
  assert.deepEqual(pages.map(({ source, draw, ink }) => [source, draw.length, ink.length]), [[2, 1, 1], [null, 0, 0], [0, 1, 1]]);
  assert.deepEqual(pages[2].ink[0].slice(0, 3), [2, 10, 40]);
});

test("what was rubbed out is cut from the ink and no longer touches anything", () => {
  const strokes = [pen({ m: [[8, 60, 0, 60, 40]] })];
  const { pages, points } = drawn({ ...DOC, strokes }, { pages: DOC_PAGES });
  const [mark] = pages[0].draw;
  assert.equal(mark.not.length, 1);
  const [from, count] = mark.not[0];
  const xs = [];
  for (let i = from; i < from + count; i += 1 + [2, 2, 4, 6, 0][points[i]]) if (points[i] < 4) xs.push(points[i + [2, 2, 4, 6][points[i]] - 1]);
  assert.ok(Math.min(...xs) >= 51.9 && Math.max(...xs) <= 68.1, String(xs));
  assert.deepEqual(pages[0].ink.map((line) => line.slice(1)), [[10, 20], [110, 20]]);
});

test("rubbing that crosses itself is cut in turns", () => {
  const strokes = [pen({ m: [[8, 40, 20, 80, 20], [8, 60, 0, 60, 40]] })];
  assert.equal(drawn({ ...DOC, strokes }, { pages: DOC_PAGES }).pages[0].draw[0].not.length, 2);
});

test("a picture says which part of it is shown and which way it is turned", () => {
  const picture = { id: "p", tool: "image", src: "s".repeat(40), size: [400, 200], crop: [100, 0, 100, 50], rot: 1, p: [20, 30, 0, 95, 130, 0] };
  const { pages } = drawn({ meta: PLAIN, strokes: [pen(), picture] });
  const [first, second] = pages[0].draw;
  assert.deepEqual([first.box, first.turn, first.part], [[20, 30, 95, 130], [0, 1, -1, 0], [0.25, 0, 0.5, 0.75]]);
  assert.equal(second.fill, "#112233"); // 图片在笔迹下面
});

test("file names are the same as the Mac's", () => {
  assert.equal(baseName(DOC.meta), "卷子.v2-批注");
  assert.equal(baseName({ name: "周一/数学" }), "周一_数学");
});

test("several pages are drawn one by one and packed together", async () => {
  const asked = [];
  globalThis.fetch = async (url, { body }) => {
    asked.push([url, read(body).pages.length]);
    return new Response(new Uint8Array([asked.length]));
  };
  const pages = [PAGE, { ...PAGE, y: 400 }, { ...PAGE, y: 800 }];
  const { name, blob } = await ownExport({ meta: { name: "笔记" }, layers: [], strokes: [pen()] }, "b1", {
    format: "zip",
    dpi: 144,
    paper: "a4",
    frames: pages,
    select: [0, 2],
  });
  assert.equal(name, "笔记.zip");
  assert.deepEqual(asked, [["/api/export/b1/drawn", 1], ["/api/export/b1/drawn", 1]]);
  const text = Buffer.from(await blob.arrayBuffer()).toString("utf8");
  assert.ok(text.includes("笔记-01.png") && text.includes("笔记-03.png") && !text.includes("笔记-02.png"));
});

test("a packed file has the right checksum and offsets", async () => {
  assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
  const files = ["一.png", "b.png"].map((name, i) => ({ name, blob: new Blob([new Uint8Array(i + 3)]) }));
  const view = new DataView(await (await zipped(files, new Date(2026, 11, 28, 9, 30))).arrayBuffer());
  const end = view.byteLength - 22;
  let at = view.getUint32(end + 16, true);
  for (const { blob } of files) {
    assert.equal(view.getUint32(at, true), 0x02014b50);
    const local = view.getUint32(at + 42, true);
    assert.equal(view.getUint32(local, true), 0x04034b50);
    assert.equal(view.getUint32(local + 18, true), blob.size);
    at += 46 + view.getUint16(at + 28, true);
  }
  assert.equal(at, end);
});
