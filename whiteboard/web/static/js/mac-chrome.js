// Mac 窗口（和电脑上的浏览器）的外框零件：一套 20 格的线稿图标、三支笔的图标、顶栏按钮和悬停提示。
//
// 照 2026-12-21 用户给的重新设计（设计稿 https://claude.ai/artifact/J5creKwDbtwGtYeFdu1Zm1，
// 可以操作的原型 https://claude.ai/artifact/TtFvMWJjLxX3XCedScLiWj）：一条实色顶栏，工具是一组分段控件，
// 颜色、粗细这些放在工具下面的选项条里。触摸设备不用这里的东西。

import { el } from "/inksync/util.js";

/** 20 格、1.45 粗的线稿（原型里的那一套）。 */
const MAC_ICONS = {
  select: '<path d="M5.2 3.4v12l3.1-2.9 2.3 4.7 2-1-2.3-4.6 4.3-.3z"/>',
  eraser:
    '<path d="M8.4 16.2 4.2 12a1.5 1.5 0 0 1 0-2.1l6.5-6.5a1.5 1.5 0 0 1 2.1 0l3.9 3.9a1.5 1.5 0 0 1 0 2.1l-6.5 6.8M7 7.1l5.8 5.8M6.4 16.2h10"/>',
  text: '<path d="M4.8 5.7V4.3h10.4v1.4M10 4.3v11.4M8.1 15.7h3.8"/>',
  undo: '<path d="M7.4 4.6 4 8l3.4 3.4M4 8h7.6a4.2 4.2 0 0 1 0 8.4H9.4"/>',
  redo: '<path d="M12.6 4.6 16 8l-3.4 3.4M16 8H8.4a4.2 4.2 0 0 0 0 8.4h2.2"/>',
  boards:
    '<rect x="3.2" y="3.2" width="5.8" height="5.8" rx="1.4"/><rect x="11" y="3.2" width="5.8" height="5.8" rx="1.4"/>' +
    '<rect x="3.2" y="11" width="5.8" height="5.8" rx="1.4"/><rect x="11" y="11" width="5.8" height="5.8" rx="1.4"/>',
  share:
    '<path d="M10 12.2V2.9M6.9 5.8 10 2.7l3.1 3.1M7 8.6H5.6A1.6 1.6 0 0 0 4 10.2v5.6a1.6 1.6 0 0 0 1.6 1.6h8.8a1.6 1.6 0 0 0 1.6-1.6v-5.6a1.6 1.6 0 0 0-1.6-1.6H13"/>',
  sliders:
    '<path d="M3.4 6.4h5.2M12.8 6.4h3.8M3.4 13.6h2.4M10 13.6h6.6"/><circle cx="10.7" cy="6.4" r="2.1"/><circle cx="7.9" cy="13.6" r="2.1"/>',
  ipad: '<rect x="4.6" y="2.6" width="10.8" height="14.8" rx="2"/><path d="M8.8 15h2.4"/>',
  mac: '<rect x="4" y="4.4" width="12" height="8.2" rx="1.4"/><path d="M2.2 15.4h15.6"/>',
  browser: '<rect x="2.8" y="3.8" width="14.4" height="9.8" rx="1.6"/><path d="M7.4 16.6h5.2M10 13.6v3"/>',
  folder:
    '<path d="M2.8 6.2a1.6 1.6 0 0 1 1.6-1.6h3l1.7 1.9h6.5a1.6 1.6 0 0 1 1.6 1.6v6.5a1.6 1.6 0 0 1-1.6 1.6H4.4a1.6 1.6 0 0 1-1.6-1.6z"/>',
  minus: '<path d="M5.6 10h8.8"/>',
  plus: '<path d="M5.6 10h8.8M10 5.6v8.8"/>',
  trash:
    '<path d="M3.8 5.6h12.4M7.8 5.6V4.4a1.2 1.2 0 0 1 1.2-1.2h2a1.2 1.2 0 0 1 1.2 1.2v1.2M5.4 5.6l.7 9.9a1.6 1.6 0 0 0 1.6 1.5h4.6a1.6 1.6 0 0 0 1.6-1.5l.7-9.9M8.5 8.6v5.2M11.5 8.6v5.2"/>',
  dup: '<rect x="7" y="7" width="9.8" height="9.8" rx="2"/><path d="M13 4.9v-.3A1.6 1.6 0 0 0 11.4 3H4.6A1.6 1.6 0 0 0 3 4.6v6.8A1.6 1.6 0 0 0 4.6 13h.3M11.9 9.7v4.4M9.7 11.9h4.4"/>',
  down: '<path d="m5 7.6 5 5 5-5"/>',
  updown: '<path d="m6.8 8 3.2-3.2L13.2 8M6.8 12l3.2 3.2 3.2-3.2"/>',
  size: '<path d="M2.6 15.6 6.4 5h.8L11 15.6M4 12h5.6M17.2 15.6v-4.1a2 2 0 0 0-2-2c-1 0-1.8.4-2.1 1.2M17.2 12.5H15a1.6 1.6 0 0 0 0 3.2c1.2 0 2.2-.9 2.2-2.1"/>',
};

/** 一个 20 格的图标；``size`` 是屏幕上的点数。 */
export function macIcon(name, size = 20) {
  return `<svg class="mic" viewBox="0 0 20 20" width="${size}" height="${size}" aria-hidden="true">${MAC_ICONS[name] || ""}</svg>`;
}

/** 三支笔：竖着的笔身各有各的笔尖，笔尖填的是这支笔现在的颜色。 */
const PEN_BODY = {
  pen: ["M8 3a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v8.2l-3 8.4-3-8.4z", "M8 11.2h6l-3 8.4z"],
  marker: ["M6.5 3a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v7.2l-2.4 2.2H8.9l-2.4-2.2z", "M8.9 12.4h4.2v5a2.1 2.1 0 0 1-4.2 0z"],
  highlighter: ["M5.5 3a1 1 0 0 1 1-1h9a1 1 0 0 1 1 1v6.4l-2 2.2h-7l-2-2.2z", "M7.5 11.6h7v8.1l-7-2.5z"],
};

export function penIcon(kind, color) {
  const [body, tip] = PEN_BODY[kind];
  return (
    `<svg class="mic" viewBox="0 0 22 22" width="22" height="22" aria-hidden="true">` +
    `<path d="${body}"/><path class="pen-tip" d="${tip}" style="fill:${color}"/></svg>`
  );
}

/**
 * 顶栏和选项条上的按钮：没有 title（悬停提示是 watchTips 画的，带快捷键），aria-label 给读屏。
 * ``key`` 是快捷键，写在提示里。
 */
export function barButton(name, tip, onClick, { key = null, cls = "" } = {}) {
  return el("button", {
    class: `tb ${cls}`.trim(),
    type: "button",
    "aria-label": tip,
    "data-tip": tip,
    "data-key": key || undefined,
    html: macIcon(name),
    onclick: onClick,
  });
}

/**
 * 悬停提示：指针停在带 data-tip 的东西上 0.6 秒，在它下面出一个深色小条（名字和快捷键）。
 * 刚收起一个提示的半秒内移到下一个，0.06 秒就出来，顺着一排按钮扫过去不用每个都等。
 * 手指、按下、离开窗口都收起；弹出了菜单的按钮（.open）不出提示。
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
