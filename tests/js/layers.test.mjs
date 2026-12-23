// layers.js：翻 PDF 时取哪些页图、先后怎么排、留哪些（docs/backlog/031-pdf-paging-performance.md）。
//
// 用假的 Image：下载什么时候到、解码什么时候完，由测试一步步放行。

import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { ImageLayers } from "../../packages/inksync/inksync/web/layers.js";

const MB = 1024 * 1024;
const VIEW = 820; // 屏幕高（CSS 像素）
const SCALE = 1180 / 595;
const PAGE = 842 + 24; // 一页加页间空隙（世界坐标）
const LIMIT = 112 * MB;

class FakeImage {
  static all = [];

  constructor() {
    this.url = "";
    this.decodes = [];
    FakeImage.all.push(this);
  }

  set src(url) {
    this.url = url;
    this.first ||= url; // 清掉地址（不要了）之后，还查得到当初要的是哪一张
  }

  get src() {
    return this.url;
  }

  get page() {
    return Number(/page\/(\d+)/.exec(this.first)?.[1] ?? -1);
  }

  get width() {
    return Number(/w=(\d+)/.exec(this.first)?.[1] ?? 0);
  }

  arrive() {
    this.naturalWidth = this.width;
    this.naturalHeight = Math.round((this.width * 842) / 595);
    this.complete = true;
    this.onload();
  }

  decode() {
    this.decoded = true;
    return new Promise((resolve, reject) => this.decodes.push({ resolve, reject }));
  }
}

const settle = () => new Promise((done) => setImmediate(done));

let images;
let now;

beforeEach(() => {
  FakeImage.all = [];
  now = 10_000;
  mock.method(performance, "now", () => now);
  globalThis.location = { href: "http://mac:8900/", origin: "http://mac:8900" };
  globalThis.Image = FakeImage;
  images = new ImageLayers();
});

afterEach(() => {
  mock.restoreAll();
});

function open(pages) {
  const layers = [];
  for (let i = 0; i < pages; i++) {
    layers.push({ src: `/page/${i}?w={w}`, x: 0, y: i * PAGE, width: 595, height: 842, sheet: true });
  }
  images.setLayers("board", layers);
}

/** 看第 ``page`` 页（可以带小数：屏幕上沿在这一页的什么位置）。 */
function look(page, moving = false) {
  const y0 = page * PAGE;
  images.update({ x0: 0, x1: 595, y0, y1: y0 + VIEW / SCALE }, SCALE, 2, moving, now);
}

/** 还没到的请求（按发出的先后）。 */
const waiting = () => FakeImage.all.filter((img) => img.onload && !img.complete && img.url);
const asked = () => FakeImage.all.map((img) => [img.page, img.width]);

/** 让 Mac 把要的都回了、解码都做完，直到再没有新的请求。 */
async function serveAll() {
  for (let i = 0; i < 500; i++) {
    const img = waiting()[0];
    if (img) img.arrive();
    const busy = FakeImage.all.find((one) => one.decodes.length);
    if (busy) busy.decodes.shift().resolve();
    await settle();
    if (!img && !busy) return;
  }
  throw new Error("取图一直停不下来");
}

/** 从 ``from`` 滑到 ``to``，用 ``ms`` 毫秒，每 16 毫秒一帧；图一直不回。 */
function slide(from, to, ms) {
  const frames = Math.max(2, Math.round(ms / 16));
  for (let i = 1; i <= frames; i++) {
    now += 16;
    look(from + ((to - from) * i) / frames, true);
  }
}

test("停在一页上：先要眼前的（小图、清楚的），再要后面几页垫底的小图，再要后面两页和前一页清楚的", async () => {
  open(20);
  look(5.2);
  await serveAll();
  assert.deepEqual(asked(), [
    [5, 640],
    [5, 2400],
    [6, 640],
    [7, 640],
    [8, 640],
    [9, 640],
    [4, 640],
    [3, 640],
    [6, 2400],
    [7, 2400],
    [4, 2400],
  ]);
  // 后面第二页只下载、不解码：轮到它是下一页时再解，不提前占内存
  assert.deepEqual([4, 5, 6, 7].map((page) => images.sharpness(page)), [2400, 2400, 2400, 640]);
});

test("顺着读下去，每页小图和清楚的图各取一次", async () => {
  open(15);
  for (let page = 0; page < 15; page++) {
    look(page + 0.1);
    await serveAll();
    now += 3000;
  }
  const seen = asked().map(String);
  assert.equal(seen.length, new Set(seen).size, seen.join(" "));
  assert.equal(seen.filter((one) => one.endsWith(",2400")).length, 15);
});

test("飞快翻过去的页不要清楚的图，停下的那一页先要", async () => {
  open(60);
  look(0);
  await serveAll();
  const before = FakeImage.all.length;
  slide(0, 40, 4000);
  const passed = FakeImage.all.slice(before);
  assert.ok(passed.every((img) => img.width === 640), "飞快翻着时要了清楚的图");
  for (const img of waiting()) img.arrive();
  now += 100;
  look(40); // 手指按住了一下，还可能接着翻：先不要
  assert.ok(asked().slice(before).every(([, width]) => width === 640), "顿了一下就要了清楚的图");
  now += 150;
  look(40);
  await serveAll();
  const sharp = asked().slice(before).filter(([, width]) => width === 2400);
  assert.equal(sharp[0][0], 40);
  assert.ok(sharp.every(([page]) => page >= 39), sharp.join(" "));
});

test("慢慢拖着看：后面的页照样备清楚的图，不用等手停", async () => {
  open(20);
  look(0);
  await serveAll();
  slide(0, 0.9, 6000);
  await serveAll();
  assert.ok(asked().some(([page, width]) => page === 3 && width === 2400) || asked().some(([page]) => page > 4));
  assert.equal(images.sharpness(2), 2400);
});

test("往回翻：方向反过来，前面的页先备", async () => {
  open(30);
  look(20);
  await serveAll();
  slide(20, 19.2, 1500);
  now += 250;
  look(19.2);
  const before = FakeImage.all.length;
  await serveAll();
  const sharp = asked().slice(before).filter(([, width]) => width === 2400).map(([page]) => page);
  assert.ok(sharp.includes(18) && sharp.includes(17), sharp.join(" "));
});

test("留着的图解码后不超过上限，多的放掉；眼前、后一页和刚看过的都在", async () => {
  open(200);
  for (let page = 0; page < 40; page++) {
    look(page + 0.1);
    await serveAll();
    now += 1000;
    // 没清掉地址、解过码的图，都算浏览器还留着的
    const held = FakeImage.all.filter((img) => img.url && img.decoded);
    const bytes = held.reduce((sum, img) => sum + img.naturalWidth * img.naturalHeight * 4, 0);
    assert.ok(bytes <= LIMIT, `第 ${page} 页时留了 ${(bytes / MB).toFixed(0)} MB`);
    assert.equal(images.bytes(), bytes);
  }
  for (const page of [38, 39, 40]) assert.equal(images.sharpness(page), 2400, `第 ${page} 页`);
});

test("一页很长、解码后比上限还大：眼前这一页照样留着", async () => {
  images.setLayers("board", [
    { src: "/page/0?w={w}", x: 0, y: 0, width: 595, height: 842 * 6 },
    { src: "/page/1?w={w}", x: 0, y: 842 * 6 + 24, width: 595, height: 842 * 6 },
  ]);
  look(1);
  await serveAll();
  assert.equal(images.sharpness(0), 2400);
  assert.equal(images.sharpness(1), 0); // 已经超了，后面的页先不备
});

test("清楚的图解码完之前，画的还是小图；飞快翻着时不解码清楚的图", async () => {
  open(5);
  look(0);
  FakeImage.all[0].arrive();
  FakeImage.all[0].decodes[0].resolve();
  await settle();
  assert.equal(images.sharpness(0), 640);
  const sharp = FakeImage.all.find((img) => img.page === 0 && img.width === 2400);
  slide(0, 0.5, 200); // 一秒两屏多
  sharp.arrive();
  await settle();
  assert.equal(sharp.decodes.length, 0);
  now += 250;
  look(0.5);
  assert.equal(sharp.decodes.length, 1);
  assert.equal(images.sharpness(0), 640);
  sharp.decodes[0].resolve();
  await settle();
  assert.equal(images.sharpness(0), 2400);
});

test("拖滑条时（hold）一张都不要，松手马上要，清楚的也不等", () => {
  open(50);
  images.hold(true);
  for (let page = 0; page < 40; page += 2) look(page, true);
  slide(30, 40, 500); // 松手前那一刻还拖得飞快
  assert.equal(FakeImage.all.length, 0);
  let changed = 0;
  images.onChange = () => (changed += 1);
  images.hold(false);
  assert.equal(changed, 1);
  look(40);
  assert.deepEqual(asked().slice(0, 2), [
    [40, 640],
    [40, 2400],
  ]);
});

test("重新连上：卡着没回音的掐掉、换个地址再要，已经有的不重取", async () => {
  open(3);
  look(0);
  FakeImage.all[0].arrive();
  FakeImage.all[0].decodes[0].resolve();
  await settle();
  const stuck = waiting();
  assert.ok(stuck.length);
  const urls = stuck.map((img) => img.url);
  images.retry();
  assert.ok(stuck.every((img) => img.url === ""));
  const before = FakeImage.all.length;
  look(0);
  const again = FakeImage.all.slice(before);
  assert.ok(again.length && again.every((img) => img.url.includes("again=1")), again.map((img) => img.url).join(" "));
  assert.ok(urls.length === again.length);
  assert.equal(images.sharpness(0), 640);
});

test("没取到的图不会每一帧都去要，过一会儿再试", () => {
  open(1);
  look(0);
  for (const img of FakeImage.all) img.onerror();
  look(0);
  assert.equal(FakeImage.all.length, 2);
  now += 1500;
  look(0);
  assert.equal(FakeImage.all.length, 4);
});

test("换白板：旧的全放掉，路上的图到了也不算数", async () => {
  open(5);
  look(0);
  await serveAll();
  images.clear();
  assert.ok(FakeImage.all.every((img) => img.url === ""));
  open(5);
  look(0);
  const late = waiting()[0];
  late.arrive();
  images.setLayers("other", [{ src: "/other/0?w={w}", x: 0, y: 0, width: 595, height: 842 }]);
  late.decodes[0].reject(new Error("dropped"));
  await settle();
  assert.equal(images.get(0), null);
  assert.equal(late.url, "");
});

test("浏览器没有 decode()、解码失败、解码一直没有结果：都照样能画，也不挡住后面的", async () => {
  const warn = mock.method(console, "warn", () => {});
  mock.timers.enable({ apis: ["setTimeout"] });
  open(3);
  look(0);
  const [small, sharp] = FakeImage.all;
  small.decode = undefined;
  small.arrive();
  await settle();
  assert.equal(images.sharpness(0), 640);
  sharp.arrive();
  sharp.decodes[0].reject(new Error("坏图"));
  await settle();
  assert.equal(images.sharpness(0), 2400);
  look(0);
  const next = waiting()[0];
  next.arrive();
  await settle();
  assert.equal(images.sharpness(next.page), 0);
  mock.timers.tick(10_000); // 解码的结果一直不来
  await settle();
  assert.equal(images.sharpness(next.page), next.width);
  assert.equal(warn.mock.callCount(), 2);
});
