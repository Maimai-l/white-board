// iPad App 和 Mac 配对的样子，给页面上几处用：连接面板、设置、白板库（docs/backlog/032 的「配对」）。
//
// App 在 ``window.whiteboardApp`` 里写着（ipad/Whiteboard/PageHost.swift 的 about），变了就调 ``changed()``：
// - ``own``：没有连过 Mac，页面用的是 iPad 自己的白板库；
// - ``paired``：null 是没有配对；配对了是 {name, here, synced, seen, total, left, full, downloads, held}，
//   ``here`` 是页面现在连着 Mac，不是的话用的是 iPad 自己的白板库，两边由 App 同步；
//   ``held`` 是写在 iPad 上、Mac 没有收下的有几块。
// 普通浏览器、从 Mac 载入页面的旧外壳里没有这些，``pairState()`` 是 null。

import { appHost } from "/inksync/app-host.js";
import { shellCommand } from "/inksync/shell.js";

const plain = (name) => String(name || "").replace(/\.local$/, "");

/** ``{ mac, paired, own }``：Mac 叫什么（没找到过是空的）、配对的样子、是不是只有自己的白板库。 */
export function pairState() {
  const app = appHost();
  if (!app || app.paired === undefined) return null;
  const { paired, own, mac = {}, nearby } = app;
  return { paired, own: !!own, mac: plain(paired ? paired.name : own ? nearby : mac.name) };
}

/** 第一次同步还没有完：``{ seen, total }``，否则是 null。 */
export function firstSync() {
  const { paired } = pairState() || {};
  return paired && !paired.synced && paired.total ? { seen: paired.seen, total: paired.total } : null;
}

export function pairLabel(state) {
  return `配对 ${state.mac || "Mac"}`;
}

export function startPairing() {
  return shellCommand("pair");
}
