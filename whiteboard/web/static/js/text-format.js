// 文字框的格式条（docs/backlog/023-text-editing.md，设计稿「格式条」）：编辑或选中文字框时浮在框的上方，
// 框贴着窗口顶边时放到框下面。从左到右：字号（图标加数字，菜单里四档各用自己的大小预览，
// 下面是放大 ⌘+、缩小 ⌘−）、粗体、颜色（菜单里五种颜色）。
//
// 按钮按下时不抢焦点（pointerdown 里 preventDefault），编辑中的光标和选中的字留在编辑器里。
// 改什么由 text-tool.js 决定：编辑中粗体只管选中的字，字号和颜色管整个框。

import { el } from "/inksync/util.js";

// 字号的四档：在默认字号上乘这么多（text-tool.js 的 defaultSize 是「中」那一档）
export const SIZE_STEPS = [0.75, 1, 1.5, 2.25];
// 文字的颜色：黑、蓝、红、绿、橙、白（黄字在白纸上看不清，换成橙）
export const TEXT_COLORS = [
  { value: "#1c1c1e", name: "黑色" },
  { value: "#007aff", name: "蓝色" },
  { value: "#ff3b30", name: "红色" },
  { value: "#34c759", name: "绿色" },
  { value: "#ff9500", name: "橙色" },
  // 深色的幻灯片、照片上写字用（新框落在深色上时默认就是白字）
  { value: "#ffffff", name: "白色" },
];
// 菜单里预览字最大画多大（屏幕像素），再大菜单就撑破了
const PREVIEW_MAX_PX = 34;
const PREVIEW_MIN_PX = 11;
const GAP = 8;
// 格式条不能盖住的东西：角上的两组按钮、工具栏、笔具盘
const CHROME = "#topleft, #topright, #toolbar, #pk-host .pk-picker";

const CHEVRON =
  '<svg aria-hidden="true" width="10" height="10" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 4.5l3 3 3-3"/></svg>';
const SIZE_ICON =
  '<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M2 19L8 5l6 14M4.4 14h7.2"/><path d="M14.5 19l4-9 4 9M16 16h5"/></svg>';

function keepFocus(node) {
  node.addEventListener("pointerdown", (event) => event.preventDefault());
  node.addEventListener("mousedown", (event) => event.preventDefault());
  return node;
}

/** 字号显示成几：取整，小于 10 的留一位小数。 */
export function sizeLabel(fs) {
  return fs >= 10 ? String(Math.round(fs)) : String(Math.round(fs * 10) / 10);
}

// 垃圾桶：和 SF Symbols 的 trash 一样的轮廓，线宽跟格式条上的其他图标一致
const TRASH_ICON =
  '<svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M3 4.75h12M7.25 4.75V3.5a1 1 0 0 1 1-1h1.5a1 1 0 0 1 1 1v1.25M4.75 4.75l.7 9.6a1.25 1.25 0 0 0 1.25 1.15h4.6a1.25 1.25 0 0 0 1.25-1.15l.7-9.6M7.5 7.75v4.75M10.5 7.75v4.75"/></svg>';

export class TextFormatBar {
  /**
   * ``actions``：``size(fs)``、``bold()``、``color(value)``、``step(delta)``（放大缩小一档）、``remove()``（删除这个框）。
   */
  constructor(parent, actions, touch) {
    this.actions = actions;
    this.state = { fs: 18, presets: [], bold: false, color: TEXT_COLORS[0].value };
    this.menu = null;
    this.sizeButton = keepFocus(
      el("button", { class: "tf-btn tf-size", type: "button", title: "字号", "aria-haspopup": "menu", onclick: () => this.toggleMenu("size") })
    );
    this.sizeNumber = el("span", { class: "tf-number" });
    this.sizeButton.insertAdjacentHTML("afterbegin", SIZE_ICON);
    this.sizeButton.append(this.sizeNumber);
    this.sizeButton.insertAdjacentHTML("beforeend", CHEVRON);
    this.boldButton = keepFocus(
      el("button", { class: "tf-btn tf-bold", type: "button", title: "粗体 ⌘B", "aria-label": "粗体", "aria-pressed": "false", text: "B", onclick: () => this.actions.bold() })
    );
    this.colorDot = el("span", { class: "tf-dot" });
    this.colorButton = keepFocus(
      el("button", { class: "tf-btn tf-color", type: "button", title: "颜色", "aria-label": "颜色", "aria-haspopup": "menu", onclick: () => this.toggleMenu("color") }, [this.colorDot])
    );
    this.colorButton.insertAdjacentHTML("beforeend", CHEVRON);
    // 删除：只在选中框（不在打字）时出现。用户 2026-12-17：只能选中再按 delete，鼠标一个人做不完
    this.removeSep = el("span", { class: "tf-sep tf-remove-sep" });
    this.removeButton = keepFocus(
      el("button", { class: "tf-btn tf-remove", type: "button", title: "删除 ⌫", "aria-label": "删除", onclick: () => this.actions.remove() })
    );
    this.removeButton.insertAdjacentHTML("afterbegin", TRASH_ICON);
    this.node = el("div", { class: `text-format${touch ? " is-touch" : ""}`, role: "toolbar", "aria-label": "文字格式", hidden: "" }, [
      this.sizeButton,
      el("span", { class: "tf-sep" }),
      this.boldButton,
      this.colorButton,
      this.removeSep,
      this.removeButton,
    ]);
    this.popover = keepFocus(el("div", { class: "text-format-menu", role: "menu", hidden: "" }));
    parent.append(this.node, this.popover);
  }

  /** 显示在屏幕矩形 ``rect``（相对 parent 的 left/top/right/bottom）上方，放不下就放下面。 */
  show(rect, state) {
    this.state = { ...this.state, ...state };
    this.sizeNumber.textContent = sizeLabel(this.state.fs);
    this.sizeButton.setAttribute("aria-label", `字号 ${sizeLabel(this.state.fs)}`);
    this.boldButton.setAttribute("aria-pressed", String(!!this.state.bold));
    this.boldButton.classList.toggle("is-on", !!this.state.bold);
    this.colorDot.style.background = this.state.color;
    for (const node of [this.removeSep, this.removeButton]) node.style.display = this.state.removable ? "" : "none";
    const node = this.node;
    node.hidden = false;
    const height = node.offsetHeight;
    const width = node.offsetWidth;
    const parent = node.parentElement.getBoundingClientRect();
    const left = Math.max(8, Math.min(rect.left, parent.width - width - 8));
    const top = this.clearTop(rect, left, width, height, parent);
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
    if (this.menu) this.renderMenu();
  }

  /**
   * 格式条的上沿：框的上方；那里出了屏幕、或者会盖住角上的按钮和工具栏，就放到框下面。两边都不行（框占满
   * 了屏幕）就紧挨着上面那些按钮的下沿。
   */
  clearTop(rect, left, width, height, parent) {
    const root = this.node.closest("#ui") || document;
    const blocks = [...root.querySelectorAll(CHROME)]
      .map((node) => node.getBoundingClientRect())
      .filter((r) => r.width && r.height && r.left - parent.left < left + width && r.right - parent.left > left)
      .map((r) => ({ top: r.top - parent.top, bottom: r.bottom - parent.top }));
    const fits = (top) => top >= 8 && top + height <= parent.height - 8 && blocks.every((b) => top >= b.bottom || top + height <= b.top);
    const above = rect.top - GAP - height;
    if (fits(above)) return above;
    const below = rect.bottom + GAP;
    if (fits(below)) return below;
    const upper = blocks.filter((b) => b.top < parent.height / 2).map((b) => b.bottom);
    return Math.max(above, 8, ...upper.map((bottom) => bottom + GAP));
  }

  hide() {
    this.node.hidden = true;
    this.closeMenu();
  }

  get visible() {
    return !this.node.hidden;
  }

  toggleMenu(kind) {
    if (this.menu === kind) this.closeMenu();
    else {
      this.menu = kind;
      this.renderMenu();
    }
  }

  closeMenu() {
    this.menu = null;
    this.popover.hidden = true;
    this.popover.replaceChildren();
    this.sizeButton.setAttribute("aria-expanded", "false");
    this.colorButton.setAttribute("aria-expanded", "false");
  }

  renderMenu() {
    const popover = this.popover;
    const anchor = this.menu === "size" ? this.sizeButton : this.colorButton;
    popover.replaceChildren(...(this.menu === "size" ? this.sizeItems() : this.colorItems()));
    popover.classList.toggle("is-colors", this.menu === "color");
    popover.hidden = false;
    anchor.setAttribute("aria-expanded", "true");
    const parent = this.node.parentElement.getBoundingClientRect();
    const a = anchor.getBoundingClientRect();
    const height = popover.offsetHeight;
    let top = a.bottom - parent.top + 6;
    if (top + height > parent.height - 8) top = a.top - parent.top - 6 - height;
    popover.style.left = `${Math.max(8, Math.min(a.left - parent.left, parent.width - popover.offsetWidth - 8))}px`;
    popover.style.top = `${top}px`;
  }

  sizeItems() {
    const { fs, presets, scale } = this.state;
    const close = (n) => Math.abs(n - fs) < 0.01;
    const rows = presets.map((size) =>
      el(
        "button",
        {
          class: "tf-item",
          type: "button",
          role: "menuitemradio",
          "aria-checked": String(close(size)),
          onclick: () => {
            this.closeMenu();
            this.actions.size(size);
          },
        },
        [
          el("span", { class: "tf-check", "aria-hidden": "true", text: close(size) ? "✓" : "" }),
          el("span", {
            class: "tf-preview",
            text: "文字",
            style: { fontSize: `${Math.max(PREVIEW_MIN_PX, Math.min(PREVIEW_MAX_PX, size * (scale || 1)))}px` },
          }),
          el("span", { class: "tf-value", text: sizeLabel(size) }),
        ]
      )
    );
    const step = (label, shortcut, delta) =>
      el("button", { class: "tf-item tf-step", type: "button", role: "menuitem", onclick: () => this.actions.step(delta) }, [
        el("span", { class: "tf-check", "aria-hidden": "true" }),
        el("span", { class: "tf-label", text: label }),
        el("span", { class: "tf-value", text: shortcut }),
      ]);
    return [...rows, el("div", { class: "tf-menu-sep" }), step("放大", "⌘+", 1), step("缩小", "⌘−", -1)];
  }

  colorItems() {
    return TEXT_COLORS.map(({ value, name }) =>
      el(
        "button",
        {
          class: `tf-swatch${value === this.state.color ? " is-on" : ""}`,
          type: "button",
          role: "menuitemradio",
          "aria-checked": String(value === this.state.color),
          "aria-label": name,
          title: name,
          onclick: () => {
            this.closeMenu();
            this.actions.color(value);
          },
        },
        [el("span", { style: { background: value } })]
      )
    );
  }
}
