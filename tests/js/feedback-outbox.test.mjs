// 反馈交给 Mac 的先后和重试（feedback-outbox.js）。假的 Mac、假的存储、自己拨的钟。

import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { Outbox, PATIENCE_MS } from "../../whiteboard/web/static/js/feedback-outbox.js";

const settled = async () => {
  for (let i = 0; i < 5; i++) await new Promise((resolve) => setImmediate(resolve));
};

let disk; // 这台设备上存着的
let how; // 存的时候：all、words、null
let mac; // Mac 收到的编号，按先后
let answers; // 编号 → 交过去怎么答；函数、值，或者一直不答的 Promise
let states; // Mac 知道的状态
let said;
let timers;
let box;

const item = (id, more = {}) => ({ id, text: id, screen: "png", submitted_at: 1, ...more });

const store = {
  items: async () => [...disk.values()],
  async keep(one) {
    if (!how) return null;
    disk.set(one.id, how === "words" ? { ...one, screen: null } : one);
    return how;
  },
  async remove(id) {
    disk.delete(id);
  },
};

function fresh() {
  return new Outbox({
    store,
    post: async (one, signal) => {
      mac.push(one.id);
      const answer = answers[one.id] ?? { state: "sending" };
      const aborted = new Promise((done) => signal.addEventListener("abort", () => done({ lost: true })));
      return Promise.race([typeof answer === "function" ? answer() : answer, aborted]);
    },
    ask: async (id) => states[id] || null,
    say: (id, state, detail) => said.push(detail && detail.dropped ? [id, state, "dropped"] : [id, state]),
    setTimer: (run, ms) => {
      timers.push({ run, ms });
      return timers[timers.length - 1];
    },
    clearTimer: (timer) => (timers = timers.filter((one) => one !== timer)),
  });
}

/** 过去 ``ms`` 毫秒：到点的都响一次。 */
async function pass(ms) {
  await settled();
  const due = timers.filter((one) => one.ms <= ms);
  timers = timers.filter((one) => one.ms > ms);
  for (const one of due) one.run();
  await settled();
}

beforeEach(() => {
  disk = new Map();
  how = "all";
  mac = [];
  answers = {};
  states = {};
  said = [];
  timers = [];
  box = fresh();
});

test("连着时直接交，不在这台设备上留", async () => {
  box.setOnline(true);
  assert.deepEqual(await box.submit(item("a")), {});
  box.hear("a", "sent");
  assert.deepEqual(said, [["a", "sending"], ["a", "sent"]]);
  assert.equal(disk.size, 0);
});

test("通知比返回先到：以通知为准", async () => {
  box.setOnline(true);
  answers.a = async () => {
    box.hear("a", "sent");
    return { state: "sending" };
  };
  await box.submit(item("a"));
  assert.deepEqual(said, [["a", "sent"]]);
  box.hear("a", "sent");
  assert.equal(said.length, 1, "同一个状态只说一次");
});

test("Mac 说存不了：窗口不关，也不在这台设备上留", async () => {
  box.setOnline(true);
  answers.a = { refused: "full" };
  assert.deepEqual(await box.submit(item("a")), { refused: "full" });
  assert.deepEqual([disk.size, said], [0, []]);
  answers.a = { state: "sending" };
  assert.deepEqual(await box.submit(item("a")), {}, "同一个编号再交");
});

test("没连着：存下，连接以后一份一份交，编号不变", async () => {
  assert.deepEqual(await box.submit(item("a")), {});
  assert.deepEqual(await box.submit(item("b")), {});
  assert.deepEqual(said, [["a", "mac"], ["b", "mac"]]);
  assert.deepEqual([mac, disk.size], [[], 2]);
  box.setOnline(true);
  await settled();
  assert.deepEqual([mac, disk.size], [["a", "b"], 0]);
});

test("页面重新载入：存着的照样交", async () => {
  await box.submit(item("a"));
  box = fresh();
  box.setOnline(true);
  assert.deepEqual(await box.load(), ["a"]);
  await settled();
  assert.deepEqual([mac, disk.size], [["a"], 0]);
});

test("一份交不成，后面的照样交；交不成的隔一会儿再试，间隔加倍", async () => {
  await box.submit(item("a"));
  await box.submit(item("b"));
  answers.a = { refused: "too-many" };
  timers = [];
  box.setOnline(true);
  await settled();
  assert.deepEqual([mac, [...disk.keys()]], [["a", "b"], ["a"]]);
  const waits = [];
  for (let i = 0; i < 10; i++) {
    waits.push(timers[0].ms);
    await pass(timers[0].ms);
  }
  assert.deepEqual(waits.slice(0, 4), [5000, 10000, 20000, 40000]);
  assert.equal(waits.at(-1), 15 * 60 * 1000);
  assert.equal(mac.length, 12);
  answers.a = undefined;
  await pass(timers[0].ms);
  assert.deepEqual([disk.size, timers], [0, []]);
});

test("Mac 迟迟没有回音：先存下、关窗口，后台接着交；断了就说连接以后再交", async () => {
  box.setOnline(true);
  answers.a = new Promise(() => {});
  const closing = box.submit(item("a"));
  await pass(PATIENCE_MS);
  assert.deepEqual(await closing, {});
  assert.deepEqual([said, disk.size], [[["a", "sending"]], 1]);
  box.setOnline(false);
  await settled();
  assert.deepEqual(said.at(-1), ["a", "mac"]);
  answers.a = undefined;
  box.setOnline(true);
  await settled();
  assert.deepEqual([mac, disk.size, said.at(-1)], [["a", "a"], 0, ["a", "sending"]]);
});

test("回音来得慢但是来了：存着的那一份删掉，不交第二次", async () => {
  box.setOnline(true);
  let reply;
  answers.a = new Promise((done) => (reply = done));
  const closing = box.submit(item("a"));
  await pass(PATIENCE_MS);
  await closing;
  reply({ state: "sending" });
  await settled();
  assert.equal(disk.size, 0);
  box.setOnline(false);
  box.setOnline(true);
  await settled();
  assert.deepEqual(mac, ["a"]);
});

test("关了窗口以后 Mac 才说存不了：说一声，还留着", async () => {
  box.setOnline(true);
  let reply;
  answers.a = new Promise((done) => (reply = done));
  const closing = box.submit(item("a"));
  await pass(PATIENCE_MS);
  await closing;
  reply({ refused: "full" });
  await settled();
  assert.deepEqual([said.at(-1), disk.size], [["a", "refused"], 1]);
  answers.a = undefined;
  await pass(5000);
  assert.equal(disk.size, 0);
});

test("这台设备上只存得下字、什么都存不下", async () => {
  how = "words";
  assert.deepEqual(await box.submit(item("a")), {});
  assert.deepEqual(said, [["a", "mac", "dropped"]]);
  how = null;
  assert.deepEqual(await box.submit(item("b")), { refused: "device" });
  assert.deepEqual(said.length, 1);
});

test("这台设备上存不下、Mac 又慢：等到有结果再关窗口", async () => {
  how = null;
  box.setOnline(true);
  let reply;
  answers.a = new Promise((done) => (reply = done));
  let result = null;
  box.submit(item("a")).then((value) => (result = value));
  await pass(PATIENCE_MS);
  assert.equal(result, null);
  reply({ state: "sending" });
  await settled();
  assert.deepEqual(result, {});
});

test("断线时漏掉的状态，连接以后问一次", async () => {
  box.setOnline(true);
  await box.submit(item("a"));
  await box.submit(item("b"));
  box.setOnline(false);
  Object.assign(states, { a: "sent", b: "network" });
  box.setOnline(true);
  await settled();
  assert.deepEqual(said.slice(2), [["a", "sent"], ["b", "network"]]);
});

test("别人交的不管", () => {
  assert.equal(box.hear("x", "sent"), false);
  assert.deepEqual(said, []);
});
