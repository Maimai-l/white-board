// 答题横线的计算（whiteboard/web/static/js/text-rules.js）。它从 /inksync/ 引用别的文件，node 里换成真的路径。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { rowHeight } from "../../packages/inksync/inksync/web/text.js";

const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
const source = readFileSync(new URL("../../whiteboard/web/static/js/text-rules.js", import.meta.url), "utf8");
const { firstLine, frameOn, resizedOnLine, ruleAt, withBlankEnds, withoutBlankEnds } = await import(
  `data:text/javascript,${encodeURIComponent(source.replaceAll('"/inksync/', `"${web}`))}`
);

const ROW = [60, 520, 200, 225.5, 251, 276.5];
const at = (rules, x, y, lines = [], fs = 11) => ruleAt({ lines, rules }, x, y, fs);
const box = (rule, x, more = {}) => ({ id: "t", tool: "text", x, fs: 11, w: 1, ...frameOn(rule, 11), ...more });

test("点在两条线之间是写在下面那条上，线的下面一点点还算这条", () => {
  assert.equal(at([ROW], 300, 210).index, 1);
  assert.equal(at([ROW], 300, 203).index, 0);
  assert.equal(at([ROW], 300, 182).index, 0);
  assert.equal(at([ROW], 300, 170), null); // 第一条上面太远
  assert.equal(at([ROW], 300, 285), null); // 最后一条下面
  assert.equal(at([ROW], 40, 210), null);
  assert.equal(at([ROW], 300, 210).gap, 25.5);
});

test("太密、太稀、太短的一排只对齐点的那一条", () => {
  assert.equal(at([[60, 520, 200, 209, 218]], 300, 207).gap, null);
  assert.equal(at([[60, 520, 200, 270, 340]], 300, 262).gap, null);
  assert.equal(at([[60, 100, 200, 225.5]], 80, 220).gap, null);
  assert.equal(at([[60, 520, 200]], 300, 195).gap, null);
});

test("点在原有的字上不坐到下面的线上，点在排成横线的符号上算", () => {
  assert.equal(at([ROW], 300, 210, [[60, 400, 213, 11]]), null);
  assert.equal(at([ROW], 300, 222, [[60, 520, 224.4, 11]]).index, 1); // 下划线符号
  assert.equal(at([ROW], 300, 222, [[60, 520, 225.6, 11]]).index, 1); // 句点：基线就是线，字的位置只留一位小数
});

test("框认得出自己在这一排的第几条，挪开了就不认", () => {
  const rule = at([ROW], 300, 245);
  const one = box(rule, "字");
  assert.equal(firstLine(one, rule), 2);
  assert.equal(firstLine({ ...one, p: one.p.map((v, i) => (i % 3 === 1 ? v + 8 : v)) }, rule), null);
  assert.equal(firstLine({ ...one, lh: 20 }, rule), null);
  assert.equal(firstLine({ ...one, p: [90, ...one.p.slice(1)] }, rule), null);
});

test("进编辑器补上头尾的空行，存的时候去掉，字一直在原来的线上", () => {
  const rule = at([ROW], 300, 245);
  const one = box(rule, "一二", { b: [0, 1] });
  const open = withBlankEnds(one, 2, 1);
  assert.equal(open.x, "\n\n一二\n");
  assert.deepEqual(open.b, [2, 3]);
  assert.equal(firstLine(open, rule), 0);
  assert.deepEqual(withoutBlankEnds(open), one);
  assert.deepEqual(withoutBlankEnds({ ...open, b: [1, 3] }), one);
  assert.equal(withoutBlankEnds(one), one);
  assert.equal(withoutBlankEnds({ ...one, x: "一\n\n二" }).x, "一\n\n二"); // 中间的空行是空着的横线
});

test("还没写字的框，在光标那一行；全是空行等于没写", () => {
  const rule = at([ROW], 300, 245);
  const open = withBlankEnds(box(rule, ""), 2, 1);
  const kept = withoutBlankEnds({ ...open, b: [0, 2] }, 2);
  assert.equal(kept.x, "");
  assert.equal("b" in kept, false);
  assert.equal(firstLine(kept, rule), 2);
  assert.equal(firstLine(withoutBlankEnds(open, 3), rule), 3);
});

test("字比行距还大时先照字号排，行距留着，缩回来就复原", () => {
  const rule = at([ROW], 300, 245);
  const one = box(rule, "字");
  const bigger = resizedOnLine(one, 22);
  assert.equal(firstLine(bigger, rule), 2);
  const huge = resizedOnLine(bigger, 30);
  assert.equal(huge.lh, 25.5);
  assert.equal(firstLine(huge, rule), null);
  assert.equal(rowHeight(huge), 42);
  const back = resizedOnLine(huge, 11);
  back.p.forEach((value, i) => assert.ok(Math.abs(value - one.p[i]) < 1e-9));
});
