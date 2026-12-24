// tools-state.js：手里的工具、颜色、粗细只有一份。存取、旧版本存下的样子、用不了的工具、通知。

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { PICKABLE_TOOLS, ToolState } from "../../whiteboard/web/static/js/tools-state.js";

let store;
beforeEach(() => {
  store = new Map();
  globalThis.localStorage = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, String(value)) };
});

const saved = (value) => store.set("whiteboard.tool", typeof value === "string" ? value : JSON.stringify(value));
const heard = (tools) => {
  const list = [];
  tools.onChange((changed) => list.push(changed));
  return list;
};

test("改了什么都存下来，再打开是一样的", () => {
  const tools = new ToolState({ picker: true });
  tools.setInk({ color: "#123456", widthIndex: 4 }, ["marker"]);
  tools.setEraserMode("pixel");
  tools.select("highlighter");
  const again = new ToolState({ picker: true });
  assert.deepEqual([again.current, again.inks, again.eraserMode, again.textOn], [tools.current, tools.inks, tools.eraserMode, true]);
  assert.deepEqual(again.inks.marker, { color: "#123456", widthIndex: 4 });
});

test("没变就不通知，变了只说变了的", () => {
  const tools = new ToolState();
  const list = heard(tools);
  tools.select("pen");
  tools.setInk({ ...tools.ink });
  tools.setEraserMode("object");
  tools.setTextOn(true);
  assert.deepEqual(list, []);
  tools.select("eraser");
  tools.setInk({ color: "#111111" }, ["pen", "marker"]);
  tools.setEraserMode("pixel");
  assert.deepEqual(list, [{ tool: true }, { ink: ["pen", "marker"] }, { eraserMode: true }]);
});

test("没有的工具、没有的橡皮不认", () => {
  const tools = new ToolState();
  tools.select("brush");
  tools.setEraserMode("huge");
  assert.deepEqual([tools.current, tools.eraserMode], ["pen", "object"]);
});

test("文字工具关着时选不了文字；正拿着它时关掉就换回钢笔", () => {
  const tools = new ToolState();
  tools.select("text");
  const list = heard(tools);
  tools.setTextOn(false);
  assert.deepEqual(list, [{ textOn: true, tool: true }]);
  assert.equal(tools.current, "pen");
  tools.select("eraser");
  tools.select("text");
  assert.equal(tools.current, "eraser");
  assert.equal(new ToolState().textOn, false);
});

test("上次停在文字、之后文字工具关了：从钢笔开始", () => {
  saved({ tool: "text" });
  store.set("whiteboard.textTool", "0");
  assert.equal(new ToolState().current, "pen");
});

test("用不了的工具：说一句，手里的不变；上次停在它上面就换成钢笔", () => {
  saved({ tool: "lasso" });
  const tools = new ToolState();
  const refused = [];
  tools.onRefused = (name) => refused.push(name);
  tools.setBroken("lasso", "套索");
  assert.deepEqual([tools.current, refused], ["pen", []]);
  tools.select("marker");
  tools.select("lasso");
  assert.deepEqual([tools.current, refused], ["marker", ["套索"]]);
});

test("套索和文字没有自己的颜色，改的是钢笔", () => {
  const tools = new ToolState();
  tools.select("lasso");
  tools.setInk({ color: "#abcdef" });
  assert.equal(tools.inks.pen.color, "#abcdef");
  assert.deepEqual(tools.forPad(), { tool: "lasso", color: "#abcdef", width: 3, eraserMode: "object" });
});

test("一处听的人抛错，别的照样知道，也存下来了", () => {
  const errors = [];
  const tools = new ToolState({ reportError: (where, { message }) => errors.push(message) });
  tools.onChange(() => {
    throw new Error("坏了");
  });
  const list = heard(tools);
  tools.select("eraser");
  assert.deepEqual([list.length, errors, new ToolState().current], [1, ["Error: 坏了"], "eraser"]);
});

test("取消之后不再通知", () => {
  const tools = new ToolState();
  let count = 0;
  const off = tools.onChange(() => count++);
  off();
  tools.select("eraser");
  assert.equal(count, 0);
});

test("老版本只存了一套颜色和粗细：每件工具都用它", () => {
  saved({ tool: "marker", color: "#00ff00", widthIndex: 4 });
  const tools = new ToolState();
  assert.equal(tools.current, "marker");
  for (const ink of Object.values(tools.inks)) assert.deepEqual(ink, { color: "#00ff00", widthIndex: 4 });
});

test("笔具盘上没改过的两支用它自己的颜色，改过的照存下来的", () => {
  saved({ tool: "pen", marker: { color: "#ff3b30", widthIndex: 2 }, highlighter: { color: "#fc3142", widthIndex: 4 } });
  const { inks } = new ToolState({ picker: true });
  assert.deepEqual([inks.marker, inks.highlighter], [{ color: "#157efa", widthIndex: 0 }, { color: "#fc3142", widthIndex: 4 }]);
  assert.deepEqual(new ToolState().inks.marker, { color: "#ff3b30", widthIndex: 2 });
});

test("存的东西坏了：从默认的开始，每件工具都能用", () => {
  for (const bad of ["{", "3", "[]", '"pen"', '{"tool":"brush","pen":{"color":"red","widthIndex":9},"marker":{"widthIndex":1.5},"eraserMode":7}']) {
    saved(bad);
    const tools = new ToolState();
    assert.equal(tools.current, "pen", bad);
    for (const tool of PICKABLE_TOOLS) {
      tools.select(tool);
      const { color, width, eraserMode } = tools.forPad();
      assert.ok(/^#[0-9a-f]{6}$/.test(color) && width > 0 && eraserMode === "object", `${bad} ${tool}`);
    }
  }
});

test("localStorage 用不了：照样能换工具", () => {
  globalThis.localStorage = {
    getItem() {
      throw new Error("denied");
    },
    setItem() {
      throw new Error("denied");
    },
  };
  const tools = new ToolState();
  tools.select("eraser");
  assert.equal(tools.current, "eraser");
});
