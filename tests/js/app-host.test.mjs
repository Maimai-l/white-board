// app-host.js：iPad App 自己带着页面时，没送到的操作怎么记进 App 的文件，文件怎么发（docs/ipad-shell.md 第 13 节）。

import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

import { AppSocket, Keeper, postFile, postForm } from "../../packages/inksync/inksync/web/app-host.js";
import { Journal } from "../../packages/inksync/inksync/web/cache.js";
import { Net } from "../../packages/inksync/inksync/web/net.js";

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

test("文件一时读不出来：过一会儿再读，不当成没有", async () => {
  file = `${JSON.stringify({ put: [item("old")] })}\n`;
  const { fetch } = globalThis;
  let broken = 2;
  globalThis.fetch = async (...args) => (broken-- > 0 ? new Response("", { status: 500 }) : fetch(...args));
  assert.deepEqual(await reopen(), ["old"]);
  assert.equal(failures.length, 0);
});

test("文字里有半个表情：文件里换成 U+FFFD，App 的 JSON 才读得了", async () => {
  const keeper = fresh();
  await keeper.load();
  const text = "半\ud83d 整😀 \\ud83d \udc00";
  keeper.write([{ ...item("1"), op: { op: "add", strokes: [{ x: text }] } }], []);
  assert.doesNotMatch(file, /[^\\](\\\\)*\\ud[89a-f]/i);
  const [kept] = await fresh().load();
  assert.equal(kept.op.strokes[0].x, "半\ufffd 整😀 \\ud83d \ufffd");
});

test("读的时候写的几笔不会被读出来的盖掉", async () => {
  file = `${JSON.stringify({ put: [item("old")] })}\n`;
  const keeper = fresh();
  const loading = keeper.load();
  keeper.write([item("new")], []);
  await loading;
  assert.deepEqual((await reopen()).sort(), ["new", "old"]);
  const again = fresh();
  const reading = again.load();
  again.write([{ ...item("old"), held: "locked" }], []);
  await reading;
  assert.equal((await fresh().load()).find((one) => one.cid === "old").held, "locked");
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

test("有坏行、换掉旧文件没换成：之后每次重写都还要另存，直到 App 说存好了", async () => {
  file = `{"put":[{"cid":"坏\n${JSON.stringify({ put: [item("1")] })}\n`;
  const keeper = fresh();
  await keeper.load();
  assert.equal(posted.at(-1).aside, true);
  // 空间满了，没有换成；App 的回话还在路上时，页面又重写了一次
  keeper.write([], ["1"]);
  assert.deepEqual([posted.at(-1).whole, posted.at(-1).aside], [true, true]);
  window.whiteboardApp.keepFailed("No space left on device");
  keeper.write([item("2")], []);
  assert.deepEqual([posted.at(-1).whole, posted.at(-1).aside], [true, true]);
  window.whiteboardApp.keptAside();
  keeper.write([], ["2"]);
  assert.deepEqual([posted.at(-1).whole, posted.at(-1).aside], [true, false], "存好了就不再存一份");
});

test("不要了的每次都说明是哪几项，整份重写的时候也说", async () => {
  const keeper = fresh();
  await keeper.load();
  keeper.write([item("1"), item("2")], []);
  keeper.write([], ["1", "没有的"]);
  assert.deepEqual([posted.at(-1).whole, posted.at(-1).drop], [undefined, ["1"]]);
  keeper.write([], ["2"]);
  assert.deepEqual([posted.at(-1).whole, posted.at(-1).drop], [true, ["2"]]);
});

// ------------------------------------------------------------ 库和文件两份一起读、一起写（cache.js 的 Journal）

const memory = (items = []) => ({
  name: "inksync:",
  loadOps: async () => ({ items, old: [] }),
  saveOps: async () => true,
});
const kept = (...items) => `${JSON.stringify({ put: items })}\n`;

beforeEach(() => {
  globalThis.localStorage = Object.create({ getItem: () => null, setItem() {}, removeItem() {} });
});

test("文件先读完、库还没读完时存了一次：刚读出来的几项还在文件里", async () => {
  file = kept(item("1", 1), item("2", 2));
  const cache = memory();
  let go;
  cache.loadOps = () => new Promise((done) => (go = () => done({ items: [], old: [] })));
  const journal = new Journal(cache, () => {}, fresh());
  const loading = journal.load();
  await new Promise((done) => setImmediate(done));
  const now = item("3", 9);
  journal.add(now);
  journal.sync([now]); // 写完一笔、切到后台都会走到这里
  assert.deepEqual((await reopen()).sort(), ["1", "2", "3"]);
  go();
  const pending = await loading;
  assert.deepEqual(cids(pending).slice(0, 2), ["1", "2"]);
  journal.sync([now]); // 读完之后就照队列删：前两项送到了
  assert.deepEqual(await reopen(), ["3"]);
});

test("库里已经并成一步、文件里还是两步：不把并掉的又排进队列", async () => {
  const box = (text) => ({ op: "update", strokes: [{ id: "t", x: text }] });
  const first = { ...item("1", 1), op: box("ab") };
  const second = { ...item("2", 2), op: box("abcd") };
  const merged = { ...second, n: 1, covers: ["1"] };
  file = kept(first, second);
  assert.deepEqual(cids(await new Journal(memory([merged]), () => {}, fresh()).load()), ["2"]);
  // 反过来也一样
  file = kept(merged);
  const pending = await new Journal(memory([first]), () => {}, fresh()).load();
  assert.deepEqual(pending.map((one) => [one.cid, one.op.strokes[0].x]), [["2", "abcd"]]);
  // 两步都在库里，文件里的那一份不用，它并掉的就不能少
  file = kept(merged);
  assert.deepEqual(cids(await new Journal(memory([first, second]), () => {}, fresh()).load()), ["1", "2"]);
});

test("队列里变了的一项，文件里也换成新的样子", async () => {
  const journal = new Journal(memory(), () => {}, fresh());
  await journal.load();
  const one = item("1");
  journal.add(one);
  one.held = "locked"; // Mac 说先不收，留着
  journal.sync([one]);
  assert.deepEqual((await fresh().load()).map((it) => it.held), ["locked"]);
  journal.sync([{ ...one, op: { op: "update", strokes: [{ id: "t" }] } }]);
  assert.deepEqual((await fresh().load()).map((it) => it.op.op), ["update"]);
});

test("Mac 没有回音，网页自己不等了：告诉 App 是断了，不是不要这条连接了", () => {
  mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"] });
  globalThis.WebSocket = { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 };
  globalThis.location = { protocol: "wbapp:", host: "studio.local" };
  globalThis.addEventListener = () => {};
  globalThis.document = { hidden: false, addEventListener() {} };
  const net = new Net({ clientId: "c", target: { follow: true }, Socket: AppSocket });
  net.connect();
  mock.timers.tick(5000);
  assert.deepEqual(posted.map(({ act }) => act), ["open", "lost"]);
  net.connect(true);
  net.connect(true); // 换一条：没有断
  assert.deepEqual(posted.slice(2).map(({ act }) => act), ["open", "close", "open"]);
  mock.timers.reset();
});
