// 对话框：确认、只读提示。（关于白板是 macOS 自己的关于窗口，见 whiteboard/appmenu.py）
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。
// 从 ui.js 原样搬过来，只是换了个文件放。

import { icon } from "./icons.js";
import { leave } from "./motion.js";
import { el, isComposing } from "/inksync/util.js";

/** 对话框里的文字按钮。title 和文字一样，按钮靠文字认，不靠图标。 */
function textButton(text, onclick, kind = "") {
  return el("button", { class: `lib-btn${kind ? ` ${kind}` : ""}`, type: "button", title: text, text, onclick });
}

// 开着的对话框（淡出中的不算）
const presented = new Set();

/** 有没有确认框或只读提示开着。开着时按键都归它：白板库先于对话框听到按键，要自己让开。 */
export function dialogOpen() {
  return presented.size > 0;
}

/**
 * 把 scrim 挂上页面，返回关掉它的函数：淡出（motion.js），按 Esc 等于点 ``onEscape``
 * 那个按钮（不给就是直接关）。别的键不传给后面的白板和白板库，回车和空格也按不到后面的按钮。
 * 几个叠着时按键归最上面那个；输入法选词时的 Esc 是取消选词，不关对话框。
 */
export function present(root, scrim, onEscape = null) {
  const before = document.activeElement;
  const keys = (event) => {
    if ([...presented].at(-1) !== scrim) return;
    event.stopImmediatePropagation();
    if (isComposing(event)) return;
    if (event.key === "Escape") {
      event.preventDefault();
      if (onEscape) onEscape();
      else close();
    } else if ((event.key === "Enter" || event.key === " ") && !scrim.contains(event.target)) event.preventDefault();
  };
  const close = () => {
    if (!presented.delete(scrim)) return;
    removeEventListener("keydown", keys, true);
    // 焦点还给原来的地方，接着用键盘的人不用重新走一遍
    if (scrim.contains(document.activeElement) && before && before.isConnected) before.focus({ preventScroll: true });
    leave(scrim);
  };
  presented.add(scrim);
  addEventListener("keydown", keys, true);
  root.append(scrim);
  const dialog = scrim.querySelector(".dialog");
  dialog.tabIndex = -1;
  dialog.focus({ preventScroll: true });
  return close;
}

export function installDialogs(proto) {
  Object.assign(proto, methods);
}

const methods = {
  /**
   * 问一句再动手。``question`` 说要做的事（不用问号，docs/ui-text.md），``verb`` 是
   * 确认按钮上的动词，``note`` 是可选的第二句。图标只是陪衬，Mac 上不画（原型的确认框只有字）。
   */
  confirm(iconName, question, onYes, { verb = "确定", note = "" } = {}) {
    let close = null;
    const scrim = el("div", { class: "scrim", onclick: () => close() });
    const dialog = el("div", { class: "dialog ask", role: "alertdialog", "aria-label": question }, [
      this.touchDevice ? el("div", { class: "ask-icon", html: icon(iconName, 28) }) : null,
      el("p", { class: "ask-text", text: question }),
      note ? el("p", { class: "ask-note", text: note }) : null,
      // 和 macOS 的提醒框一样用文字按钮：取消在左，要动手的那个在右、红色
      el("div", { class: "ask-actions" }, [
        textButton("取消", () => close()),
        textButton(verb, () => {
          close();
          onYes();
        }, "danger"),
      ]),
    ]);
    scrim.append(dialog);
    dialog.addEventListener("click", (event) => event.stopPropagation());
    close = present(this.root, scrim);
  },

  /**
   * 白板以只读方式打开时的提示。``locked.reason`` 见服务端 store.open_board。
   * 两句话：出了什么事，能怎么办（docs/ui-text.md）。有管理权限的设备多一个
   * 「仍然编辑」：是用户自己的选择，服务端会先备份原文件。
   */
  showLocked(locked, onUnlock) {
    const newer = locked.reason === "newer";
    const text = newer ? "这块白板由更新版本保存" : "无法完整读取这块白板";
    const canUnlock = this.may("manage");
    this.hideLocked();
    const scrim = el("div", { class: "scrim" });
    let dismiss = null;
    const close = () => {
      dismiss();
      if (this.lockedDialog && this.lockedDialog.scrim === scrim) this.lockedDialog = null;
    };
    this.lockedDialog = { scrim, close };
    const actions = [textButton("保持只读", close, canUnlock ? "" : "primary")];
    if (canUnlock) {
      actions.push(
        textButton("仍然编辑", () => {
          close();
          onUnlock();
        }, "danger"),
      );
    }
    const dialog = el("div", { class: "dialog ask locked" }, [
      this.touchDevice ? el("div", { class: "ask-icon", html: icon("info", 28) }) : null,
      el("p", { class: "ask-text", text }),
      el("p", {
        class: "ask-note",
        text: canUnlock ? "仍然编辑会先备份原文件" : "可以在 Mac 上选择仍然编辑",
      }),
      el("div", { class: "ask-actions" }, actions),
    ]);
    scrim.append(dialog);
    dialog.addEventListener("click", (event) => event.stopPropagation());
    // Esc 等于「保持只读」
    dismiss = present(this.root, scrim, close);
  },

  hideLocked() {
    if (this.lockedDialog) this.lockedDialog.close();
    this.lockedDialog = null;
  },

  confirmClear() {
    this.confirm("trash", "清空这块白板", () => this.actions.onClear(), { verb: "清空" });
  },
};
