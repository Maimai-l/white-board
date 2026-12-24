// 盖在白板上面的几层：谁在最上面、按键归谁、Esc 关哪个、点外面算不算，都由这里决定。
//
// 菜单（ui-menu.js）、弹出框（ui.js）、面板（ui-settings.js）、对话框（ui-dialogs.js 的 present）打开时
// 调 openOverlay 登记，关上时撤掉；window 上的按键、按下、失焦只在这里听一处，它们自己不再听。
//
// - 按键只归最上面那层，后面的白板和别的几层都收不到。最上面是看起来在最上面的那个：先比样式里的
//   层级（z-index），一样时后开的在上。
// - Esc 只关最上面那层，一次关一层。
// - 点一下时，落在外面的那几层（登记了 onOutside 的）都收起来；这一下照常落到底下的东西上。
//
// 还没接进来的几层（导出、导入、只读查看应用白板）照旧自己听，打开时用 coverOverlays 说一声：
// 它在最上面时这里不管按键，留给它自己。白板库、笔具盘的弹层打开时下面不会有这里的几层，不用说。
// 都接进来是 docs/backlog/034-decoupling.md 的 9.4，做完就删掉 coverOverlays。

import { isComposing, isTextField } from "/inksync/util.js";

// 开着的，先开的在前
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
 * 现在开着的。不在页面上了、正在淡出的不算：没接进来的几层不会来撤；接进来的万一没撤就被拿掉了，
 * 留着它所有的按键都到不了白板。
 */
function current() {
  for (const layer of [...layers]) if (!layer.node.isConnected || layer.node.classList.contains("leaving")) remove(layer);
  return layers;
}

/**
 * 登记一层，返回撤掉它的函数（多调几次没关系）。``node`` 要已经在页面上。
 *
 * - ``kind``：menu、popover、panel、dialog。
 * - ``onEscape``：它在最上面时按 Esc。
 * - ``onOutside``：按在它外面（不给就是点外面不算）。``contains(target)`` 说哪里算里面，默认是 node 里面；
 *   打开它的按钮也算进去，才能再点一次收起。
 * - ``onBlur``：窗口失去焦点。
 * - ``ownFields``：里面的输入框自己处理按键，Esc 是放弃正在改的字，不关这一层。
 * - ``typing``：开着它时外面的输入框照样打字（不抢焦点的菜单）。
 */
export function openOverlay(layer) {
  if (!layer.contains) layer.contains = (target) => layer.node.contains(target);
  add(layer);
  return () => remove(layer);
}

/** 没接进来的一层盖上来了：``node`` 在页面上的这段时间，它在最上面就由它自己管按键。 */
export function coverOverlays(node) {
  add({ node, foreign: true });
}

/** 有没有开着的（不算没接进来的）。给了 ``kind`` 就只看那一种。 */
export function overlayOpen(kind = "") {
  return current().some((layer) => !layer.foreign && (!kind || layer.kind === kind));
}

/** 事件落在哪个元素上；直接发到 window、document 上的是 null，算在外面。 */
function targetOf(event) {
  return event.target instanceof Element ? event.target : null;
}

function onKey(event) {
  const top = current().at(-1);
  if (!top || top.foreign) return;
  const inside = top.contains(targetOf(event));
  if (top.ownFields && inside && isTextField(event.target)) return;
  const escape = event.key === "Escape";
  if (top.typing && !inside && !escape && isTextField(event.target)) return;
  // 这一处最先挂上：后面的白板、白板库和没接进来的几层都收不到
  event.stopImmediatePropagation();
  if (isComposing(event)) return; // 输入法选词时的 Esc 是取消选词
  if (escape) {
    event.preventDefault();
    top.onEscape();
    return;
  }
  // 焦点还在后面的按钮、滑条上时，回车、空格、方向键也按不到它们。Tab 能走到这一层里来，⌘ 组合归浏览器和系统
  const plain = !event.metaKey && !event.ctrlKey && !event.altKey && event.key !== "Tab" && !/^F\d+$/.test(event.key);
  if (plain && !inside) event.preventDefault();
}

function onPress(event) {
  const target = targetOf(event);
  for (const layer of [...current()]) if (layer.onOutside && !layer.contains(target)) layer.onOutside();
}

// 菜单、面板都是在一次点按结束时打开的，那一下的按下已经过去了，所以一登记就算数，不用晚一拍
addEventListener("keydown", onKey, true);
addEventListener("pointerdown", onPress, true);
addEventListener("blur", () => {
  for (const layer of [...current()]) if (layer.onBlur) layer.onBlur();
});
