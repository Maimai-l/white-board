// 答题横线的计算（whiteboard/web/static/js/text-rules.js）。它从 /inksync/ 引用别的文件，node 里换成真的路径。
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const web = new URL("../../packages/inksync/inksync/web/", import.meta.url).href;
const source = readFileSync(new URL("../../whiteboard/web/static/js/text-rules.js", import.meta.url), "utf8");
const { firstLine, frameOn, reachRow, resizedOnLine, ruleAt, withoutBlankEnds } = await import(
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

test("往下、往上接着写补上空行，存的时候去掉头尾的空行，字一直在原来的线上", () => {
  const rule = at([ROW], 300, 245);
  const one = box(rule, "一二", { b: [0, 1] });
  assert.deepEqual(reachRow(one, 2), { stroke: { ...one, x: "一二\n\n" }, caret: 4 });
  const up = reachRow(one, -2);
  assert.equal(up.caret, 0);
  assert.equal(up.stroke.x, "\n\n一二");
  assert.deepEqual(up.stroke.b, [2, 3]);
  assert.equal(firstLine(up.stroke, rule), 0);
  assert.deepEqual(withoutBlankEnds({ ...up.stroke, x: "\n\n一二\n\n", b: [1, 3] }), one);
  assert.equal(withoutBlankEnds(one), one);
  assert.equal(withoutBlankEnds({ ...one, x: "\n\n", b: [0, 2] }).x, "");
  assert.equal(withoutBlankEnds({ ...one, x: "一\n\n二" }).x, "一\n\n二"); // 中间的空行是空着的横线
});

test("换字号后第一行还在线上，字比行距大时不再照横线的间隔", () => {
  const rule = at([ROW], 300, 245);
  const bigger = resizedOnLine(box(rule, "字"), 22);
  assert.equal(bigger.lh, 25.5);
  assert.equal(firstLine(bigger, rule), 2);
  assert.equal("lh" in resizedOnLine(box(rule, "字"), 30), false);
});
