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
