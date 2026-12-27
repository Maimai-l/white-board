// net.js：连接没有回音时自己限时，不等浏览器（docs/backlog/027-offline-and-remote-sync.md）。
//
// 用假的 WebSocket 和假的时钟：真浏览器里要等一到四分钟、甚至等不到的情况，这里一步步走给它看。

import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { Net } from "../../packages/inksync/inksync/web/net.js";

class FakeSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static all = [];

  constructor(url) {
    this.url = url;
    this.readyState = FakeSocket.CONNECTING;
    this.sent = [];
    this.closeCalls = 0;
    FakeSocket.all.push(this);
  }

  send(text) {
    this.sent.push(JSON.parse(text));
  }

  // 和 WebKit 一样：对方没有回音时，close() 之后 onclose 一直不来
  close() {
    this.closeCalls += 1;
    this.readyState = FakeSocket.CLOSING;
  }

  open() {
    this.readyState = FakeSocket.OPEN;
    this.onopen();
  }

  receive(msg) {
    if (this.onmessage) this.onmessage({ data: JSON.stringify(msg) });
  }

  die() {
    this.readyState = FakeSocket.CLOSED;
    if (this.onclose) this.onclose();
  }
}

const listeners = {};
const latest = () => FakeSocket.all[FakeSocket.all.length - 1];
let net;
let statuses;

function start() {
  statuses = [];
  net = new Net({ clientId: "c", url: "ws://mac/ws", onMessage() {}, onStatus: (status) => statuses.push(status) });
  net.connect();
}

function join(socket = latest()) {
  socket.open();
  socket.receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1 });
}

/** 走过 ms 毫秒；``answer`` 为真时服务端有问必答。 */
function pass(ms, answer = false) {
  for (let left = ms; left > 0; left -= 500) {
    mock.timers.tick(Math.min(500, left));
    const socket = latest();
    if (answer && socket.readyState === FakeSocket.OPEN) socket.receive({ t: "pong" });
  }
}

beforeEach(() => {
  FakeSocket.all = [];
  globalThis.WebSocket = FakeSocket;
  globalThis.location = { protocol: "http:", host: "mac" };
  globalThis.document = { hidden: false, addEventListener() {}, removeEventListener() {} };
  globalThis.addEventListener = (name, listener) => (listeners[name] = listener);
  globalThis.removeEventListener = () => {};
  mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: 1_000_000 });
  start();
});

afterEach(() => {
  net.close();
  mock.timers.reset();
});

test("连得上不回应：几秒就放弃这一次，接着再试", () => {
  assert.equal(net.status, "syncing");
  pass(5500);
  assert.ok(statuses.includes("offline"));
  assert.equal(FakeSocket.all[0].closeCalls, 1);
  pass(1000);
  assert.ok(FakeSocket.all.length >= 2, "没有再试");
});

test("Mac 一直不在时每隔几秒试一次，间隔不会越来越长", () => {
  pass(120_000);
  const tries = FakeSocket.all.length;
  pass(60_000);
  assert.ok(FakeSocket.all.length - tries >= 7, `一分钟只试了 ${FakeSocket.all.length - tries} 次`);
});

test("开着的连接没了声音：十来秒就算断开，onclose 来不来都马上重连", () => {
  join();
  assert.equal(net.status, "online");
  pass(12_000);
  assert.equal(net.status === "online", false);
  assert.equal(FakeSocket.all.length, 2);
  join();
  assert.equal(net.status, "online");
  // 上一条连接的 onclose 这时才来：不能把新的连接标成断开，也不能停掉它的保活
  FakeSocket.all[0].die();
  assert.equal(net.status, "online");
  pass(12_000);
  assert.notEqual(net.status, "online");
});

test("服务端有问必答时一直连着", () => {
  join();
  pass(120_000, true);
  assert.equal(net.status, "online");
  assert.equal(FakeSocket.all.length, 1);
});

test("白板很大、传得久：没传完之前不催", () => {
  latest().open();
  pass(15_000);
  assert.equal(FakeSocket.all.length, 1);
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1 });
  assert.equal(net.status, "online");
});

test("iPad 睡醒：先问一声，有回音就接着用，没回音三秒后重连", () => {
  join();
  mock.timers.setTime(Date.now() + 600_000); // 计时器停着，时间过去了十分钟
  pass(1000, true);
  assert.equal(net.status, "online");
  assert.equal(FakeSocket.all.length, 1);

  mock.timers.setTime(Date.now() + 600_000);
  pass(6000);
  assert.ok(FakeSocket.all.length >= 2, "没有回音还当连着");
});

test("回到前台时，没有回音的连接几秒内换掉，好的留着", () => {
  join();
  pass(3000, true);
  listeners.focus();
  assert.equal(latest().sent.at(-1).t, "ping");
  pass(2000, true);
  assert.equal(FakeSocket.all.length, 1);

  listeners.focus();
  pass(5500);
  assert.ok(FakeSocket.all.length >= 2);
});

test("断线时写的留着，重新连上按顺序补发", () => {
  join();
  net.sendOp({ op: "add", n: 1 });
  pass(12_000);
  net.sendOp({ op: "add", n: 2 });
  join();
  const ops = latest().sent.filter((msg) => msg.t === "op");
  assert.deepEqual(ops.map((msg) => msg.op.n), [1, 2]);
});

test("服务端拒绝了握手就不再重连", () => {
  latest().open();
  latest().receive({ t: "error", reason: "board" });
  latest().die();
  pass(60_000);
  assert.equal(FakeSocket.all.length, 1);
});

// 服务端不收的操作（docs/backlog/033 的 A2）：内容留着，之后再试

const opsSent = () => latest().sent.filter((msg) => msg.t === "op");
const reject = (item, reason) => latest().receive({ t: "ack", cid: item.cid, board: item.board, seq: 1, rejected: reason });

function recordRejected() {
  const got = [];
  net.onMessage = (msg) => { if (msg.t === "rejected") got.push(msg); };
  return got;
}

/** 在白板 b 上写了 ``op``，还没送到，服务端换到了白板 next。 */
function writtenBeforeSwitch(...ops) {
  join();
  latest().die();
  for (const op of ops) net.sendOp(op);
  pass(3000);
  latest().open();
  latest().receive({ t: "init", board: { id: "next" }, epoch: "e2", seq: 5 });
}

test("每一步都带着写它的那块白板的 epoch：换了白板之后补发的也是原来那块的", () => {
  writtenBeforeSwitch({ op: "add", n: 1 });
  net.sendOp({ op: "add", n: 2 });
  assert.deepEqual(opsSent().map(({ board, epoch }) => [board, epoch]), [["b", "e"], ["next", "e2"]]);
});

test("不收换白板之前写的：留在队列里，不算同步中，下次连上再发", () => {
  writtenBeforeSwitch({ op: "add", n: 1 });
  const rejected = recordRejected();
  reject(net.outbox[0], "denied");
  assert.equal(net.outbox.length, 1);
  assert.equal(net.status, "online");
  assert.deepEqual(rejected.map(({ held, again }) => [held, again]), [[true, false]]);

  latest().die();
  pass(3000);
  latest().open();
  latest().receive({ t: "init", board: { id: "next" }, epoch: "e2", seq: 5 });
  assert.equal(opsSent().length, 1);
  reject(net.outbox[0], "denied");
  assert.deepEqual(rejected.map(({ again }) => again), [false, true], "第二次不该再当成新的");
  latest().receive({ t: "ack", cid: net.outbox[0].cid, board: "b", seq: 2, op: { op: "add" } });
  assert.equal(net.outbox.length, 0);
});

test("白板彻底删除了：内容留着不再发，等同一块白板又打得开时再试", () => {
  writtenBeforeSwitch({ op: "add", n: 1 }, { op: "remove", ids: ["x"] });
  for (const item of [...net.outbox]) reject(item, "deleted");
  assert.deepEqual(net.outbox.map((item) => item.op.op), ["add"], "擦掉的不用留");
  latest().receive({ t: "switch", board: { id: "other" }, epoch: "e3", seq: 0 });
  assert.equal(opsSent().length, 2);
  latest().receive({ t: "switch", board: { id: "b" }, epoch: "e4", seq: 0 });
  assert.equal(opsSent().length, 3);
  latest().receive({ t: "ack", cid: net.outbox[0].cid, board: "b", seq: 1 });
  assert.equal(net.outbox.length, 0);
});

test("留着的内容，写了又擦、写了又清空的，顺序不乱", () => {
  writtenBeforeSwitch({ op: "add", n: 1 }, { op: "remove", ids: ["x"] });
  for (const item of [...net.outbox]) reject(item, "denied");
  assert.deepEqual(net.outbox.map((item) => item.op.op), ["add", "remove"]);

  net.outbox = [];
  net.sendOp({ op: "add", n: 1 }, { board: "b", epoch: "e" });
  net.sendOp({ op: "clear" }, { board: "b", epoch: "e" });
  net.sendOp({ op: "add", n: 3 }, { board: "b", epoch: "e" });
  for (const item of [...net.outbox]) reject(item, "denied");
  assert.deepEqual(net.outbox.map((item) => item.op.n), [3], "清空之前写的不该再送过去");
});

test("不留的：宿主不让写正显示的白板、内容不合法、速写板的", () => {
  join();
  const rejected = recordRejected();
  net.sendOp({ op: "add", n: 1 });
  reject(net.outbox[0], "denied");
  net.sendOp({ op: "add", n: 2 });
  reject(net.outbox[0], "invalid");
  net.sendOp({ op: "add", n: 3 }, { board: "sketch", epoch: "s", transient: true });
  reject(net.outbox[0], "deleted");
  assert.equal(net.outbox.length, 0);
  assert.deepEqual(rejected.map(({ held }) => held), [false, false, false]);
});

test("iPad App 带的页面和 Mac 版本不一样：说不合法的留着，两边一样了再送", () => {
  join();
  net.keepInvalid = true;
  const rejected = recordRejected();
  net.sendOp({ op: "add", n: 1 });
  reject(net.outbox[0], "invalid");
  assert.deepEqual(rejected.map(({ held }) => held), [true]);
  assert.equal(net.outbox.length, 1);
  latest().receive({ t: "sync", board: { id: "b" }, epoch: "e", seq: 0, ops: [] });
  assert.equal(opsSent().length, 2, "下次连上再试");
  net.keepInvalid = false;
  reject(net.outbox[0], "invalid");
  assert.equal(net.outbox.length, 0, "版本一样还不收的，再发也一样");
});

test("只读期间没收下的，解除只读后再发", () => {
  join();
  net.sendOp({ op: "add", n: 1 });
  reject(net.outbox[0], "locked");
  assert.equal(opsSent().length, 1);
  net.retryHeld();
  assert.equal(opsSent().length, 2);
});

// 断线时改的文字框、没收到的回执（docs/protocol.md「合并文字框」「回执」）

const box = (x) => ({ id: "t", tool: "text", color: "#000", w: 1, p: [0, 0, 0, 100, 20, 0], fs: 18, x });
const write = (from, to) => net.sendOp({ op: "update", strokes: [box(to)] }, { base: { t: box(from) } });
const reconnect = ({ applied = [], run = "r1" } = {}) => {
  latest().die();
  pass(3000);
  latest().open();
  latest().receive({ t: "sync", server: { run }, board: { id: "b" }, epoch: "e", seq: 1, ops: [], applied });
};
const words = () => opsSent().map(({ op, base, covers }) => [base && base.t.x, op.op, op.strokes && op.strokes[0].x, covers]);

test("文字框的改动总带着改之前的样子", () => {
  join();
  write("旧", "旧一");
  assert.deepEqual(opsSent()[0].base, { t: box("旧") });
});

test("没送到的几步，重连之后并成一步：断网了页面还没发现时发出去的也算", () => {
  start();
  latest().open();
  latest().receive({ t: "init", server: { run: "r1" }, board: { id: "b" }, epoch: "e", seq: 1 });
  write("旧", "旧一"); // 发出去了，没有回音
  write("旧一", "旧一二");
  latest().die();
  write("旧一二", "旧一二三");
  const cids = net.outbox.map((item) => item.cid);
  reconnect();
  assert.deepEqual(words(), [["旧", "update", "旧一二三", cids.slice(0, 2)]]);
  assert.equal(opsSent()[0].cid, cids[2]);
});

test("服务端重启过，说不清收没收过的不并，照原样一步步重发", () => {
  start();
  latest().open();
  latest().receive({ t: "init", server: { run: "r1" }, board: { id: "b" }, epoch: "e", seq: 1 });
  write("旧", "旧一");
  write("旧一", "旧一二");
  reconnect({ run: "r2" });
  assert.deepEqual(words().map(([from, , to]) => [from, to]), [["旧", "旧一"], ["旧一", "旧一二"]]);
});

test("并的时候：中间收到过别人的改动就断开；删了又撤销算接着改；改了又删是删", () => {
  join();
  latest().die();
  write("旧", "旧一");
  write("别人旧一", "别人旧一二"); // 接着改的已经不是上一步的样子
  net.sendOp({ op: "add", strokes: [{ id: "s" }] });
  net.sendOp({ op: "remove", ids: ["t"] }, { base: { t: box("别人旧一二") } });
  net.sendOp({ op: "restore", strokes: [box("别人旧一二")] });
  net.sendOp({ op: "remove", ids: ["t"] }, { base: { t: box("别人旧一二") } });
  reconnect();
  assert.deepEqual(words().map((one) => one.slice(0, 3)), [
    ["旧", "update", "旧一"],
    ["别人旧一", "remove", undefined],
    [undefined, "add", undefined],
  ]);
  const left = net.outbox.length;
  net.sendOp({ op: "clear" });
  assert.equal(net.outbox.length, left + 1);
});

test("重连时问哪些已经收过，收过的不再发", () => {
  join();
  net.sendOp({ op: "clear" });
  net.sendOp({ op: "add", n: 2 });
  const cids = net.outbox.map((item) => item.cid);
  latest().die();
  pass(3000);
  latest().open();
  assert.deepEqual(latest().sent[0].pending, cids);
  latest().receive({ t: "sync", board: { id: "b" }, epoch: "e", seq: 1, ops: [], applied: [cids[0]] });
  assert.deepEqual(opsSent().map((msg) => msg.op.n), [2]);
});

test("旧的服务端不会合并：不并、不丢，照以前重发", () => {
  join();
  write("旧", "旧一");
  write("旧一", "旧一二");
  latest().die();
  pass(3000);
  latest().open();
  latest().receive({ t: "sync", server: { version: "1.3.0" }, board: { id: "b" }, epoch: "e", seq: 1, ops: [] });
  assert.equal(net.merges, false);
  assert.equal(opsSent().length, 2);
});

test("连上了、白板内容还没到：新写的先不发，到了之后按顺序只发一遍", () => {
  start();
  net.sendOp({ op: "add", n: 1 });
  latest().open();
  net.sendOp({ op: "add", n: 2 });
  assert.equal(opsSent().length, 0);
  latest().receive({ t: "init", server: { run: "r1" }, board: { id: "b" }, epoch: "e", seq: 0, applied: [] });
  assert.deepEqual(opsSent().map((msg) => msg.op.n), [1, 2]);
  // 换到别的白板：同样等它的内容；已经发出去的不再发
  net.lastSeq = 0;
  net.epoch = null;
  net.open("c");
  net.sendOp({ op: "add", n: 3 });
  assert.equal(opsSent().length, 2);
  latest().receive({ t: "init", server: { run: "r1" }, board: { id: "c" }, epoch: "f", seq: 0, applied: [] });
  assert.deepEqual(opsSent().map((msg) => [msg.board, msg.op.n]), [["b", 1], ["b", 2], ["c", 3]]);
  // 没换成：还在原来那块，照常发
  net.open("nope");
  net.sendOp({ op: "add", n: 4 }, { board: "c" });
  latest().receive({ t: "error", reason: "denied" });
  assert.equal(opsSent().length, 4);
});

// 审查 1.3.1 时补的（docs/backlog/033）

test("归了别的连接发的，不丢：重连一次说好由这里发，再发", () => {
  join();
  net.sendOp({ op: "add", n: 1 });
  const { cid } = net.outbox[0];
  const rejected = recordRejected();
  reject(net.outbox[0], "stale");
  assert.equal(net.outbox.length, 1);
  assert.deepEqual(rejected, [], "不是丢了，不用告诉用户");
  pass(3000);
  latest().open();
  assert.deepEqual(latest().sent[0].pending, [cid]);
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, applied: [] });
  assert.equal(opsSent().at(-1).cid, cid);
});

test("留着的也要认领：重连时一起说", () => {
  writtenBeforeSwitch({ op: "add", n: 1 }, { op: "add", n: 2 });
  reject(net.outbox[0], "denied");
  reject(net.outbox[1], "deleted");
  latest().die();
  pass(3000);
  latest().open();
  assert.equal(latest().sent[0].pending.length, 2);
});

test("删除、清空收下之后，之前没收下、留着的那几步不再发", () => {
  join();
  net.sendOp({ op: "update", strokes: [box("太长"), { ...box("别的"), id: "other" }] });
  net.sendOp({ op: "update", strokes: [box("还是太长")] });
  for (const item of [...net.outbox]) reject(item, "error");
  assert.equal(net.outbox.length, 2);
  const ack = (cid) => latest().receive({ t: "ack", cid, board: "b", seq: 2 });
  ack(net.sendOp({ op: "remove", ids: ["t"] }));
  assert.deepEqual(net.outbox.map((item) => item.op.strokes.map(({ id }) => id)), [["other"]]);
  ack(net.sendOp({ op: "clear" }));
  assert.equal(net.outbox.length, 0);
});

const tagged = (tag) => `r.100.${tag}-sign`;
const openAgain = (epoch) => {
  latest().die();
  pass(3000);
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch, seq: 0, applied: [] });
};

test("白板删掉之后同一个 id 又新建了一块：旧的笔迹留着不发，说一声；原来那块回来了再发", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: tagged("one"), seq: 1 });
  latest().die();
  net.sendOp({ op: "add", n: 1 });
  net.sendOp({ op: "remove", ids: ["x"] });
  const rejected = recordRejected();
  openAgain(tagged("two"));
  assert.equal(opsSent().length, 0);
  assert.deepEqual(rejected.map(({ op, reason, held }) => [op.op, reason, held]), [["add", "deleted", true]]);
  openAgain(tagged("two"));
  assert.equal(rejected.length, 1, "只说一次");
  latest().receive({ t: "ack", cid: net.sendOp({ op: "clear" }), board: "b", seq: 1 });
  assert.equal(net.outbox.length, 1, "清空的是新的那块，旧的那块上写的还在");
  openAgain(tagged("one"));
  assert.deepEqual(opsSent().map(({ op }) => op.op), ["add"]);
});

test("要了白板，服务端一直不给、别的照常应答：重连，不能显示连着却不发", () => {
  join();
  net.open("other");
  net.sendOp({ op: "add", n: 1 });
  assert.equal(opsSent().length, 0);
  pass(1500);
  const socket = latest();
  const ping = socket.sent.filter(({ t }) => t === "ping").at(-1);
  if (!ping) pass(4000);
  socket.receive({ t: "pong", ts: socket.sent.filter(({ t }) => t === "ping").at(-1).ts });
  assert.equal(net.status, "offline");
  pass(3000);
  latest().open();
  latest().receive({ t: "init", board: { id: "other" }, epoch: "e2", seq: 0 });
  assert.equal(opsSent().length, 1);
});

test("上次没收到回执、存在缓存里的，刷新之后照样发：那条连接已经没了", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1 });
  net.restoreOutbox([{ cid: "old-1", board: "b", op: { op: "add", n: 1 }, epoch: "e", link: net._link, run: "r0" }]);
  assert.deepEqual(opsSent().map(({ cid }) => cid), ["old-1"]);
});

test("读出缓存之前已经写了几笔：上次的排在前面；并进来的几步也问", () => {
  net.sendOp({ op: "add", n: 2 }, { board: "b" });
  net.restoreOutbox([
    { cid: "x-1", n: 1, board: "b", op: { op: "add", n: 0 } },
    { cid: "x-3", n: 3, board: "b", op: { op: "add", n: 1 }, covers: ["x-2"] },
  ]);
  latest().open();
  const [hello] = latest().sent;
  assert.deepEqual(hello.pending, ["x-1", "x-3", "x-2", net.outbox[2].cid]);
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, applied: [] });
  assert.deepEqual(opsSent().map(({ op }) => op.n), [0, 1, 2]);
});

test("只读打开的不发、也不问没送到的，内容原样留着；换成能写的才送", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1 });
  latest().die();
  const cids = [net.sendOp({ op: "add", n: 1 }), net.sendOp({ op: "clear" })];
  net.open("b", { readonly: true });
  latest().open();
  const hello = latest().sent[0];
  assert.deepEqual([hello.readonly, hello.pending], [true, []]);
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: true, applied: [] });
  net.retryHeld();
  assert.deepEqual(opsSent(), []);
  assert.equal(net.status, "online");
  assert.deepEqual(net.outbox.map(({ cid }) => cid), cids);

  net.open("b", {});
  assert.deepEqual(latest().sent.at(-1).pending, cids);
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: false, applied: [] });
  assert.deepEqual(opsSent().map(({ cid }) => cid), cids);
});

test("能写的那次还没回答、又只读打开：回答到了也不发，到服务端时已经是只读了", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "a" }, epoch: "e", seq: 1 });
  net.open("b", {});
  net.sendOp({ op: "add", n: 1 }, { board: "a" });
  net.open("b", { readonly: true });
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, applied: [] });
  assert.deepEqual(opsSent(), []);
  assert.equal(net.outbox.length, 1);
});

test("别的白板上的几步文字改动不并：服务端重启之后说没收过，其实可能收过第一步", () => {
  net.restoreOutbox([
    { cid: "x-1", n: 1, board: "other", op: { op: "update", strokes: [box("甲")] }, base: { t: box("") } },
    { cid: "x-2", n: 2, board: "other", op: { op: "update", strokes: [box("甲乙")] }, base: { t: box("甲") } },
    { cid: "x-3", n: 3, board: "b", op: { op: "update", strokes: [box("丙")] }, base: { t: box("") } },
    { cid: "x-4", n: 4, board: "b", op: { op: "update", strokes: [box("丙丁")] }, base: { t: box("丙") } },
  ]);
  latest().open();
  latest().receive({ t: "init", server: { run: "r2" }, board: { id: "b" }, epoch: "e", seq: 1, applied: [] });
  assert.deepEqual(opsSent().map(({ cid }) => cid), ["x-1", "x-2", "x-4"]);
});

test("只读打开失败：连接还是原来那样，没送到的照常发；从只读的换成能写的失败，仍是只读", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: false });
  net.open("missing", { readonly: true });
  const cid = net.sendOp({ op: "add", n: 1 }, { board: "b" });
  latest().receive({ t: "error", reason: "board", board: "missing" });
  assert.deepEqual(opsSent().map((op) => op.cid), [cid]);

  net.open("b", { readonly: true });
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: true });
  net.open("missing", {});
  latest().receive({ t: "error", reason: "board", board: "missing" });
  net.sendOp({ op: "add", n: 2 }, { board: "b" });
  assert.equal(opsSent().length, 1);
});

test("前一次打开的失败晚到，不算在后一次头上", () => {
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: false });
  net.open("missing", {});
  net.open("b", { readonly: true });
  latest().receive({ t: "error", reason: "board", board: "missing" });
  net.sendOp({ op: "add", n: 1 }, { board: "b" });
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 1, readonly: true });
  assert.deepEqual(opsSent(), []);
});

test("手写板处理一条消息时出错：攒着的照样发，下次连上取整块", () => {
  net.target.board = "b";
  net.sendOp({ op: "add", strokes: [{ id: "a", p: [0, 0, 1] }] }, { board: "b" });
  net.onMessage = (msg) => {
    if (msg.t !== "ack") throw new Error("界面坏了");
  };
  const quiet = mock.method(console, "error", () => {});
  join();
  const sent = () => latest().sent.filter((msg) => msg.t === "op");
  assert.equal(sent().length, 1, "攒着的没有发");
  latest().receive({ t: "ack", cid: sent()[0].cid, board: "b", seq: 2, op: { op: "add", strokes: [], seq: 2 } });
  assert.equal(net.outbox.length, 0);
  assert.equal(net.status, "online");
  assert.ok(quiet.mock.callCount() >= 1, "出错没有留下记录");
  net.onMessage = () => {};
  const again = () => {
    latest().die();
    pass(5000);
    latest().open();
    return latest().sent[0];
  };
  const { epoch, since } = again();
  assert.deepEqual([epoch, since], [null, 0]);
  // 整块还没到又断了：下一次还是取整块；到了以后才回到补差量
  assert.equal(again().epoch, null, "整块没有到过，却当作对齐了");
  latest().receive({ t: "init", board: { id: "b" }, epoch: "e", seq: 9, strokes: [] });
  assert.equal(again().epoch, "e");
});

const pen = (id, y = 0) => ({ id, tool: "pen", p: [0, y, 1, 10, y, 1] });

test("几笔里有一笔不合法，整条被拒：拆开再发，好的那些送到，坏的那笔才告诉手写板", () => {
  const heard = [];
  net.onMessage = (msg) => heard.push(msg);
  join();
  const ops = () => latest().sent.filter((msg) => msg.t === "op");
  net.sendOp({ op: "add", strokes: [pen("a"), pen("bad"), pen("c")] });
  net.sendOp({ op: "remove", ids: ["z"] });
  latest().receive({ t: "ack", cid: ops()[0].cid, board: "b", seq: 0, rejected: "invalid" });
  assert.deepEqual(ops().slice(2).map((msg) => msg.op.strokes.map((one) => one.id)), [["a"], ["bad"], ["c"]]);
  assert.equal(new Set(ops().map((msg) => msg.cid)).size, 5);
  assert.deepEqual(net.outbox.map((item) => item.op.op), ["add", "add", "add", "remove"]);
  assert.ok(!heard.some((msg) => msg.t === "rejected"));
  for (const msg of ops().slice(1)) {
    const bad = msg.op.strokes && msg.op.strokes[0].id === "bad";
    latest().receive({ t: "ack", cid: msg.cid, board: "b", seq: 0, ...(bad ? { rejected: "invalid" } : {}) });
  }
  assert.deepEqual(heard.filter((msg) => msg.t === "rejected").map((msg) => msg.op.strokes[0].id), ["bad"]);
  assert.equal(net.outbox.length, 0);
});

test("断线时内容整块挪过：没送到的几步换到现在的版面上，再发", () => {
  const before = "r.1.0f0f0f0f-s";
  const after = "q.2.0f0f0f0f.beef-s";
  latest().open();
  latest().receive({ t: "init", board: { id: "b" }, epoch: before, seq: 1, strokes: [], server: { run: "1" } });
  latest().die();
  net.sendOp({ op: "add", strokes: [pen("low", 500), pen("high", 50)] });
  net.sendOp({ op: "mask", masks: [{ id: "low", m: [[4, 0, 500, 5, 500]] }] });
  pass(5000);
  latest().open();
  const moves = [{ from: "0", to: "beef", at: 100, dy: 824 }];
  latest().receive({ t: "init", board: { id: "b", moves }, epoch: after, seq: 1, strokes: [], applied: [] });
  const [add, mask] = latest().sent.filter((msg) => msg.t === "op");
  assert.deepEqual(add.op.strokes.map((one) => one.p[1]), [1324, 50]);
  assert.deepEqual(mask.op.masks[0].m, [[4, 0, 1324, 5, 1324]]);
  assert.deepEqual([add.epoch, mask.epoch], [after, after]); // 服务端不会再挪一次
  assert.deepEqual(net.outbox.map((item) => item.op), [add.op, mask.op]);
});

test("上次打开页面时写的、内容到了才从本地读出来：也换到现在的版面上", () => {
  latest().open();
  const moves = [{ from: "0", to: "beef", at: 100, dy: 824 }];
  const low = { id: "low", tool: "pen", p: [0, 1324, 1, 10, 1324, 1] };
  latest().receive({ t: "init", board: { id: "b", moves }, epoch: "q.2.0f0f0f0f.beef-s", seq: 1, strokes: [low], applied: [] });
  net.restoreOutbox([
    { cid: "old-1", n: 1, board: "b", epoch: "r.1.0f0f0f0f-s", op: { op: "mask", masks: [{ id: "low", m: [[4, 0, 500, 5, 500]] }] } },
  ]);
  const [sent] = latest().sent.filter((msg) => msg.t === "op");
  assert.deepEqual(sent.op.masks[0].m, [[4, 0, 1324, 5, 1324]]);
  assert.equal(sent.epoch, "q.2.0f0f0f0f.beef-s");
});

// 回执比存盘早几秒：这几秒里服务端断电、退出，收下的就没了（docs/backlog/033 的 A13）
const from = (run, more = {}) => ({
  t: "init", board: { id: "b" }, epoch: `${run}.1.0f0f0f0f-s`, seq: 1, strokes: [], server: { run }, applied: [], ...more,
});
const opsOf = (socket) => socket.sent.filter((msg) => msg.t === "op").map((msg) => msg.op.strokes[0].id);

function accepted(...ids) {
  for (const id of ids) {
    const cid = net.sendOp({ op: "add", strokes: [pen(id)] });
    latest().receive({ t: "ack", cid, board: "b", seq: 2 });
  }
}

function comeBack(message) {
  latest().die();
  pass(5000);
  latest().open();
  const { pending } = latest().sent[0];
  latest().receive(typeof message === "function" ? message(pending) : message);
  return pending;
}

test("服务端重启过：刚收下、没存上的再发一次，存上的不发，先后不变", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("saved", "one", "two");
  latest().die();
  net.sendOp({ op: "add", strokes: [pen("offline")] });
  const pending = comeBack((asked) => from("2", { applied: [asked[0]] }));
  assert.equal(pending.length, 4);
  assert.deepEqual(opsOf(latest()), ["one", "two", "offline"]);
});

test("只是断了一下、服务端没重启：收下的不再发", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  comeBack(from("1"));
  assert.deepEqual(opsOf(latest()), []);
  assert.equal(net.status, "online");
});

test("收下很久的早就存了，不留；服务端说存不进去时一直留着", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("old");
  pass(40_000, true);
  assert.equal(comeBack(from("1")).length, 0);
  latest().receive({ t: "unsaved", reason: "full" });
  accepted("stuck");
  pass(40_000, true);
  comeBack(from("2"));
  assert.deepEqual(opsOf(latest()), ["stuck"]);
});

test("断开之后过多久都不算存过", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  latest().die();
  pass(600_000);
  latest().open();
  latest().receive(from("2"));
  assert.deepEqual(opsOf(latest()), ["one"]);
});

test("只读打开时不问也不发，换成能写的再补", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  net.target.readonly = true;
  assert.deepEqual(comeBack(from("2")), []);
  assert.deepEqual(opsOf(latest()), []);
  net.open("b");
  latest().receive(from("2", { t: "switch" }));
  assert.deepEqual(opsOf(latest()), ["one"]);
});

test("重启后的服务端先来了别的消息又断开、不收这次握手：等多久都还记着要补", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  latest().die();
  pass(61_500);
  latest().open();
  latest().receive({ t: "boards", boards: [] });
  latest().receive({ t: "unsaved", reason: null });
  assert.equal(comeBack(from("2")).length, 1);
  assert.deepEqual(opsOf(latest()), ["one"]);
});

test("只读开了很久再换成能写的：照样补", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  net.target.readonly = true;
  comeBack(from("2"));
  pass(40_000, true);
  net.open("b");
  latest().receive(from("2", { t: "switch" }));
  assert.deepEqual(opsOf(latest()), ["one"]);
});

test("早就存好的白板后来被彻底删掉：不说没有同步，也不留在队列里", () => {
  const heard = [];
  net.onMessage = (msg) => heard.push(msg.t);
  latest().open();
  latest().receive(from("1"));
  accepted("one");
  comeBack(from("2", { board: { id: "other" } }));
  const [op] = latest().sent.filter((msg) => msg.t === "op");
  assert.equal(op.board, "b");
  latest().receive({ t: "ack", cid: op.cid, board: "b", seq: 0, rejected: "deleted" });
  assert.ok(!heard.includes("rejected"));
  assert.equal(net.outbox.length, 0);
  assert.equal(net.status, "online");
});

test("清空之前写的不补，之后写的补", () => {
  latest().open();
  latest().receive(from("1"));
  accepted("before");
  latest().receive({ t: "ack", cid: net.sendOp({ op: "clear" }), board: "b", seq: 3 });
  accepted("after");
  comeBack(from("2"));
  assert.deepEqual(opsOf(latest()), ["after"]);
});
