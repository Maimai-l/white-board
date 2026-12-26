// 消息条：几条同时在时往下排开，最多三条。
//
// 有的消息要用户看到：出错的（close 图标）、进行中的（以省略号结尾）、第二行告诉用户怎么办的
// （docs/ui-text.md 规则 3、4）、上面有按钮的，和调用的地方说了 keep 的。别的是普通消息，例如「iPad 已连接」。放满三条之后，再来的顶掉
// 最早的普通消息；三条都要看到时，新来的等着，空出位置再显示，不会丢。

import { leave } from "./motion.js";
import { icon } from "./icons.js";
import { el } from "/inksync/util.js";

const MOST = 3;

function matters(text, iconName) {
  return iconName === "close" || Array.isArray(text) || text.endsWith("…");
}

/** 一句是一个 span，两句时每句一行。 */
function lines(text) {
  if (!Array.isArray(text)) return el("span", { text });
  return el("span", { class: "notice-lines" }, text.map((line) => el("span", { text: line })));
}

export class Notices {
  constructor(root) {
    this.root = root;
    this.stack = null;
    this.shown = [];
    this.waiting = [];
  }

  /**
   * 显示一条，``ms`` 毫秒后收起（``Infinity`` 是一直留着），点一下也收起。返回收起它的函数，上面还有：
   * ``update(text, icon, ms)`` 原地换成另一句（进行中的变成结果）、重新计时，已经收起了就另起一条；
   * ``open()`` 还在屏幕上（或者在等位置）。
   * ``more``：``action`` 是右边的按钮 ``{ label, run }``，点了也收起；``keep`` 是这一条要给用户看到。
   */
  show(text, iconName, ms, more = {}) {
    const note = { node: el("div", { class: "notice" }), timer: 0 };
    note.node.addEventListener("click", () => this.close(note));
    this.fill(note, text, iconName, ms, more);
    this.place(note);
    const close = () => this.close(note);
    close.open = () => this.shown.includes(note) || this.waiting.includes(note);
    close.update = (next, nextIcon = iconName, nextMs = ms, nextMore = {}) => {
      if (!close.open()) return this.show(next, nextIcon, nextMs, nextMore);
      this.fill(note, next, nextIcon, nextMs, nextMore);
      if (this.shown.includes(note)) this.count(note);
      return close;
    };
    return close;
  }

  fill(note, text, iconName, ms, { action = null, keep = false }) {
    note.node.innerHTML = icon(iconName);
    note.node.append(lines(text));
    if (action) note.node.append(el("button", { class: "notice-action", type: "button", text: action.label, onclick: action.run }));
    note.matters = keep || !!action || matters(text, iconName);
    note.ms = ms;
    note.stale = Date.now() + ms;
  }

  place(note) {
    if (this.shown.length >= MOST) {
      const oldest = this.shown.find((other) => !other.matters);
      if (!oldest) {
        this.waiting.push(note);
        return;
      }
      this.drop(oldest);
    }
    if (!this.stack || !this.stack.isConnected) {
      this.stack = el("div", { id: "notices", role: "status", "aria-live": "polite" });
      this.root.append(this.stack);
    }
    this.shown.push(note);
    this.stack.append(note.node);
    this.count(note);
  }

  count(note) {
    clearTimeout(note.timer);
    if (Number.isFinite(note.ms)) note.timer = setTimeout(() => this.close(note), note.ms);
  }

  drop(note) {
    clearTimeout(note.timer);
    this.shown = this.shown.filter((other) => other !== note);
    leave(note.node);
  }

  close(note) {
    this.waiting = this.waiting.filter((other) => other !== note);
    if (!this.shown.includes(note)) return;
    this.drop(note);
    // 普通消息等得太久就不说了：「iPad 已断开」过半分钟再冒出来，说的已经不是现在的事
    this.waiting = this.waiting.filter((other) => other.matters || other.stale > Date.now());
    const next = this.waiting.find((other) => other.matters) || this.waiting[0];
    if (!next) return;
    this.waiting = this.waiting.filter((other) => other !== next);
    this.place(next);
  }
}
