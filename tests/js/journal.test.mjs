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

test("写不进去：只说一次，之后的不逐笔去试；写得进了补上", async () => {
  works = false;
  const items = [item("1", 1), item("2", 2), item("3", 3)];
  journal.add(items[0]);
  await settled();
  journal.add(items[1]);
  journal.add(items[2]);
  assert.equal(calls.length, 1);
  journal.sync(items);
  await settled();
  assert.equal(failures, 1);
  works = true;
  journal.sync(items);
  await settled();
  assert.deepEqual([...store.keys()], ["op:1", "op:2", "op:3"]);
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
