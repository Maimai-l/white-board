// app-host.js：iPad App 自己带着页面时，没送到的操作怎么记进 App 的文件，文件怎么发（docs/ipad-shell.md 第 13 节）。

import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

import { AppSocket, Keeper, postFile, postForm } from "../../packages/inksync/inksync/web/app-host.js";

const item = (cid, n = 1) => ({ cid, n, board: "b", op: { op: "add", strokes: [] } });
const cids = (items) => items.map((one) => one.cid);

let file; // App 的那个文件
let posted;
let failures;
let asked;

/** App 收到 keep 做的事（ipad/Whiteboard/KeptFile.swift）。 */
function keep({ text, whole }) {
  if (whole) file = text ? `${text}\n` : "";
  else file += `\n${text}\n`;
}

beforeEach(() => {
  file = "";
  posted = [];
  failures = [];
  asked = [];
  mock.method(console, "warn", () => {});
  mock.method(console, "error", () => {});
  globalThis.window = {
    whiteboardApp: { mac: { host: "studio.local", port: 8848 } },
    webkit: {
      messageHandlers: {
        whiteboard: {
          postMessage(message) {
            posted.push(message);
            if (message.type === "keep") keep(message);
          },
        },
      },
    },
  };
  globalThis.fetch = async (url, init = {}) => {
    asked.push([url, init]);
    return new Response(url === "/_app/unsent" ? file : "ok");
  };
});
const fresh = () => new Keeper((message) => failures.push(message));
const reopen = async () => cids(await fresh().load());

test("写了的在，送到的不在", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("1")], []);
  keeper.write([item("2")], []);
  keeper.write([], ["1"]);
  assert.deepEqual(await reopen(), ["2"]);
});

test("一行写到一半断了电：前面的都在，之后写的也在", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("1")], []);
  keeper.write([item("2")], []);
  file = file.slice(0, -20);
  assert.deepEqual(await reopen(), ["1"]);
  assert.equal(failures.length, 1, "有读不出来的要说");
  assert.equal(posted.at(-1).aside, true, "换掉之前旧的另存一份");
  file = '\n{"put":[{"cid":"1","op":{}}]}\n\n{"put":[{"cid":"2","o';
  fresh().write([item("3")], []);
  assert.deepEqual(await reopen(), ["1", "3"]);
});

test("并进别的一步里的，和那一步在同一行里换", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("1"), item("2")], []);
  const lines = file.split("\n").filter(Boolean).length;
  keeper.write([item("3")], ["1", "2"]);
  assert.equal(file.split("\n").filter(Boolean).length, lines + 1);
  assert.deepEqual(await reopen(), ["3"]);
});

test("都送到了文件就空了；作废的多了整个重写", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("keep")], []);
  for (let i = 0; i < 1000; i += 1) {
    keeper.write([item(`${i}`)], []);
    keeper.write([], [`${i}`]);
  }
  assert.ok(file.length < 80_000, `文件一直在长：${file.length}`);
  assert.deepEqual(await reopen(), ["keep"]);
  keeper.write([], ["keep"]);
  assert.equal(file, "");
});

test("文件读不出来时只往后加，不拿不全的盖掉它", async () => {
  const before = fresh();
  await before.load();
  before.write([item("old")], []);
  const { fetch } = globalThis;
  globalThis.fetch = async () => {
    throw new Error("读不了");
  };
  const keeper = fresh();
  assert.deepEqual(await keeper.load(), []);
  keeper.write([item("new")], []);
  keeper.write([], ["new"]);
  globalThis.fetch = fetch;
  assert.deepEqual(await reopen(), ["old"]);
});

test("读的时候写的几笔不会被读出来的盖掉", async () => {
  file = `${JSON.stringify({ put: [item("old")] })}\n`;
  const keeper = fresh();
  const loading = keeper.load();
  keeper.write([item("new")], []);
  await loading;
  assert.deepEqual((await reopen()).sort(), ["new", "old"]);
});

test("App 里文件和表单都变成字节，内容不变", async () => {
  await postFile("/api/thumb/1", new Blob(["图"], { type: "image/png" }));
  assert.ok(asked[0][1].body instanceof ArrayBuffer);
  assert.equal(asked[0][1].headers["Content-Type"], "image/png");
  const form = new FormData();
  form.append("meta", '{"text":"两行\\n字"}');
  form.append("screen", new Blob([new Uint8Array([0, 13, 10, 255])], { type: "image/png" }), '截"图.png');
  await postForm("/api/feedback", form);
  const { body, headers } = asked[1][1];
  assert.ok(body instanceof ArrayBuffer);
  const back = await new Response(body, { headers }).formData();
  assert.equal(back.get("meta"), '{"text":"两行\\n字"}');
  assert.deepEqual([...new Uint8Array(await back.get("screen").arrayBuffer())], [0, 13, 10, 255]);
});

test("普通浏览器里原样交给 fetch", async () => {
  delete window.whiteboardApp;
  const blob = new Blob(["x"]);
  const form = new FormData();
  await postFile("/a", blob);
  await postForm("/b", form);
  assert.equal(asked[0][1].body, blob);
  assert.equal(asked[1][1].body, form);
  assert.equal(asked[0][1].headers, undefined);
});

test("代连的 WebSocket：关掉之后晚到的不理", () => {
  const socket = new AppSocket();
  const heard = [];
  socket.onopen = () => heard.push("open");
  socket.onmessage = ({ data }) => heard.push(data);
  socket.onclose = () => heard.push("close");
  assert.throws(() => socket.send("早了"));
  const tell = window.whiteboardApp.socket;
  tell(socket.id, "open");
  tell(socket.id, "message", "嗨");
  socket.send("好");
  assert.deepEqual(posted.map(({ act, text }) => [act, text]), [["open", undefined], ["send", "好"]]);
  socket.close();
  tell(socket.id, "message", "晚了");
  tell(socket.id, "close");
  assert.deepEqual(heard, ["open", "嗨"]);
  assert.equal(posted.at(-1).act, "close");
});

test("有一次没写进文件：下一次写的时候整份重写，补上那一次的", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("1")], []);
  const before = file;
  keeper.write([item("2")], []);
  file = before; // 空间满了，这一行没写进去
  window.whiteboardApp.keepFailed("No space left on device");
  assert.equal(failures.length, 1);
  keeper.write([item("3")], []);
  assert.deepEqual(await reopen(), ["1", "2", "3"]);
});
