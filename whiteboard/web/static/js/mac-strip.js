// Mac 选项条上随选中的东西变的两种内容（docs/backlog/025-mac-ui-excalidraw.md 第 2 步，照用户给的原型）：
//
//   * 文字：字号（菜单里四档各用自己的大小写着，下面是放大、缩小）、粗体、六种颜色、删除；
//   * 选中笔迹或好几件东西：分组（选中的是一组时是取消分组）、已选几项、锁定、复制、删除；
//   * 选中一张图片：裁剪、向右旋转、锁定、复制、删除，和写在上面的一组时最前面是取消分组；裁剪时换成取消、完成。
//
// 都只建一次，之后在原地改：打字、平移白板时状态一直在变，每次重建的话，按到一半的按钮会被换掉。
// 选项条是哪一种由 ui.js 的 renderProps 决定。触摸设备上文字的选项还是框上方的格式条（text-format.js）。

import { el } from "/inksync/util.js";
import { barButton, macIcon } from "./mac-chrome.js";
import { TEXT_COLORS, sizeLabel } from "./text-format.js";
import { closeMenu, showMenu } from "./ui-menu.js";

// 颜色在选项条上的顺序（原型）：黑白、暖色、冷色
const COLOR_ORDER = ["#1c1c1e", "#ffffff", "#ff3b30", "#ff9500", "#34c759", "#007aff"];
// 字号菜单里预览字的大小（屏幕像素）：太小看不清，太大菜单撑得很高
const SAMPLE_MIN_PX = 12;
const SAMPLE_MAX_PX = 40;

/** 打字时点选项条，光标和选中的字留在编辑器里：按下时不让按钮抢焦点。 */
function keepFocus(node) {
  node.addEventListener("mousedown", (event) => event.preventDefault());
  return node;
}

export class TextStrip {
  /**
   * ``actions``：``size(fs)``、``step(delta)``（放大缩小一档）、``bold()``、``color(value)``、``remove()``。
   * ``menuOptions()`` 是开菜单时的参数（挂在哪、避开什么）。
   */
  constructor(actions, menuOptions) {
    this.actions = actions;
    this.menuOptions = menuOptions;
    this.state = null;
    this.number = el("span", { class: "size-num" });
    this.size = barButton("size", "字号", () => this.sizeMenu(), { cls: "size-btn" });
    this.size.setAttribute("aria-haspopup", "menu");
    this.size.innerHTML = macIcon("size", 18);
    this.size.append(this.number);
    this.size.insertAdjacentHTML("beforeend", macIcon("down", 9));
    this.bold = barButton("", "粗体", () => this.actions.bold(), { key: "⌘B", cls: "bold-btn" });
    this.bold.textContent = "B";
    this.colors = el("div", { class: "swatches", role: "radiogroup", "aria-label": "颜色" });
    for (const value of COLOR_ORDER) {
      const { name } = TEXT_COLORS.find((color) => color.value === value);
      const button = el("button", { class: "swatch", type: "button", role: "radio", "aria-label": name, "data-tip": name, onclick: () => this.actions.color(value) }, [el("i")]);
      button.dataset.color = value;
      button.style.setProperty("--c", value);
      this.colors.append(button);
    }
    this.trash = barButton("trash", "删除", () => this.actions.remove(), { key: "⌫" });
    this.trashSep = el("i", { class: "strip-sep" });
    this.node = keepFocus(el("div", { class: "strip-part" }, [this.size, this.bold, el("i", { class: "strip-sep" }), this.colors]));
  }

  /**
   * ``state``：fs、presets、scale、color、bold、removable（有没有框可以删）、idle（没有框，设的是下一个新框）。
   * 返回看得见的东西有没有变：打字、平移白板时每一下都会来，没变就不碰 DOM。
   */
  update(state) {
    this.state = state;
    const label = sizeLabel(state.fs);
    const shown = [label, !!state.bold, state.color, !!state.removable].join(" ");
    if (shown === this.shown) return false;
    this.shown = shown;
    this.number.textContent = label;
    this.size.setAttribute("aria-label", `字号 ${label}`);
    this.bold.setAttribute("aria-pressed", String(!!state.bold));
    for (const button of this.colors.children) {
      const on = button.dataset.color === state.color;
      button.classList.toggle("active", on);
      button.setAttribute("aria-checked", String(on));
    }
    if (state.removable) this.node.append(this.trashSep, this.trash);
    else {
      this.trashSep.remove();
      this.trash.remove();
    }
    return true;
  }

  closeMenu() {
    if (this.size.classList.contains("open")) closeMenu();
  }

  sizeMenu() {
    const { fs, presets, scale, idle } = this.state;
    const rows = presets.map((size) => ({
      label: sizeLabel(size),
      radio: true,
      checked: Math.abs(size - fs) < 0.01,
      node: el("span", {
        class: "size-sample",
        text: "文字",
        style: { fontSize: `${Math.max(SAMPLE_MIN_PX, Math.min(SAMPLE_MAX_PX, size * (scale || 1)))}px` },
      }),
      shortcut: sizeLabel(size),
      onSelect: () => this.actions.size(size),
    }));
    showMenu(
      [
        ...rows,
        "-",
        // 没有框时 ⌘+ ⌘− 缩放的是白板，不标在这里
        { label: "放大", shortcut: idle ? null : "⌘+", onSelect: () => this.actions.step(1) },
        { label: "缩小", shortcut: idle ? null : "⌘−", onSelect: () => this.actions.step(-1) },
      ],
      this.size,
      { ...this.menuOptions(), label: "字号", className: "size-menu", keepFocus: true, toggle: true }
    );
  }
}

/** 最前面的分组、取消分组：图标加文字，同一个位置，都不能做时没有。 */
class GroupingButton {
  constructor(act) {
    const button = (name, label, key) => barButton(name, label, () => act(name), { key, cls: "group-btn", label });
    this.buttons = { group: button("group", "分组", "⌘G"), ungroup: button("ungroup", "取消分组", "⇧⌘G") };
    this.sep = el("i", { class: "strip-sep" });
  }

  /** ``kind``："group"、"ungroup" 或者 ""，放在 ``node`` 的最前面。 */
  update(node, kind) {
    if (kind === (this.kind || "")) return;
    this.kind = kind;
    for (const one of [...Object.values(this.buttons), this.sep]) one.remove();
    if (kind) node.prepend(this.buttons[kind], this.sep);
  }
}

export class SelectionStrip {
  /** ``actions``：``duplicate()``、``remove()``、``group(动作)``（group、ungroup、lock）。 */
  constructor(actions) {
    this.note = el("span", { class: "strip-note" });
    this.grouping = new GroupingButton(actions.group);
    this.node = el("div", { class: "strip-part" }, [
      this.note,
      el("i", { class: "strip-sep" }),
      barButton("lock", "锁定", () => actions.group("lock")),
      barButton("dup", "复制", () => actions.duplicate(), { key: "⌘D" }),
      barButton("trash", "删除", () => actions.remove(), { key: "⌫" }),
    ]);
  }

  update(count, grouping) {
    this.note.textContent = `已选 ${count} 项`;
    this.grouping.update(this.node, grouping);
  }
}

export class PictureStrip {
  /** ``act(动作)``：startCrop、turn、lock、duplicate、remove、ungroup。 */
  constructor(act) {
    this.grouping = new GroupingButton(act);
    this.node = el("div", { class: "strip-part" }, [
      barButton("crop", "裁剪", () => act("startCrop")),
      barButton("turn", "向右旋转", () => act("turn")),
      barButton("lock", "锁定", () => act("lock")),
      el("i", { class: "strip-sep" }),
      barButton("dup", "复制", () => act("duplicate"), { key: "⌘D" }),
      barButton("trash", "删除", () => act("remove"), { key: "⌫" }),
    ]);
  }

  /** 选中的是图片和写在上面的一组吗。 */
  update(whole) {
    this.grouping.update(this.node, whole ? "ungroup" : "");
  }
}

export class CropStrip {
  /** ``act(动作)``：cancelCrop、finishCrop。 */
  constructor(act) {
    const button = (text, action, cls) => el("button", { type: "button", class: `strip-word ${cls}`.trim(), text, onclick: () => act(action) });
    this.node = el("div", { class: "strip-part" }, [
      el("span", { class: "strip-note strip-name", text: "裁剪" }),
      el("i", { class: "strip-sep" }),
      button("取消", "cancelCrop", ""),
      button("完成", "finishCrop", "is-main"),
    ]);
  }
}
