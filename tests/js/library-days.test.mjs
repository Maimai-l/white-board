// library-days.js：「最近」按本地日期分组的边界。午夜、七天的边、夏令时换钟的那几天、跨年。
// Node 每次算日期都重新看 process.env.TZ，所以换时区不用另起进程。

import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { boardDate, dayStart, recentGroup } from "../../whiteboard/web/static/js/library-days.js";

const HOUR = 3600 * 1000;
const before = process.env.TZ;

afterEach(() => {
  if (before === undefined) delete process.env.TZ;
  else process.env.TZ = before;
});

/** 本地时刻，秒（白板的 updated 就是秒）。 */
const local = (...parts) => new Date(...parts).getTime() / 1000;
const group = (when, now) => recentGroup(when, now * 1000);

test("今天从本地零点起，零点前一秒是本周", () => {
  process.env.TZ = "Asia/Shanghai";
  const now = local(2026, 11, 22, 12);
  assert.equal(group(local(2026, 11, 22), now), "today");
  assert.equal(group(local(2026, 11, 22) - 1, now), "week");
  assert.equal(group(now, now), "today");
});

test("本周是今天之前的六天：六天前的零点算，再早一秒是更早", () => {
  process.env.TZ = "Asia/Shanghai";
  // 从早到晚都一样，和现在几点没有关系
  for (const now of [local(2026, 11, 22), local(2026, 11, 22, 23, 59, 59)]) {
    assert.equal(group(local(2026, 11, 16), now), "week");
    assert.equal(group(local(2026, 11, 16) - 1, now), "earlier");
  }
});

test("不是从星期一开始：星期一看上个星期二，还是本周", () => {
  process.env.TZ = "Asia/Shanghai";
  const monday = local(2026, 11, 21, 9);
  assert.equal(new Date(monday * 1000).getDay(), 1);
  assert.equal(group(local(2026, 11, 15, 9), monday), "week");
  assert.equal(group(local(2026, 11, 14, 23, 59), monday), "earlier");
});

test("过了零点，同一块白板从今天变成本周", () => {
  process.env.TZ = "Asia/Shanghai";
  const when = local(2026, 11, 22, 23, 50);
  assert.equal(group(when, local(2026, 11, 22, 23, 59, 59)), "today");
  assert.equal(group(when, local(2026, 11, 23)), "week");
  assert.equal(boardDate(when, local(2026, 11, 22, 23, 59, 59) * 1000), "23:50");
  assert.equal(boardDate(when, local(2026, 11, 23) * 1000), "昨天 23:50");
});

test("同一个时刻在不同时区是不同的日子", () => {
  const when = Date.UTC(2026, 11, 21, 15, 30) / 1000;
  const now = Date.UTC(2026, 11, 22, 2) / 1000;
  process.env.TZ = "Asia/Shanghai"; // 21 日 23:30
  assert.equal(group(when, now), "week");
  process.env.TZ = "Asia/Tokyo"; // 22 日 00:30
  assert.equal(group(when, now), "today");
});

test("夏令时换钟的日子有 23 或 25 小时，边界还是零点", () => {
  process.env.TZ = "America/New_York";
  // 2026-03-08 只有 23 小时
  assert.equal(dayStart(local(2026, 2, 9, 12) * 1000) - dayStart(local(2026, 2, 8, 12) * 1000), 23 * HOUR);
  assert.equal(boardDate(local(2026, 2, 7, 23, 30), local(2026, 2, 9, 0, 30) * 1000), "3月7日");
  assert.equal(boardDate(local(2026, 2, 8), local(2026, 2, 9, 0, 30) * 1000), "昨天 00:00");
  assert.equal(group(local(2026, 2, 6), local(2026, 2, 12, 12)), "week");
  assert.equal(group(local(2026, 2, 6) - 1, local(2026, 2, 12, 12)), "earlier");
  // 2026-11-01 有 25 小时
  assert.equal(dayStart(local(2026, 10, 2, 12) * 1000) - dayStart(local(2026, 10, 1, 12) * 1000), 25 * HOUR);
  assert.equal(boardDate(local(2026, 10, 1, 0, 30), local(2026, 10, 2, 12) * 1000), "昨天 00:30");
  assert.equal(group(local(2026, 9, 30), local(2026, 10, 5, 12)), "week");
});

test("零点被夏令时跳过的地方，一天从跳过之后的第一刻起", () => {
  process.env.TZ = "America/Santiago"; // 2026-09-06 从 00:00 直接跳到 01:00
  const now = local(2026, 8, 6, 12);
  assert.equal(new Date(dayStart(now * 1000)).getHours(), 1);
  assert.equal(group(dayStart(now * 1000) / 1000, now), "today");
  assert.equal(group(dayStart(now * 1000) / 1000 - 1, now), "week");
});

test("跨月、跨年照样往前数", () => {
  process.env.TZ = "Asia/Shanghai";
  const now = local(2027, 0, 3, 8);
  assert.equal(group(local(2026, 11, 28), now), "week");
  assert.equal(group(local(2026, 11, 28) - 1, now), "earlier");
  assert.equal(boardDate(local(2027, 0, 1, 9), now * 1000), "1月1日");
  assert.equal(boardDate(local(2026, 11, 31, 9), now * 1000), "2026年12月31日");
});

test("时间比现在还晚（别的设备的钟快了）算今天", () => {
  process.env.TZ = "Asia/Shanghai";
  assert.equal(group(local(2026, 11, 23, 1), local(2026, 11, 22, 23)), "today");
});
