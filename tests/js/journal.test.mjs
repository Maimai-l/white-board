// cache.js 的 Journal：没送到的操作怎么记、怎么清（docs/backlog/033 的 A24）。假的 Cache 和 localStorage。

import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";

import { Journal } from "../../packages/inksync/inksync/web/cache.js";

const DAY = 86400 * 1000;
const item = (cid, n, more = {}) => ({ cid, n, board: "b", op: { op: "add", strokes: [] }, link: 3, ...more });
const cids = (items) => items.map((one) => one.cid);

let store; // op: 开头的那些
let old; // 1.3.0 存的那一条
let calls;
let works;
let failures;
let journal;

const cache = {
  name: "inksync:",
  async loadOps() {
    return { items: [...store.values()].sort((a, b) => a.n - b.n), old };
  },
  async saveOps(items, removed) {
    calls.push([cids(items), removed]);
    const ok = works;
    await null;
    if (!ok) return false;
    for (const one of items) store.set(`op:${one.cid}`, one);
    for (const key of removed) {
      store.delete(key);
      if (key === "pending") old = [];
    }
    return true;
  },
};
const settled = () => new Promise((resolve) => setImmediate(resolve));
const fresh = () => new Journal(cache, () => (failures += 1));

beforeEach(() => {
  globalThis.localStorage = Object.create(
    {
      getItem(key) {
        return this[key];
      },
      setItem(key, value) {
        this[key] = value;
      },
      removeItem(key) {
        delete this[key];
      },
    },
  );
  mock.method(console, "warn", () => {});
  store = new Map();
  old = [];
  calls = [];
  works = true;
  failures = 0;
  journal = fresh();
});

test("写一项记一项，不重写别的；收到回执的等 sync 再删", async () => {
  const [one, two] = [item("1", 10), item("2", 11)];
  journal.add(one);
  journal.add(two);
  assert.deepEqual(calls, [[["1"], []], [["2"], []]]);
  await settled();
  journal.sync([two]);
  await settled();
  assert.deepEqual(calls.slice(2), [[[], ["op:1"]]]);
  journal.sync([two]);
  assert.equal(calls.length, 3); // 没有变化就不写
  assert.equal("link" in store.get("op:2"), false);
});

test("队列里的一项变了才重写", async () => {
  const one = item("1", 10);
  journal.add(one);
  await settled();
  one.held = "denied";
  journal.sync([one]);
  await settled();
  assert.equal(store.get("op:1").held, "denied");
});

test("别的标签页记的不删：只动自己记过、读出来过的", async () => {
  store.set("op:x", item("x", 5));
  journal.add(item("1", 10));
  journal.sync([]);
  await settled();
  assert.deepEqual([...store.keys()], ["op:x"]);
});

test("1.3.0 存的一条换成一项一条，排在最前面", async () => {
  old = [item("a", 1), item("b", 2)];
  store.set("op:c", item("c", 500));
  const items = await journal.load();
  assert.deepEqual(cids(items), ["a", "b", "c"]);
  journal.sync(items);
  await settled();
  assert.deepEqual([...store.keys()].sort(), ["op:a", "op:b", "op:c"]);
  assert.deepEqual(old, []);
});

test("写不进去：只说一次，每次只试刚写的那一项；写得进了把没存下的一起补上", async () => {
  works = false;
  const items = [1, 2, 3, 4].map((n) => item(`${n}`, n));
  for (const one of items.slice(0, 3)) {
    journal.add(one);
    await settled();
  }
  assert.deepEqual(calls.map(([wrote]) => wrote), [["1"], ["2"], ["3"]]);
  journal.sync(items.slice(0, 3));
  await settled();
  assert.equal(failures, 1);
  works = true;
  journal.add(items[3]); // 不等下一次 sync：一直在写的话，它要等到停笔
  await settled();
  assert.deepEqual([...store.keys()].sort(), ["op:1", "op:2", "op:3", "op:4"]);
  const before = calls.length;
  journal.sync(items);
  assert.equal(calls.length, before); // 都存下了
});

test("没存下的几项里，已经送到的不再补", async () => {
  works = false;
  const [one, two] = [item("1", 1), item("2", 2)];
  journal.add(one);
  await settled();
  journal.sync([]);
  await settled();
  works = true;
  journal.add(two);
  await settled();
  assert.deepEqual([...store.keys()], ["op:2"]);
});

test("页面没了时还没确认存下的几项，下次一起读出来，存好之后才删", async () => {
  const [one, two] = [item("1", 1), item("2", 2)];
  journal.add(one);
  await settled();
  works = false;
  journal.add(two);
  journal.part([one, two]);
  assert.equal(Object.keys(localStorage).length, 1);

  const next = fresh();
  const items = await next.load();
  assert.deepEqual(cids(items), ["1", "2"]);
  next.sync(items);
  await settled();
  assert.equal(Object.keys(localStorage).length, 1); // 还是写不进去：留着
  works = true;
  next.sync(items);
  await settled();
  assert.equal(Object.keys(localStorage).length, 0);
  assert.deepEqual([...store.keys()], ["op:1", "op:2"]);
});

test("都存下了就不往 localStorage 里放", async () => {
  const one = item("1", 1);
  journal.add(one);
  await settled();
  journal.part([one]);
  assert.equal(Object.keys(localStorage).length, 0);
});

test("白板彻底删除满 30 天的清掉，别的留多久都在", async () => {
  const now = 100 * DAY;
  store.set("op:1", item("1", 1, { held: "deleted", since: now - 31 * DAY }));
  store.set("op:2", item("2", 2, { held: "deleted", since: now - 29 * DAY }));
  store.set("op:3", item("3", 3, { held: "denied", since: now - 90 * DAY }));
  const items = await journal.load(now);
  assert.deepEqual(cids(items), ["2", "3"]);
  journal.sync(items);
  await settled();
  assert.deepEqual([...store.keys()], ["op:2", "op:3"]);
});

const left = () => Object.keys(localStorage).flatMap((key) => cids(JSON.parse(localStorage[key]))).sort();

test("一直写不进去：送到了的从 localStorage 里去掉，没送到的还留着", async () => {
  works = false;
  const items = [item("1", 1), item("2", 2)];
  journal.part(items);
  const next = fresh();
  const back = await next.load();
  assert.deepEqual(left(), ["1", "2"]);
  next.sync(back.slice(1));
  await settled();
  assert.deepEqual(left(), ["2"]);
  next.sync([]);
  await settled();
  assert.equal(Object.keys(localStorage).length, 0);
});

test("一直写不进去，切到后台很多次：localStorage 里每项只有一份，刷新之后也是", async () => {
  works = false;
  const items = [item("1", 1), item("2", 2)];
  for (let n = 0; n < 5; n += 1) journal.part(items);
  assert.equal(Object.keys(localStorage).length, 1);
  const next = fresh();
  const back = await next.load();
  const third = item("3", 3);
  for (let n = 0; n < 3; n += 1) next.part([...back, third]);
  assert.deepEqual(left(), ["1", "2", "3"]);
  back[0].held = "denied"; // 变了的换成新的样子，旧的不留
  next.part([...back, third]);
  assert.deepEqual(left(), ["1", "2", "3"]);
  const again = await fresh().load();
  assert.deepEqual(again.map((one) => one.held), ["denied", undefined, undefined]);
});

test("别的标签页在同一份里又加了几项：这边清自己送到的，不动新加的", async () => {
  works = false;
  journal.part([item("1", 1)]);
  const other = fresh();
  await other.load();
  journal.part([item("1", 1), item("2", 2)]);
  other.sync([]);
  await settled();
  assert.deepEqual(left(), ["2"]);
});

test("localStorage 里坏了的一份不挡住别的，也不删", async () => {
  journal.part([item("1", 1)]);
  for (const [key, text] of [["0", '[{"cid":'], ["z", "null"], ["zz", '[null, {"n": 3}]']]) localStorage.setItem(`inksync:left:${key}`, text);
  const next = fresh();
  assert.deepEqual(cids(await next.load()), ["1"]);
  assert.ok(console.warn.mock.callCount() >= 2);
  next.sync([]);
  assert.equal(localStorage.getItem("inksync:left:0"), '[{"cid":');
});
