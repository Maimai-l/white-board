// Mac 窗口（和电脑上的浏览器）的外框零件：图标的粗细、顶栏按钮和悬停提示。
//
// 照 2026-12-21 用户给的重新设计（设计稿 https://claude.ai/artifact/J5creKwDbtwGtYeFdu1Zm1，
// 可以操作的原型 https://claude.ai/artifact/TtFvMWJjLxX3XCedScLiWj）：一条实色顶栏，工具是一组分段控件，
// 颜色、粗细这些放在工具下面的选项条里。触摸设备不用这里的东西。

import { icon } from "./icons.js";
import { el } from "/inksync/util.js";

/** Mac 上的图标：和别处同一套图形（icons.js），线细一点。``size`` 是屏幕上的点数。 */
export function macIcon(name, size = 20) {
  return icon(name, size, { weight: 1.74, cls: "mic" });
}

/**
 * 顶栏和选项条上的按钮：没有 title（悬停提示是 watchTips 画的，带快捷键），aria-label 给读屏。
 * ``name`` 是图标，空串就不画；``key`` 是快捷键，写在提示里；``label`` 是图标后面的字，``size`` 是图标的大小。
 */
export function barButton(name, tip, onClick, { key = null, cls = "", label = "", size = 20 } = {}) {
  return el("button", {
    class: `tb ${cls}`.trim(),
    type: "button",
    "aria-label": tip,
    "data-tip": tip,
    "data-key": key || undefined,
    html: name ? macIcon(name, size) : "",
    onclick: onClick,
  }, label ? [el("span", { class: "lbl", text: label })] : []);
}

/**
 * 悬停提示：指针停在带 data-tip 的东西上 0.6 秒，在它下面出一个深色小条（名字和快捷键）。
 * 刚收起一个提示的半秒内移到下一个，0.06 秒就出来，顺着一排按钮扫过去不用每个都等。
 * 手指、按下、离开窗口都收起；弹出了菜单的按钮（.open）不出提示。带 data-tip-cut 的（白板名）只在字被
 * 截断时才出：名字全看得见，再说一遍是多余的。
 */
export function watchTips(root) {
  let timer = 0;
  let node = null;
  let target = null;
  let warm = 0;
  const hide = () => {
    clearTimeout(timer);
    if (node) {
      node.remove();
      node = null;
      warm = performance.now();
    }
    target = null;
  };
  root.addEventListener("pointerover", (event) => {
    const hit = event.target.closest ? event.target.closest("[data-tip]") : null;
    if (hit === target) return;
    hide();
    target = hit;
    if (!hit || event.pointerType === "touch") return;
    timer = setTimeout(
      () => {
        if (!hit.isConnected || hit.classList.contains("open") || hit.disabled) return;
        if (hit.dataset.tipCut !== undefined && hit.scrollWidth <= hit.clientWidth) return;
        node = el("div", { class: "tipbox", role: "tooltip" }, [
          document.createTextNode(hit.dataset.tip),
          hit.dataset.key ? el("kbd", { text: hit.dataset.key }) : null,
        ]);
        root.append(node);
        const r = hit.getBoundingClientRect();
        const w = node.offsetWidth;
        const h = node.offsetHeight;
        let top = r.bottom + 7;
        if (top + h > innerHeight - 6) top = r.top - h - 7;
        node.style.left = `${Math.min(Math.max(r.left + r.width / 2 - w / 2, 6), innerWidth - w - 6)}px`;
        node.style.top = `${top}px`;
      },
      performance.now() - warm < 500 ? 60 : 600
    );
  });
  root.addEventListener("pointerdown", hide, true);
  root.addEventListener("pointerleave", hide);
  addEventListener("blur", hide);
  return hide;
}
