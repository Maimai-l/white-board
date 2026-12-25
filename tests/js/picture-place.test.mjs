// picture-place.js：图片放在哪、归哪一页、和什么对齐、手落在哪个把手上。

import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

// 白板的模块按网址引用 /inksync/…，这里换成仓库里的文件
const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
register(
  "data:text/javascript," +
    encodeURIComponent(
      `export const resolve = (name, context, next) => next(name.startsWith("/inksync/") ? ${JSON.stringify(web)} + name.slice(9) : name, context);`
    )
);

const { barsOf, draggedCrop, freeSpot, handleAt, keptOnPage, landing, pageAt, pagesOf, ringPath, snapped, viewSpot, visibleBox } = await import(
  "../../whiteboard/web/static/js/picture-place.js"
);

const picture = (x0, y0, x1, y1) => ({ id: "a", tool: "image", p: [x0, y0, 0, x1, y1, 0], src: "s", size: [x1 - x0, y1 - y0] });
const A4 = { x: 0, y: 0, w: 1000, h: 1400 };
const SECOND = { x: 0, y: 1440, w: 1000, h: 1400 };
const VIEW = { x0: 0, y0: 200, x1: 1000, y1: 900 };

test("pages come from the document, the note's paper, or nowhere on an open board", () => {
  const layers = [{ sheet: true, x: 0, y: 0, width: 1000, height: 1400 }, { x: 5, y: 5, width: 9, height: 9 }];
  assert.deepEqual(pagesOf({ layers }), [A4]);
  assert.deepEqual(pagesOf({ layers: [], limits: { x0: 0, y0: 0, x1: 800 } }), [{ x: 0, y: 0, w: 800, h: Infinity }]);
  assert.deepEqual(pagesOf({ layers: [], limits: null }), []);
  assert.equal(pageAt([], 5), null);
});

test("a new picture keeps its own size, up to 60 % of the page width and one page of height", () => {
  const at = [500, 500];
  const land = (size, more = {}) => landing({ at, size, pages: [A4], view: VIEW, ...more });
  assert.deepEqual(land([200, 100]), { cx: 500, cy: 500, maxWidth: 600 });
  assert.equal(land([4000, 3000]).maxWidth, 600);
  // 1170×16000 的长截图：一页高 1400
  assert.ok(Math.abs((land([1170, 16000]).maxWidth * 16000) / 1170 - 1400) < 1e-6);
  // 没有页的大白板按看得见的那一块算
  assert.equal(landing({ at, size: [4000, 100], pages: [], view: VIEW }).maxWidth, 600);
});

test("a new picture lies whole on the page, and never exactly on the one before it", () => {
  const land = (at, taken = []) => landing({ at, size: [400, 200], pages: [A4, SECOND], view: VIEW, taken, step: 24 });
  assert.deepEqual([land([0, 0]).cx, land([0, 0]).cy], [200, 100]);
  assert.deepEqual([land([999, 1399]).cx, land([999, 1399]).cy], [800, 1300]);
  const first = { x0: 300, y0: 400, x1: 700, y1: 600 };
  assert.deepEqual([land([500, 500], [first]).cx, land([500, 500], [first]).cy], [524, 524]);
  const second = { x0: 324, y0: 424, x1: 724, y1: 624 };
  assert.equal(land([500, 500], [first, second]).cx, 548);
});

test("in a corner of the page there is only one way to step aside: back", () => {
  const spot = (at, taken) => freeSpot({ at, size: [400, 200], page: A4, taken, step: 24 });
  const corner = { x0: 600, y0: 1200, x1: 1000, y1: 1400 };
  assert.deepEqual(spot([999, 1399], [corner]), [776, 1276]);
  assert.deepEqual(spot([999, 1399], []), [800, 1300]);
});

test("without a pointer it goes to the middle of what is visible of the page", () => {
  assert.deepEqual(viewSpot([A4, SECOND], { x0: -500, y0: 200, x1: 1500, y1: 900 }), [500, 550]);
  assert.deepEqual(viewSpot([], VIEW), [500, 550]);
});

test("the middle of a picture cannot leave its page", () => {
  const pages = [A4, SECOND];
  assert.deepEqual(keptOnPage(picture(-300, 100, 100, 300), pages).p, [-200, 100, 0, 200, 300, 0]);
  const fine = picture(-100, 100, 300, 300);
  assert.equal(keptOnPage(fine, pages), fine);
  // 中心在两页之间：归近的那一页
  assert.equal(keptOnPage(picture(100, 1330, 300, 1532), pages).p[1], 1339);
  const open = picture(-9000, -9000, -8000, -8000);
  assert.equal(keptOnPage(open, []), open);
});

test("only the part on its own page shows", () => {
  assert.deepEqual(visibleBox(picture(800, 100, 1100, 300), [A4]), { x0: 800, y0: 100, x1: 1000, y1: 300 });
  assert.equal(visibleBox(picture(800, 100, 1100, 300), []).x1, 1100);
});

test("dragging catches the middle of the page, the margins and other pictures", () => {
  const at = (x0, y0, others = [], more) => snapped({ x0, y0, x1: x0 + 200, y1: y0 + 100 }, A4, others, more);
  assert.deepEqual(at(404, 500), { dx: -4, dy: 0, lines: [{ x: 500 }] });
  assert.deepEqual(at(97, 500), { dx: 3, dy: 0, lines: [{ x: 100 }] });
  assert.deepEqual(at(705, 500), { dx: -5, dy: 0, lines: [{ x: 900 }] });
  assert.deepEqual(at(200, 500), { dx: 0, dy: 0, lines: [] });
  const other = { x0: 230, y0: 800, x1: 260, y1: 900 };
  assert.deepEqual(at(33, 704, [other]), { dx: -3, dy: -4, lines: [{ x: 230 }, { y: 800 }] });
  // 缩小了看，同样的屏幕距离在纸上更远；放大了更近
  assert.equal(at(410, 500, [], { scale: 0.5 }).dx, -10);
  assert.equal(at(404, 500, [], { scale: 2 }).dx, 0);
  // 大白板没有页，只和别的图片对齐
  assert.deepEqual(snapped({ x0: 33, y0: 0, x1: 233, y1: 100 }, null, [other]).lines, [{ x: 230 }]);
  // 笔记没有底边：上下没有正中
  assert.deepEqual(snapped({ x0: 200, y0: 98, x1: 400, y1: 198 }, { x: 0, y: 0, w: 1000, h: Infinity }, []).lines, [{ y: 100 }]);
});

test("handles: corners first, sides when there is room, the rest moves the picture", () => {
  const box = { x0: 100, y0: 100, x1: 300, y1: 200 };
  assert.deepEqual(handleAt(box, 300, 200), { corner: 2 });
  assert.deepEqual(handleAt(box, 100, 200), { corner: 3 });
  assert.deepEqual(handleAt(box, 100, 150), { side: 0 });
  assert.deepEqual(handleAt(box, 200, 201), { side: 3 });
  assert.deepEqual(handleAt(box, 200, 150), { inside: true });
  assert.equal(handleAt(box, 80, 150), null);
  assert.deepEqual(handleAt(box, 80, 150, "touch"), { side: 0 });
  // 小于 60 点只留四个角，中间怎么也按得到
  const small = { x0: 0, y0: 0, x1: 50, y1: 200 };
  assert.deepEqual(barsOf(small), []);
  assert.deepEqual(handleAt(small, 0, 100, "touch"), { inside: true });
  assert.deepEqual(handleAt({ x0: 0, y0: 0, x1: 30, y1: 30 }, 15, 15, "touch"), { inside: true });
});

test("a crop handle stops at the opposite side", () => {
  const box = { x0: 0, y0: 0, x1: 100, y1: 50 };
  assert.deepEqual(draggedCrop(box, { side: 0 }, 30, 99), { ...box, x0: 30 });
  assert.deepEqual(draggedCrop(box, { corner: 2 }, -10, -20), { ...box, x1: 90, y1: 30 });
  assert.equal(draggedCrop(box, { side: 0 }, 300, 0).x0, 100);
});

test("the faded ring covers what is outside the visible part, and nothing when there is no such part", () => {
  const whole = { x0: 0, y0: 0, x1: 200, y1: 100 };
  assert.equal(ringPath(whole, whole, whole), "");
  const ring = ringPath(whole, whole, { x0: 50, y0: 0, x1: 200, y1: 100 });
  assert.match(ring, /^polygon\(evenodd, 0\.000% 0\.000%, 100\.000%/);
  assert.match(ring, /25\.000% 0\.000%/);
});
