// overlays.js：几层叠着时按键归谁、Esc 关哪个、点一下哪几层收起来。每两种叠在一起都过一遍。
// 页面上看得到的在 tests/e2e/test_overlays.py。

import assert from "node:assert/strict";
import { register } from "node:module";
import { beforeEach, test } from "node:test";

// 页面里 /inksync/ 是手写板那个包，这里指到源码
const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
register(
  `data:text/javascript,export const resolve = (spec, context, next) =>
    next(spec.startsWith("/inksync/") ? ${JSON.stringify(web)} + spec.slice(9) : spec, context);`
);

class Element {
  constructor(z = "auto", parent = null) {
    Object.assign(this, { z, parentElement: parent, nodeType: 1, tagName: "DIV", isConnected: true, gone: false });
    this.classList = { contains: (name) => name === "leaving" && this.gone };
  }
  contains(other) {
    for (let at = other; at; at = at.parentElement) if (at === this) return true;
    return false;
  }
}
const heard = {};
const body = new Element();
Object.assign(globalThis, {
  Element,
  document: { body },
  getComputedStyle: (node) => ({ zIndex: node.z }),
  addEventListener: (type, run) => (heard[type] = run),
});
const { coverOverlays, openOverlay, overlayOpen } = await import("../../whiteboard/web/static/js/overlays.js");

const root = new Element("10", body);
const board = new Element("auto", root);
const boardField = Object.assign(new Element("auto", root), { tagName: "TEXTAREA" });

// 样式里的层级：触摸设备的面板 6、Mac 的 1，对话框 3，菜单 70，弹出框没写
const Z = { menu: "70", popover: "auto", panel: "6", "mac-panel": "1", dialog: "3" };

let closed, open;
beforeEach(() => {
  for (const { dismiss } of open || []) dismiss();
  closed = [];
  open = [];
});

function show(name, extra = {}) {
  const node = new Element(Z[name], root);
  const layer = { name, node };
  const close = (how) => () => {
    closed.push(`${name} ${how}`);
    layer.dismiss();
  };
  const outside = name === "dialog" ? {} : { onOutside: close("outside") };
  layer.dismiss = openOverlay({ kind: name.replace("mac-", ""), node, onEscape: close("escape"), ...outside, ...extra });
  open.push(layer);
  return layer;
}

function press(key, target = board, extra = {}) {
  const event = { key, target, stopped: false, prevented: false, ...extra };
  event.stopImmediatePropagation = () => (event.stopped = true);
  event.preventDefault = () => (event.prevented = true);
  heard.keydown(event);
  return event;
}

const tap = (target) => heard.pointerdown({ target });

const height = (name) => (Z[name] === "auto" ? 0 : Number(Z[name]));

for (const under of Object.keys(Z)) {
  for (const over of Object.keys(Z)) {
    test(`${over} 叠在 ${under} 上：Esc 一次关一层，先关看起来在上面的`, () => {
      show(under);
      show(over);
      const top = height(over) >= height(under) ? over : under;
      const first = open[top === over ? 1 : 0];
      const other = open[top === over ? 0 : 1];
      assert.ok(press("e").stopped);
      assert.deepEqual(closed, []);
      // 焦点在下面那层的按钮上：回车按不到它；在上面那层里就照常
      assert.ok(press("Enter", other.node).prevented);
      assert.ok(!press("Enter", first.node).prevented);
      press("Escape");
      assert.deepEqual(closed, [`${top} escape`]);
      press("Escape");
      assert.deepEqual(closed, [`${top} escape`, `${other.name} escape`]);
      assert.ok(!press("e").stopped && !overlayOpen());
    });
  }
}

test("什么都没开时不管按键", () => {
  const event = press("Escape");
  assert.ok(!event.stopped && !event.prevented);
});

test("输入法选词时的 Esc 不关，也不传到后面", () => {
  show("dialog");
  for (const extra of [{ isComposing: true }, { keyCode: 229 }]) {
    const event = press("Escape", boardField, extra);
    assert.ok(event.stopped && !event.prevented);
  }
  assert.deepEqual(closed, []);
});

test("落在外面时：Tab 能走进来，⌘ 组合归浏览器，别的键按不到后面的按钮和滑条", () => {
  show("panel");
  assert.ok(!press("Tab").prevented && !press("F5").prevented && !press("c", board, { metaKey: true }).prevented);
  for (const key of ["Enter", " ", "ArrowLeft", "Backspace"]) assert.ok(press(key).prevented, key);
});

test("面板里的输入框自己管按键；别的层里的 Esc 照样关那一层", () => {
  const panel = show("panel", { ownFields: true });
  const field = Object.assign(new Element("auto", panel.node), { tagName: "INPUT", getAttribute: () => "text" });
  assert.ok(!press("Escape", field).stopped);
  const dialog = show("menu");
  const words = Object.assign(new Element("auto", dialog.node), { tagName: "TEXTAREA" });
  press("Escape", words);
  press("Escape", field); // 面板又在最上面了：归输入框
  assert.deepEqual(closed, ["menu escape"]);
});

test("不抢焦点的菜单开着，外面的输入框照样打字，Esc 只关菜单", () => {
  show("menu", { typing: true });
  assert.ok(!press("a", boardField).stopped);
  assert.ok(press("e").stopped);
  assert.ok(press("Escape", boardField).stopped);
  assert.deepEqual(closed, ["menu escape"]);
});

test("点一下：落在外面的都收起来，落在里面的和对话框不收", () => {
  const panel = show("panel");
  show("menu");
  tap(new Element("auto", panel.node));
  assert.deepEqual(closed, ["menu outside"]);
  show("dialog");
  tap(board);
  assert.deepEqual(closed, ["menu outside", "panel outside"]);
  assert.ok(overlayOpen("dialog") && !overlayOpen("panel"));
});

test("没接进来的一层在最上面时不管按键，它关了再轮到下面的", () => {
  const panel = show("mac-panel");
  const old = new Element("3", root);
  coverOverlays(old);
  assert.ok(!press("Escape").stopped);
  assert.deepEqual(closed, []);
  const dialog = show("dialog"); // 又盖上来一个接进来的
  press("Escape");
  assert.deepEqual(closed, ["dialog escape"]);
  assert.ok(!dialog.node.gone && !press("e").stopped);
  old.gone = true; // 正在淡出
  press("Escape");
  assert.deepEqual(closed, ["dialog escape", "mac-panel escape"]);
  assert.ok(!panel.node.gone);
});

test("只有没接进来的那一层时，不算开着", () => {
  const old = new Element("60", body);
  coverOverlays(old);
  assert.ok(!overlayOpen());
  old.isConnected = false;
});

test("没撤就从页面上拿掉的一层不会一直占着按键；发到 window 上的按键也算在外面", () => {
  const panel = show("panel");
  assert.ok(press("Enter", globalThis).prevented);
  panel.node.isConnected = false;
  assert.ok(!press("e").stopped && !overlayOpen());
});

test("窗口失去焦点只关菜单", () => {
  show("panel");
  const menu = show("menu", { onBlur: () => closed.push("menu blur") });
  heard.blur();
  assert.deepEqual(closed, ["menu blur"]);
  menu.dismiss();
  menu.dismiss(); // 多撤一次没关系
  assert.ok(overlayOpen("panel"));
});
