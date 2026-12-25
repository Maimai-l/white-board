// 图片的换算（pictures.js）：怎么拖都不变形，裁剪、旋转能还原；先后（underlay.js）。
// 画出来对不对、同步、断线在 tests/e2e/test_pictures.py。

import assert from "node:assert/strict";
import { createHash, randomBytes } from "node:crypto";
import { test } from "node:test";

import { kindOf, sameExtras } from "../../packages/inksync/inksync/web/kinds.js";
import {
  cropPicture,
  dragCorner,
  dragEdge,
  newPicture,
  pictureBox,
  pictureScale,
  resizedPicture,
  slidePicture,
  turnPicture,
  wholePicture,
} from "../../packages/inksync/inksync/web/pictures.js";
import { transformStroke } from "../../packages/inksync/inksync/web/selection.js";
import { sha256 } from "../../packages/inksync/inksync/web/sha256.js";
import { sheetAt, splitUnder } from "../../packages/inksync/inksync/web/underlay.js";
import { plainStroke } from "../../packages/inksync/inksync/web/util.js";

const FILE = { src: "a".repeat(40), width: 400, height: 200 };
const PLACED = newPicture("pic", FILE, { cx: 300, cy: 200 });
const near = (a, b, slack = 1e-6) => a.forEach((value, i) => assert.ok(Math.abs(value - b[i]) <= slack, `${a} ≠ ${b}`));
const frame = (stroke) => Object.values(pictureBox(stroke)).slice(0, 4);

/** 和 whiteboard/pictures.py 的 clean 一样看：外框的比例等于看得见的那块原图，裁剪在图里。 */
function sound(stroke) {
  const [l, t, r, b] = stroke.crop || [0, 0, 0, 0];
  const kept = [stroke.size[0] - l - r, stroke.size[1] - t - b];
  assert.ok(Math.min(l, t, r, b) >= 0 && Math.min(...kept) >= 1 - 1e-6, `裁剪 ${stroke.crop}`);
  if (stroke.rot % 2) kept.reverse();
  const [x0, y0, x1, y1] = frame(stroke);
  assert.ok(Math.min(x1 - x0, y1 - y0) >= 0.5 - 1e-9, `外框 ${x1 - x0} × ${y1 - y0}`);
  assert.ok(Math.abs((x1 - x0) / kept[0] - (y1 - y0) / kept[1]) * Math.max(...kept) < 0.02, "变形了");
  return stroke;
}

test("a new picture keeps its size unless it is too wide for the page", () => {
  assert.deepEqual(frame(PLACED), [100, 100, 500, 300]);
  assert.deepEqual(frame(newPicture("p", FILE, { cx: 300, cy: 200, maxWidth: 200 })), [200, 150, 400, 250]);
  const dot = newPicture("p", { src: FILE.src, width: 1, height: 1 }, { cx: 0, cy: 0, maxWidth: 0.1 });
  sound(dot);
  assert.equal("crop" in PLACED || "rot" in PLACED, false);
});

test("dragging a corner keeps the proportions and the opposite corner", () => {
  for (const [corner, x, y, fixed] of [[0, 0, 50, [500, 300]], [1, 700, 0, [100, 300]], [2, 900, 500, [100, 100]], [3, 0, 400, [500, 100]]]) {
    const next = sound(dragCorner(PLACED, corner, x, y));
    const [x0, y0, x1, y1] = frame(next);
    near([corner === 1 || corner === 2 ? x0 : x1, corner >= 2 ? y0 : y1], fixed);
  }
  // 拖过对角、拖到没有：停在最小，不翻过去
  const tiny = sound(dragCorner(PLACED, 2, -500, -500));
  near(frame(tiny), [100, 100, 102, 101]);
});

test("dragging an edge in cuts that side off, dragging it back shows it again", () => {
  for (const turned of [0, 1, 2, 3].map((by) => turnPicture(PLACED, by))) {
    for (const side of [0, 1, 2, 3]) {
      const from = frame(turned);
      const at = from[side] + (side < 2 ? 60 : -60);
      const cut = sound(dragEdge(turned, side, at));
      const want = [...from];
      want[side] = at;
      near(frame(cut), want, 0.002);
      assert.equal(pictureScale(cut), pictureScale(turned), "图没有缩放");
      assert.equal(cut.crop.filter((value) => value > 0).length, 1);
      near(frame(wholePicture(cut)), from, 0.002);
      const back = dragEdge(cut, side, from[side]);
      assert.deepEqual([back.crop, back.rot], [undefined, turned.rot], "拖回来就和没裁过一样");
      near(frame(back), from, 0.002);
    }
  }
});

test("dragging an edge past the picture enlarges it and cuts the other direction evenly", () => {
  const next = sound(dragEdge(PLACED, 2, 900)); // 宽从 400 拖到 800：放大一倍，上下各裁掉四分之一
  near(frame(next), [100, 100, 900, 300]);
  assert.deepEqual(next.crop, [0, 50, 0, 50]);
  // 先裁掉过左边的：先露出来，再放大
  const cut = dragEdge(PLACED, 0, 200);
  const more = sound(dragEdge(cut, 0, -300));
  near(frame(more), [-300, 100, 500, 300], 0.01);
  assert.deepEqual(more.crop, [0, 50, 0, 50]);
  // 拖得再远，另一个方向至少留一个像素
  sound(dragEdge(PLACED, 3, 1e7));
  sound(dragEdge(PLACED, 2, -1e7));
});

test("dragging an edge of a picture only a hair thick never cuts less than nothing", () => {
  // 放得很小的宽图：只有一个单位厚，拖长边时先露出的那一截比最小的外框还小
  for (const [width, height] of [[3000, 40], [40, 3000], [1000, 1], [50000, 3], [385, 6]]) {
    for (const maxWidth of [600, 60, 7]) {
      const placed = newPicture("p", { src: FILE.src, width, height }, { cx: 0, cy: 0, maxWidth });
      for (const side of [0, 1, 2, 3]) {
        const at = frame(placed)[side];
        for (const by of [-2, -0.6, -0.1, 0, 0.1, 0.6, 2]) {
          const next = sound(dragEdge(placed, side, at + by));
          const [x0, y0, x1, y1] = frame(next);
          assert.ok(Math.max(x1 - x0, y1 - y0) <= Math.max(width, height) * 3, "一下子变得很大");
          sound(dragEdge(next, side, at));
        }
      }
    }
  }
});

test("a picture whose size was measured wrong keeps its middle and how big it looks", () => {
  const turned = turnPicture(dragEdge(PLACED, 0, 200));
  for (const wrong of [PLACED, turned]) {
    const right = sound(resizedPicture(wrong, [200, 400]));
    assert.deepEqual([right.size, right.crop, right.rot], [[200, 400], undefined, wrong.rot]);
    const [a, b] = [frame(wrong), frame(right)];
    near([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], [(a[0] + a[2]) / 2, (a[1] + a[3]) / 2]);
    near([(b[2] - b[0]) * (b[3] - b[1])], [(a[2] - a[0]) * (a[3] - a[1])], 0.01);
  }
});

test("four quarter turns bring a picture back, cropped or not", () => {
  const cut = dragEdge(dragEdge(PLACED, 0, 160), 3, 280);
  let next = cut;
  const seen = [];
  for (let i = 0; i < 4; i++) {
    next = sound(turnPicture(next));
    seen.push(next.rot);
    const [x0, y0, x1, y1] = frame(next);
    near([(x0 + x1) / 2, (y0 + y1) / 2], [330, 190]);
  }
  assert.deepEqual(seen, [1, 2, 3, undefined]);
  assert.deepEqual(next.crop, cut.crop);
  near(frame(next), frame(cut));
  // 转了以后，原来裁掉的左边在上面
  const once = turnPicture(PLACED);
  assert.deepEqual(dragEdge(once, 1, frame(once)[1] + 40).crop, [40, 0, 0, 0]);
  assert.deepEqual(turnPicture(PLACED, -1).rot, 3);
});

test("the crop frame stays inside the picture, and the picture can be moved inside the frame", () => {
  const cut = sound(cropPicture(PLACED, { x0: 150, y0: 120, x1: 350, y1: 220 }));
  near(frame(cut), [150, 120, 350, 220]);
  assert.deepEqual(cut.crop, [50, 20, 150, 80]);
  near(frame(cropPicture(cut, { x0: -999, y0: -999, x1: 999, y1: 999 })), [100, 100, 500, 300]);
  sound(cropPicture(PLACED, { x0: 400, y0: 250, x1: 100, y1: 110 }));
  const slid = sound(slidePicture(cut, 30, -500));
  near(frame(slid), frame(cut));
  assert.deepEqual(slid.crop, [20, 100, 180, 0]);
});

test("any chain of drags and turns gives a picture the server accepts", () => {
  let seed = 35;
  const dice = (most) => (seed = (seed * 48271) % 2147483647) % most;
  for (let round = 0; round < 300; round++) {
    const file = { src: FILE.src, width: 1 + dice(3000), height: 1 + dice(3000) };
    let one = newPicture("p", file, { cx: 0, cy: 0, maxWidth: 1 + dice(900) });
    for (let step = 0; step < 12; step++) {
      const [x, y] = [dice(4000) - 2000, dice(4000) - 2000];
      const how = dice(6);
      if (how === 0) one = dragCorner(one, dice(4), x, y);
      else if (how === 1) one = dragEdge(one, dice(4), x);
      else if (how === 2) one = turnPicture(one, dice(4));
      else if (how === 3) one = slidePicture(one, x / 10, y / 10);
      else if (how === 4) one = cropPicture(one, { x0: x, y0: y, x1: x + dice(900), y1: y + dice(900) });
      else one = transformStroke(one, { dx: x, dy: y, scale: (1 + dice(300)) / 100, ox: 0, oy: 0 });
      sound(one);
    }
  }
});

test("a picture shrunk by the lasso stops at the smallest size that can be saved", () => {
  sound(transformStroke(PLACED, { scale: 0.00001, ox: 0, oy: 0 }));
});

test("all the fields of a picture are sent and compared", () => {
  const cut = { ...turnPicture(dragEdge(PLACED, 0, 160)), n: 1, dev: "mac", _cells: [] };
  assert.deepEqual(Object.keys(plainStroke(cut)).sort(), ["color", "crop", "dev", "id", "n", "p", "rot", "size", "src", "tool", "w"]);
  assert.equal(sameExtras(cut, { ...cut, crop: [1, 2, 3, 4] }), false);
  assert.equal(sameExtras(cut, { ...cut, rot: 2 }), false);
  assert.equal(kindOf(cut).under, true);
});

test("pictures go below the ink whatever was put first", () => {
  const ink = (id) => ({ id, tool: "pen", color: "#000000", w: 1, p: [0, 0, 1] });
  const [a, b, c] = [ink("a"), ink("b"), ink("c")];
  const [one, two] = [{ ...PLACED, id: "1" }, { ...PLACED, id: "2" }];
  assert.deepEqual(splitUnder([a, one, b, two, c]), [[one, two], [a, b, c]]);
  const plain = [a, b];
  assert.equal(splitUnder(plain)[1], plain, "没有图片的白板不多抄一份");
});

test("a picture between two pages belongs to the nearer one", () => {
  const boxes = [{ y: 0, h: 100 }, { y: 124, h: 100 }];
  assert.deepEqual([-50, 50, 110, 115, 200, 900].map((y) => sheetAt(boxes, y)), [0, 0, 0, 1, 1, 1]);
});

test("the name of a file is the same as the server gives it, with and without the browser's own digest", async () => {
  for (const size of [0, 1, 55, 56, 63, 64, 65, 119, 120, 1000, (1 << 20) + 7]) {
    const bytes = new Uint8Array(randomBytes(size));
    const want = createHash("sha256").update(bytes).digest("hex");
    assert.equal(await sha256(bytes, null), want);
    assert.equal(await sha256(bytes), want);
  }
});
