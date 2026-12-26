// 随机操作白板时每一步都要成立的规则，和点按钮以外的操作。用法见 browser.py。
import { always } from "@antithesishq/bombadil";
import { actions, extract, weighted } from "@antithesishq/bombadil/browser";
import { clicks, hovers, inputs, navigation, scroll } from "@antithesishq/bombadil/browser/defaults/actions";

export { noHttpErrorCodes, noUncaughtExceptions, noUnhandledPromiseRejections } from "@antithesishq/bombadil/browser/defaults/properties";

// 随便点一定会碰到、又确实该记一行的错误。只写一定会有的，每条写明为什么
const EXPECTED = [];

const complaints = extract((state) => state.console
  .filter((entry) => entry.level === "error")
  .map((entry) => entry.args.map(String).join(" "))
  .filter((text) => !EXPECTED.some((part) => text.includes(part))));
export const nothingComplains = always(() => complaints.current.length === 0);

// 画布一直都在，而且占着地方。整页白屏时别的规则可能都成立
const canvas = extract((state) => {
  const stage = state.document.querySelector("#stage");
  const box = stage && stage.getBoundingClientRect();
  const top = box && box.width > 0 && state.document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return { shown: !!box && box.width > 200 && box.height > 200, free: !!top && stage.contains(top), width: box ? box.width : 0, height: box ? box.height : 0 };
});
const started = extract((state) => !!state.window.whiteboard);
export const theCanvasStays = always(() => !started.current || canvas.current.shown);

const pick = (low, high) => Math.round(low + Math.random() * (high - low));
const place = () => ({ x: pick(60, canvas.current.width - 60), y: pick(110, canvas.current.height - 60) });

/** 在画布上拖：画线、框选、挪东西、拉文字框，看当时是什么工具。 */
const drags = actions(() => canvas.current.free
  ? [{ MouseDrag: { from: place(), to: place(), steps: 8, delayMillis: 2 } }]
  : []);

const key = (code, options = {}) => ({ PressKey: { code, ...options } });
const keys = actions(() => [
  key(27), // Esc
  key(8), // 退格
  key(13), // 回车
  key(90, { ctrl: true }), // 撤销
  key(90, { ctrl: true, shift: true }), // 重做
  key(71, { ctrl: true }), // 分组
  key(86), key(80), key(69), key(84), // 工具
]);

export const everything = weighted([[8, clicks], [5, drags], [3, keys], [2, inputs], [1, hovers], [1, scroll], [1, navigation]]);
