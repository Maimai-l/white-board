// Mac 上换了界面（装了新版本，取到了补丁，恢复了上一版），开着的页面还是旧的：等手上的事都做完、停下来，再重新载入。
// 设计见 docs/backlog/045-web-hotfix.md。
//
// - 正写着、擦着、裁着图、打着字、开着对话框，或者有笔迹还没送到 Mac：都先不动。
// - 做完以后还要停 5 秒。这期间又碰了页面，就从头数。
// - 等的时候 Mac 又换了一次：载入的是最新的那份；换回了这个页面自己这一份，就不用载入了。
// - 重新载入以后还是原来那块板、那个位置和缩放、那件工具；是补丁的话说一声。

import { isTextField } from "/inksync/util.js";
import { BUILD } from "/inksync/version.js";
import { overlayOpen } from "./overlays.js";

// 停下来多久才重新载入（毫秒）
const QUIET_MS = 5000;
// 连着 Mac，同一笔却这么久没有回执：不会有了，多半就是要修的问题。它记在这台设备上，重新载入以后接着送
const UNANSWERED_MS = 60000;
// 换成过哪一份：同一份只重新载入一次，载入了还是旧的也不会转圈
const DONE_KEY = "inksync.reloaded";
// 重新载入之前停在哪里
const LEFT_KEY = "whiteboard.left";
const TOUCHES = ["pointerdown", "pointermove", "pointerup", "pointercancel", "keydown", "wheel"];

/** Mac 现在用的是哪一份界面（构建号）。没有回音是 null。 */
export async function macBuild() {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 3000);
  try {
    const reply = await fetch("/inksync/version.js", { cache: "no-store", signal: abort.signal });
    if (!reply.ok) return null;
    const [, build] = /BUILD = "([^"]*)"/.exec(await reply.text()) || [];
    return build || "";
  } catch (err) {
    console.warn("renew.js macBuild：Mac 没有回音", err);
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/** 从 ``from`` 到 ``to`` 是不是装上了更新的补丁：构建号是「出厂的+补丁号」。 */
export function patched(from, to) {
  const [base, number] = to.split("+");
  const [was, before] = from.split("+");
  return base === was && Number(number || 0) > Number(before || 0);
}

export class Renewal {
  constructor(app) {
    this.app = app;
    this.waiting = false;
    this.touchedAt = 0;
    this.oldest = null; // 最早没有回执的那一件，和从什么时候开始等它
  }

  /** Mac 上的和这个页面不一样了。等着的时候再来一次也只有一轮。 */
  soon() {
    if (this.waiting) return;
    this.waiting = true;
    this.touch = (event) => {
      // 悬停不算：笔、鼠标停在上面会一直动
      if (event.type !== "pointermove" || event.buttons) this.touchedAt = performance.now();
    };
    for (const type of TOUCHES) addEventListener(type, this.touch, { capture: true, passive: true });
    this.touchedAt = performance.now();
    this.attempt();
  }

  stop() {
    this.waiting = false;
    for (const type of TOUCHES) removeEventListener(type, this.touch, { capture: true });
  }

  /** 有做到一半的事，重新载入会丢：正写着、擦着，正在打字，裁着图，开着对话框，输入框里的字改过、没提交。 */
  midway() {
    const { input } = this.app;
    if (input.draw || input.erase || this.app.text.session || this.app.pictureTool.crop) return true;
    // 只读查看应用的白板，载入以后回不到那里
    if (["dialog", "adjust", "viewer"].some((kind) => overlayOpen(kind))) return true;
    return [...document.querySelectorAll("input, textarea")].some((field) => {
      if (!isTextField(field) || field.readOnly || !field.value || !field.getClientRects().length) return false;
      return field === document.activeElement || field.value !== field.defaultValue;
    });
  }

  /** 有笔迹、图片还没送到。断着的一直等；服务端不收、留着的不算，等也没有用。 */
  undelivered() {
    const { net, pictures } = this.app;
    const [item] = [...net.outbox.filter(({ held }) => !held), ...pictures.waiting.values()];
    if (!item || net.refused) return false;
    const now = performance.now();
    const name = item.cid || item.src;
    if (!net.joined || !this.oldest || this.oldest.name !== name) this.oldest = { name, since: now };
    return now - this.oldest.since < UNANSWERED_MS;
  }

  busy() {
    if (!this.midway() && !this.undelivered()) return false;
    this.touchedAt = performance.now(); // 从做完、送到的时候数起
    return true;
  }

  async attempt() {
    const quiet = () => !this.busy() && performance.now() - this.touchedAt >= QUIET_MS;
    if (!quiet()) {
      const left = QUIET_MS - (performance.now() - this.touchedAt);
      setTimeout(() => this.attempt(), Math.min(Math.max(left, 50), 1000));
      return;
    }
    // 重新载入要从 Mac 取页面：这时 Mac 又没了的话，开着的白板就换成一页打不开，什么都写不了
    const build = await macBuild();
    if (build === BUILD) {
      this.stop();
      return;
    }
    if (build) {
      if (this.done(build)) {
        this.stop();
        return;
      }
      this.app.persist();
      await new Promise((resolve) => setTimeout(resolve, 300)); // 让它写进盘里
      // 问 Mac、写盘的那一会儿里可能又开始写、打开了对话框
      if (quiet()) {
        this.reload(build);
        return;
      }
    }
    setTimeout(() => this.attempt(), 1000);
  }

  /** 已经为这一份重新载入过。记不住的（sessionStorage 用不了）也算：不自动重新载入，免得反复刷新。 */
  done(build) {
    try {
      return sessionStorage.getItem(DONE_KEY) === build;
    } catch (err) {
      console.warn("renew.js done：用不了 sessionStorage，不自动重新载入", err);
      return true;
    }
  }

  reload(build) {
    const { state, viewport, ui } = this.app;
    const { x, y, scale } = viewport;
    const left = { build: BUILD, board: state.id, view: { x, y, scale }, tool: ui.tools.current };
    try {
      sessionStorage.setItem(DONE_KEY, build);
      sessionStorage.setItem(LEFT_KEY, JSON.stringify(left));
    } catch (err) {
      console.warn("renew.js reload：记不下停在哪里，不自动重新载入", err);
      this.stop();
      return;
    }
    location.reload();
  }

  /** 页面刚打开、还没有载入白板时调用：接着重新载入之前的样子。 */
  resume() {
    let left = null;
    try {
      left = JSON.parse(sessionStorage.getItem(LEFT_KEY) || "null");
      sessionStorage.removeItem(LEFT_KEY);
    } catch (err) {
      console.warn("renew.js resume：读不出重新载入之前停在哪里", err);
    }
    if (!left) return;
    // 位置和工具平时也记着，不过是整个浏览器共用的：别的标签页可能刚改过
    if (left.board) this.app.views.set(left.board, left.view);
    this.app.ui.tools.select(left.tool);
    if (patched(left.build, BUILD)) this.app.ui.message("已修复一个问题", "check");
  }
}
