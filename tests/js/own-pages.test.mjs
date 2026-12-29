// own-pages.js：iPad 自己分页，和 Mac 的 whiteboard/pagination.py 对着同一份样例。

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
const { boardPages } = await import("../../whiteboard/web/static/js/own-pages.js");

const SAMPLES = JSON.parse(readFileSync(new URL("../fixtures/pages.json", import.meta.url), "utf8"));

/** 数差不到千分之二就算一样：两边取整的规矩在正好一半的地方不同。 */
function same(got, wanted, where) {
  if (typeof wanted === "number") assert.ok(Math.abs(got - wanted) <= 0.002, `${where}：${got}，应该是 ${wanted}`);
  else {
    assert.deepEqual(Object.keys(got), Object.keys(wanted), where);
    for (const key of Object.keys(wanted)) same(got[key], wanted[key], `${where}.${key}`);
  }
}

test("a board is split where the Mac splits it", () => {
  assert.ok(SAMPLES.some((one) => one.pages.length > 5));
  SAMPLES.forEach(({ meta, strokes, paper, pages, whole }, index) => {
    const own = boardPages({ meta, strokes, layers: [] }, paper);
    same(own.pages, pages, `第 ${index} 份`);
    same(own.whole, whole, `第 ${index} 份整块`);
  });
});

test("a document's pages are the pages on the board", () => {
  const layers = [
    { x: 0, y: 0, width: 600, height: 800, sheet: true },
    { x: 20, y: 830, width: 560, height: 400, sheet: true },
    { x: 5, y: 5, width: 50, height: 50 },
  ];
  const { pages, whole } = boardPages({ meta: { data: { doc: { type: "pdf", pages: [[600, 800], [560, 400]] } } }, strokes: [], layers }, "a4");
  assert.deepEqual(pages.map(({ x, y, w, h, paper, margin }) => [x, y, w, h, ...paper, margin]), [
    [0, 0, 600, 800, 600, 800, 0],
    [20, 830, 560, 400, 560, 400, 0],
  ]);
  assert.equal(whole, null);
});
