// 盖在白板上面的几层：谁在最上面、按键归谁、Esc 关哪个、点外面算不算，都由这里决定。
//
// 每一层（菜单、弹出框、面板、对话框、笔具盘的弹层、导出导入、调整页框、白板库、只读查看应用白板）打开时
// 调 openOverlay 登记，关上时撤掉；window 上的按键、按下、失焦只在这里听一处，它们自己不再听，也不互相问。
// 白板自己的快捷键在 app.js 的 bindKeys，有任何一层开着时都不收。
//
// - 按键只归最上面那层，后面的白板和别的几层都收不到。最上面是看起来在最上面的那个：先比样式里的
//   层级（z-index），一样时后开的在上。
// - Esc 只关最上面那层，一次关一层。
// - 对话框开着时，Tab 只在它里面转，走不到后面盖住的按钮上。
// - 点一下时，落在外面的那几层（登记了 onOutside 的）都收起来；这一下照常落到底下的东西上。

import { isComposing, isTextField } from "/inksync/util.js";

// 焦点不在任何东西上时，这些键滚动的是刚点过的那一栏（导出的缩略图、白板库），按不到后面的按钮
const SCROLL_KEYS = new Set([" ", "ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"]);

// 开着的，从下往上
const layers = [];

/** 在页面上的层级：从最外面往里，每一级的 z-index（没写的不算）。 */
function depth(node) {
  const path = [];
  for (let at = node; at && at !== document.body; at = at.parentElement) {
    const z = parseInt(getComputedStyle(at).zIndex, 10);
    if (!Number.isNaN(z)) path.unshift(z);
  }
  return path;
}

/** a 是不是画在 b 上面（a 后开）。 */
function above(a, b) {
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const gap = (a[i] || 0) - (b[i] || 0);
    if (gap) return gap > 0;
  }
  return true;
}

function add(layer) {
  layer.depth = depth(layer.node);
  // 插在比它高的那些下面：最后一个就是看起来在最上面的
  let at = layers.length;
  while (at && !above(layer.depth, layers[at - 1].depth)) at -= 1;
  layers.splice(at, 0, layer);
}

function remove(layer) {
  const at = layers.indexOf(layer);
  if (at >= 0) layers.splice(at, 1);
}

/**
 * 现在开着的。不在页面上了、正在淡出的不算：万一没撤就被拿掉了，留着它所有的按键都到不了白板。
 */
function current() {
  for (const layer of [...layers]) if (!layer.node.isConnected || layer.node.classList.contains("leaving")) remove(layer);
  return layers;
}

/**
 * 登记一层，返回撤掉它的函数（多调几次没关系）。``node`` 要已经在页面上；整个重画的（白板库）给 getter。
 *
 * - ``kind``：menu、popover、panel、dialog、adjust、library、viewer。
 * - ``onEscape(event)``：它在最上面时按 Esc。
 * - ``keys(event)``：它在最上面时自己的快捷键（Esc 不走这里），用上了就返回 true。焦点在哪儿都会问，
 *   不想抢输入框里的键就自己看 event.target。
 * - ``through(event)``：返回 true 的键照样传到后面，例如按住空格拖动画布。
 * - ``onOutside(event, top)``：按在它外面（不给就是点外面不算），``top`` 是它在不在最上面。``contains(target)``
 *   说哪里算里面，默认是 node 里面；打开它的按钮也算进去，才能再点一次收起。
 * - ``onBlur``：窗口失去焦点。
 * - ``ownFields``：里面的输入框自己处理按键，Esc 是放弃正在改的字，不关这一层。
 * - ``typing``：开着它时外面的输入框照样打字（不抢焦点的菜单）。
 */
export function openOverlay(layer) {
  if (!layer.contains) layer.contains = (target) => layer.node.contains(target);
  add(layer);
  return () => remove(layer);
}

/** 有没有开着的。给了 ``kind`` 就只看那一种。 */
export function overlayOpen(kind = "") {
  return current().some((layer) => !kind || layer.kind === kind);
}

/** 事件落在哪个元素上；直接发到 window、document 上的是 null，算在外面。 */
function targetOf(event) {
  return event.target instanceof Element ? event.target : null;
}

const TABBABLE = "a[href], button, input, select, textarea, [tabindex]";

/** 在对话框最后一个上按 Tab 回到第一个（Shift 反过来），焦点在外面时进来；中间的照浏览器自己的走。 */
function tabInside(event, node) {
  const stops = [...node.querySelectorAll(TABBABLE)].filter((one) => !one.disabled && one.tabIndex >= 0 && one.getClientRects().length);
  if (!stops.length) return;
  const [first, last] = event.shiftKey ? [stops.at(-1), stops[0]] : [stops[0], stops.at(-1)];
  const at = document.activeElement;
  if (node.contains(at) && at !== last) return;
  event.preventDefault();
  first.focus();
}

function onKey(event) {
  const top = current().at(-1);
  if (!top) return;
  const target = targetOf(event);
  const inside = top.contains(target);
  const escape = event.key === "Escape";
  if (!escape && top.keys && !isComposing(event) && top.keys(event)) {
    event.stopImmediatePropagation();
    event.preventDefault();
    return;
  }
  if (top.ownFields && inside && isTextField(event.target)) return;
  if (top.typing && !inside && !escape && isTextField(event.target)) return;
  // 这一处最先挂上：后面的白板收不到
  if (!top.through || !top.through(event)) event.stopImmediatePropagation();
  if (isComposing(event)) return; // 输入法选词时的 Esc 是取消选词
  if (escape) {
    event.preventDefault();
    top.onEscape(event);
    return;
  }
  if (event.key === "Tab" && top.kind === "dialog" && !event.metaKey && !event.ctrlKey && !event.altKey) {
    tabInside(event, top.node);
    return;
  }
  // 焦点还在后面的按钮、滑条上时，回车、空格、方向键也按不到它们。Tab 能走到这一层里来，⌘ 组合归浏览器和系统
  const plain = !event.metaKey && !event.ctrlKey && !event.altKey && event.key !== "Tab" && !/^F\d+$/.test(event.key);
  const nowhere = !target || target === document.body || target === document.documentElement;
  if (plain && !inside && !(nowhere && SCROLL_KEYS.has(event.key))) event.preventDefault();
}

function onPress(event) {
  const target = targetOf(event);
  const top = current().at(-1);
  for (const layer of [...layers]) if (layer.onOutside && !layer.contains(target)) layer.onOutside(event, layer === top);
}

// 菜单、面板都是在一次点按结束时打开的，那一下的按下已经过去了，所以一登记就算数，不用晚一拍
addEventListener("keydown", onKey, true);
addEventListener("pointerdown", onPress, true);
addEventListener("blur", () => {
  for (const layer of [...current()]) if (layer.onBlur) layer.onBlur();
});
