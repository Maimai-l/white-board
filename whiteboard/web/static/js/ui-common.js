// ui.js 和它拆出去的几个文件共用的小工具。

import { icon } from "./icons.js";
import { el } from "/inksync/util.js";

/** 三种白板的叫法：没起名的白板用它当名字，Mac 列表里的「种类」一列也是它。 */
export const KIND_NAMES = { board: "白板", note: "笔记", doc: "文档" };

/** 卡片上显示的名字。没起名就按延伸方式给个默认，文档板退回原件的文件名。 */
export function boardLabel(board) {
  if (board.name) return board.name;
  const doc = board.kind === "doc" ? board.doc : null;
  if (doc && doc.name) {
    const dot = doc.name.lastIndexOf(".");
    return dot > 0 ? doc.name.slice(0, dot) : doc.name;
  }
  return KIND_NAMES[board.kind] || KIND_NAMES.board;
}

// 中文照拼音，数字按大小：「第 2 章」在「第 10 章」前面，和访达一样
const names = new Intl.Collator("zh", { numeric: true });

/** 按名称排两个名字：文件夹、白板，边栏、菜单、列表都用这一个。 */
export function byName(a, b) {
  return names.compare(a, b);
}

export function iconButton(name, title, onClick, extraClass = "") {
  return el("button", {
    class: `icon-btn ${extraClass}`.trim(),
    title,
    "aria-label": title,
    html: icon(name),
    onclick: onClick,
  });
}

// 浮在白板上面、一直都在的几样：角上的按钮、工具栏、笔具盘
const CHROME = "#topleft, #topright, #toolbar, #pk-host .pk-picker";

/** 它们现在占着哪几块（窗口坐标）。跟着选中的东西走的条不能压在上面，也不能被盖住。``root`` 是 #ui。 */
export function chromeBoxes(root) {
  return [...root.querySelectorAll(CHROME)].map((node) => node.getBoundingClientRect()).filter((box) => box.width && box.height);
}

/**
 * 吞掉松手时浏览器补的那个 click，免得它落到刚打开的菜单、刚露出来的按钮上。只吞这一下的：
 * 补的 click 前面没有新的按下，有了新的按下就是用户又点了一次，要算数。
 */
export function swallowLiftClick() {
  const eat = (event) => {
    event.stopPropagation();
    event.preventDefault();
    stop();
  };
  const stop = () => {
    removeEventListener("click", eat, true);
    removeEventListener("pointerdown", stop, true);
    clearTimeout(timer);
  };
  // 晚一拍再听 pointerdown：调用的地方可能正处在这一次的 pointerdown 里
  setTimeout(() => addEventListener("pointerdown", stop, true), 0);
  addEventListener("click", eat, true);
  const timer = setTimeout(stop, 400);
}

// 导出和导入两个对话框共用的（ui-export.js、ui-import.js）。``desk`` 是 Mac 的界面

/** 左栏上面那句：Mac 上写着一共几页，触摸设备只写选了几页。 */
export function countText(desk, count, total) {
  return desk ? `已选 ${count} / ${total} 页` : `已选 ${count} 页`;
}

/** 缩略图的大小：Mac 上占满一栏，比例写在这里；触摸设备是定死的像素。 */
export function thumbSize(desk, width, height) {
  return desk ? { aspectRatio: `${width} / ${height}` } : { width: `${width}px`, height: `${height}px` };
}
