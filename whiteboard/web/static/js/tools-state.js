// 手里是哪件工具、每支笔的颜色和粗细、哪一种橡皮、文字工具开没开：全页只有这一份。
//
// 工具栏、笔具盘、选项条、快捷键、文字框的「编辑文字」都改这里（select、setInk、setEraserMode、setTextOn），
// 改了之后由 onChange 告诉大家，各自照着重画。谁也不另记一份：以前界面、笔具盘、手写板各有一份，换工具的
// 地方漏通知一份，亮着的和写出来的就不是一件（033 的 C1）。手写板（inksync）的 pad.tool 是照 forPad()
// 推过去的，只有 app.js 的 followTools 写它。
//
// 这个文件不 import 别的：node 的单元测试直接跑它（tests/js/tools-state.test.mjs）。

// 系统色：黑、灰、蓝、红、绿、橙、黄、紫。笔具盘的取色器能调出任意颜色，存下来的不限于这几个。
export const COLORS = [
  "#1c1c1e", "#8e8e93", "#007aff", "#ff3b30", "#34c759", "#ff9500", "#ffcc00", "#af52de",
];
// 五档粗细，和笔具盘的五档一一对应（每支笔记的是档位）
export const WIDTHS = [1.5, 3, 5, 8, 13];
// 两种橡皮。对象：碰到哪一笔就整笔删掉。像素：把笔画从扫过的地方切开，留下两头。
// 笔迹始终是矢量的，「像素」指的是擦起来的手感，不是真去抹位图。
// 橡皮的粗细不用手动调：对象橡皮擦一直是笔尖，像素橡皮擦跟着笔身角度走，
// 数值都在 input-erase.js 的 ERASER_* 里。
export const ERASER_MODES = [
  { key: "object", title: "对象橡皮擦" },
  { key: "pixel", title: "像素橡皮擦" },
];

export const INK_TOOLS = ["pen", "marker", "highlighter"];
// 各记一套颜色和粗细的
export const ALL_TOOLS = [...INK_TOOLS, "eraser"];
// 工具栏上能选的：写字的几支笔、橡皮，再加套索（圈选写好的笔迹，没有颜色和粗细，见 lasso.js）
// 和文字（文字框的字号、颜色在框上的格式条里改，见 text-tool.js）
export const PICKABLE_TOOLS = [...ALL_TOOLS, "lasso", "text"];

const TOOL_KEY = "whiteboard.tool";
const TEXT_KEY = "whiteboard.textTool";
const HEX = /^#[0-9a-fA-F]{6}$/;

/** 每件工具各记一套颜色和粗细，换笔不会把上一支的设置带过去。 */
const DEFAULT_INK = {
  pen: { color: COLORS[0], widthIndex: 1 },
  marker: { color: COLORS[3], widthIndex: 2 },
  highlighter: { color: COLORS[6], widthIndex: 3 },
  eraser: { color: COLORS[0], widthIndex: 0 },
};
// 笔具盘上这两支没改过时是那份实现自己的颜色和粗细（vendor 的 defaultTools）
const PICKER_INK = {
  marker: { color: "#157efa", widthIndex: 0 },
  highlighter: { color: "#fed031", widthIndex: 2 },
};

const same = (a, b) => a.color === b.color && a.widthIndex === b.widthIndex;

function readInk(raw, fallback) {
  const entry = { ...fallback };
  if (raw && typeof raw.color === "string" && HEX.test(raw.color)) entry.color = raw.color;
  if (raw && Number.isInteger(raw.widthIndex) && raw.widthIndex >= 0 && raw.widthIndex < WIDTHS.length) {
    entry.widthIndex = raw.widthIndex;
  }
  return entry;
}

export class ToolState {
  /** ``picker``：这台设备用笔具盘。``reportError``：听的人抛错时怎么记（inksync 的 report.js）。 */
  constructor({ picker = false, reportError = console.error } = {}) {
    this.reportError = reportError;
    this.listeners = new Set();
    this.broken = new Map(); // 用不了的工具和它的名字
    this.onRefused = null; // (名字)：有人选了用不了的工具
    this.load(picker);
  }

  load(picker) {
    let saved = null;
    let text = null;
    try {
      saved = JSON.parse(localStorage.getItem(TOOL_KEY) || "null");
      text = localStorage.getItem(TEXT_KEY);
    } catch (err) {
      console.warn("tools-state.js load：读不出上次的工具，从默认的开始", err);
    }
    saved = saved && typeof saved === "object" ? saved : {};
    // 老版本只存了一套颜色 / 粗细，摊给每件工具，升级上来不会突然变样
    const flat = saved.color !== undefined || saved.widthIndex !== undefined ? saved : null;
    this.inks = {};
    for (const key of ALL_TOOLS) {
      const entry = readInk(saved[key] || flat, DEFAULT_INK[key]);
      // 以前存下来的，笔具盘上没用过的那几支还是工具栏默认的那套
      this.inks[key] = picker && PICKER_INK[key] && same(entry, DEFAULT_INK[key]) ? { ...PICKER_INK[key] } : entry;
    }
    this.eraserMode = ERASER_MODES.some((mode) => mode.key === saved.eraserMode) ? saved.eraserMode : "object";
    this.textOn = text !== "0"; // 每台设备自己开关，默认开（用户 2026-12-13）
    this.current = PICKABLE_TOOLS.includes(saved.tool) && (saved.tool !== "text" || this.textOn) ? saved.tool : "pen";
  }

  save() {
    try {
      const { current: tool, inks, eraserMode } = this;
      localStorage.setItem(TOOL_KEY, JSON.stringify({ tool, ...inks, eraserMode }));
      localStorage.setItem(TEXT_KEY, this.textOn ? "1" : "0");
    } catch (err) {
      console.warn("tools-state.js save：存不下，只在本次打开期间有效", err);
    }
  }

  /** ``listener(changed)``：changed 里只有变了的几项（tool、ink、eraserMode、textOn）。返回取消的函数。 */
  onChange(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  /** 存下来并告诉大家。一个听的人抛错，别的照样知道：不然又是有的换了、有的没换。 */
  changed(what) {
    this.save();
    for (const listener of [...this.listeners]) {
      try {
        listener(what);
      } catch (err) {
        this.reportError("tools-state.js changed 有一处没跟上", { message: String(err), stack: err && err.stack });
      }
    }
  }

  /** 换工具。用不了的、文字工具关着时的文字：手里的不变。 */
  select(tool) {
    if (this.broken.has(tool)) {
      if (this.onRefused) this.onRefused(this.broken.get(tool));
      return;
    }
    if (tool === this.current || !PICKABLE_TOOLS.includes(tool) || (tool === "text" && !this.textOn)) return;
    this.current = tool;
    this.changed({ tool: true });
  }

  /** 哪一支笔的颜色和粗细算手里的：套索和文字没有自己的，算钢笔那一支（工具栏上的色点显示的也是它）。 */
  get inkKey() {
    return this.inks[this.current] ? this.current : "pen";
  }

  get ink() {
    return this.inks[this.inkKey];
  }

  /** 改颜色、粗细（``{ color, widthIndex }`` 里给了的那几项）。``keys`` 是改哪几支，默认手里那支。 */
  setInk(patch, keys = [this.inkKey]) {
    const touched = keys.filter((key) => !same({ ...this.inks[key], ...patch }, this.inks[key]));
    if (!touched.length) return;
    for (const key of touched) this.inks[key] = { ...this.inks[key], ...patch };
    this.changed({ ink: touched });
  }

  setEraserMode(mode) {
    if (mode === this.eraserMode || !ERASER_MODES.some((one) => one.key === mode)) return;
    this.eraserMode = mode;
    this.changed({ eraserMode: true });
  }

  /** 文字工具开关：关掉时正拿着它就换回钢笔。 */
  setTextOn(on) {
    if (!!on === this.textOn) return;
    this.textOn = !!on;
    const drop = !this.textOn && this.current === "text";
    if (drop) this.current = "pen";
    this.changed(drop ? { textOn: true, tool: true } : { textOn: true });
  }

  /** 这件工具用不了（没载入，或者建的时候出错）。上次正停在它上面就换成钢笔。 */
  setBroken(tool, name) {
    this.broken.set(tool, name);
    if (this.current !== tool) return;
    this.current = "pen";
    this.changed({ tool: true });
  }

  /** 手写板要的样子（inksync 的 setTool）。 */
  forPad() {
    const { color, widthIndex } = this.ink;
    return { tool: this.current, color, width: WIDTHS[widthIndex], eraserMode: this.eraserMode };
  }
}
