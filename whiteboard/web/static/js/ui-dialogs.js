// 对话框：确认、只读提示。（关于白板是 macOS 自己的关于窗口，见 whiteboard/appmenu.py）
//
// 这些方法装到 UI.prototype 上（见 ui.js 末尾），里面的 this 就是那个 UI。
// 从 ui.js 原样搬过来，只是换了个文件放。

import { icon } from "./icons.js";
import { leave } from "./motion.js";
import { openOverlay } from "./overlays.js";
import { el } from "/inksync/util.js";

// 只读的原因里，一点内容都还没读到的：文件不在、文件打不开（docs/format.zh-CN.md）
const NOT_READ = new Set(["missing", "unreadable"]);

/** 对话框里的文字按钮。title 和文字一样，按钮靠文字认，不靠图标。 */
function textButton(text, onclick, kind = "") {
  return el("button", { class: `lib-btn${kind ? ` ${kind}` : ""}`, type: "button", title: text, text, onclick });
}

/**
 * 把 scrim 挂上页面，返回关掉它的函数：淡出（motion.js），按 Esc 等于点 ``onEscape``
 * 那个按钮（不给就是直接关）。按键归谁见 overlays.js。
 */
export function present(root, scrim, onEscape = null) {
  const before = document.activeElement;
  let dismiss = null;
  const close = () => {
    if (!dismiss) return;
    dismiss();
    dismiss = null;
    // 焦点还给原来的地方，接着用键盘的人不用重新走一遍
    if (scrim.contains(document.activeElement) && before && before.isConnected) before.focus({ preventScroll: true });
    leave(scrim);
  };
  root.append(scrim);
  dismiss = openOverlay({ kind: "dialog", node: scrim, onEscape: onEscape || close });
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
   * 确认按钮上的动词，``note`` 是可选的说明，一句或者几句（各占一行）。图标只是陪衬，Mac 上不画（原型的确认框只有字）。
   */
  confirm(iconName, question, onYes, { verb = "确定", note = "" } = {}) {
    let close = null;
    const scrim = el("div", { class: "scrim", onclick: () => close() });
    const dialog = el("div", { class: "dialog ask", role: "alertdialog", "aria-label": question }, [
      this.touchDevice ? el("div", { class: "ask-icon", html: icon(iconName, 28) }) : null,
      el("p", { class: "ask-text", text: question }),
      note ? el("p", { class: "ask-note" }, [note].flat().map((line) => el("span", { text: line }))) : null,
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
   * 「仍然编辑」：是用户自己的选择，服务端会先备份原文件。内容还没读到的（NOT_READ）没有这个按钮，
   * 服务端也不会解除：文件回来几秒内会自己打开，提示跟着收起来。
   */
  showLocked(locked, onUnlock) {
    const newer = locked.reason === "newer";
    const text = newer ? "这块白板由更新版本保存" : "无法完整读取这块白板";
    const read = !NOT_READ.has(locked.reason);
    const canUnlock = read && this.may("manage");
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
      read ? el("p", { class: "ask-note", text: canUnlock ? "仍然编辑会先备份原文件" : "可以在 Mac 上选择仍然编辑" }) : null,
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
