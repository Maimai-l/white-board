// devices.js：连接面板里每台设备在哪、能不能「前往」。

import assert from "node:assert/strict";
import { test } from "node:test";

import { devicePlace } from "../../whiteboard/web/static/js/devices.js";

const view = (board) => ({ board, x0: 0, y0: 0, x1: 100, y1: 100 });
const noPages = () => null;

test("没打开白板（开着白板库）的设备不能前往", () => {
  assert.deepEqual(devicePlace({ view: null }, "b1", noPages), { text: "没有打开白板", reachable: false });
});

test("同一块文档板上说第几页，无限白板上不说位置", () => {
  assert.deepEqual(devicePlace({ view: view("b1") }, "b1", () => ({ index: 5 })), { text: "第 6 页", reachable: true });
  assert.deepEqual(devicePlace({ view: view("b1") }, "b1", noPages), { text: "", reachable: true });
});

test("在看别的白板时说是哪一块，照样能前往", () => {
  const names = (id) => (id === "b2" ? "物理笔记" : "");
  assert.deepEqual(devicePlace({ view: view("b2") }, "b1", noPages, names), { text: "正在查看 物理笔记", reachable: true });
  assert.deepEqual(devicePlace({ view: view("b3") }, "b1", noPages, names), { text: "正在查看另一块白板", reachable: true });
});
