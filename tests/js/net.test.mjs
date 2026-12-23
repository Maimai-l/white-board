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

test("换了白板之后补发原来那块的：带上那块的 epoch；现在这块的不带", () => {
  writtenBeforeSwitch({ op: "add", n: 1 });
  net.sendOp({ op: "add", n: 2 });
  assert.deepEqual(opsSent().map(({ board, epoch }) => [board, epoch]), [["b", "e"], ["next", undefined]]);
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

test("白板彻底删除了：内容留着，不再发", () => {
  writtenBeforeSwitch({ op: "add", n: 1 }, { op: "remove", ids: ["x"] });
  for (const item of [...net.outbox]) reject(item, "deleted");
  assert.deepEqual(net.outbox.map((item) => item.op.op), ["add"], "擦掉的不用留");
  latest().receive({ t: "switch", board: { id: "b" }, epoch: "e3", seq: 0 });
  assert.equal(opsSent().length, 2);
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

test("只读期间没收下的，解除只读后再发", () => {
  join();
  net.sendOp({ op: "add", n: 1 });
  reject(net.outbox[0], "locked");
  assert.equal(opsSent().length, 1);
  net.retryHeld();
  assert.equal(opsSent().length, 2);
});

// 断线时改的文字框、没收到的回执（docs/protocol.md「断线时改的文字框」）

const reconnect = (extra = {}) => {
  latest().die();
  pass(3000);
  latest().open();
  latest().receive({ t: "sync", board: { id: "b" }, epoch: "e", seq: 1, ops: [], ...extra });
};

test("连着时改的文字不带 late；断线时改的、断线前没收到回执的都带", () => {
  join();
  net.sendOp({ op: "update", n: 1 }, { base: { x: "旧" } });
  assert.equal(opsSent()[0].late, undefined);
  latest().die();
  net.sendOp({ op: "update", n: 2 }, { base: { x: "一" } });
  net.sendOp({ op: "update", n: 3 }, { base: { y: "别的框" } });
  net.sendOp({ op: "add", n: 4 });
  const [first, , third] = net.outbox.map((item) => item.cid);
  reconnect();
  assert.deepEqual(opsSent().map((msg) => msg.late), [
    { base: { x: "旧" }, fork: first },
    { base: { x: "一" }, fork: first }, // 改的是同一个框，和前一步算同一次
    { base: { y: "别的框" }, fork: third },
    undefined,
  ]);
});

test("断线时改的还没回执，接着改的算同一次；收到回执之后改的就是平常的", () => {
  join();
  latest().die();
  net.sendOp({ op: "update", n: 1 }, { base: { x: "旧" } });
  reconnect();
  const [first] = net.outbox;
  net.sendOp({ op: "update", n: 2 }, { base: { x: "一" } });
  assert.deepEqual(opsSent().at(-1).late, { base: { x: "一" }, fork: first.cid });
  for (const item of [...net.outbox]) latest().receive({ t: "ack", cid: item.cid, board: "b", seq: 2 });
  net.sendOp({ op: "update", n: 3 }, { base: { x: "二" } });
  assert.equal(opsSent().at(-1).late, undefined);
});

test("重连时问哪些已经算过，算过的不再发", () => {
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
