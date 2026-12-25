// 两台设备改了同一个文字框时怎么合（docs/protocol.md「合并文字框」）。
//
// 算数的是服务端（inksync/textmerge.py）；这里用同一套算法，用在三处：没收到回执的改动贴到别人改过的框上、
// 编辑器开着时并进别人改的字、撤销一步文字而别人后来又改过。两份实现的结果必须一个字不差，
// packages/inksync/tests/fixtures/textmerge.json 同时检查两边。改这里就要改那里。

import { marksOf, setMarks } from "./kinds.js";

const EPS = 0.07; // 坐标差不到这么多算没动：存盘时坐标有取整
const SIZE_EPS = 0.001; // 字号
const MAX_EDITS = 1000; // 差了这么多处以上就不细比，中间那一截当成整个换过

/** a 里每个字对应 b 里的第几个，删掉了的是 -1。改动最少的对法（Myers），结果是确定的。 */
function match(a, b) {
  const out = new Array(a.length).fill(-1);
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) {
    out[start] = start;
    start += 1;
  }
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA -= 1;
    endB -= 1;
    out[endA] = endB;
  }
  const n = endA - start;
  const m = endB - start;
  if (!n || !m) return out;
  const most = Math.min(n + m, MAX_EDITS);
  const v = new Array(2 * most + 3).fill(0);
  const off = most + 1;
  const trace = [];
  let found = false;
  for (let d = 0; d <= most && !found; d++) {
    trace.push(v.slice(off - d - 1, off + d + 2));
    for (let k = -d; k <= d; k += 2) {
      const down = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]);
      let x = down ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[start + x] === b[start + y]) {
        x += 1;
        y += 1;
      }
      v[off + k] = x;
      if (x >= n && y >= m) {
        found = true;
        break;
      }
    }
  }
  if (!found) return out;
  let x = n;
  let y = m;
  for (let d = trace.length - 1; d >= 0; d--) {
    const row = trace[d];
    const k = x - y;
    const down = k === -d || (k !== d && row[d + k] < row[d + k + 2]);
    const prevK = down ? k + 1 : k - 1;
    const prevX = row[d + 1 + prevK];
    const prevY = prevX - prevK;
    while (x > prevX && y > prevY) {
      x -= 1;
      y -= 1;
      out[start + x] = start + y;
    }
    x = prevX;
    y = prevY;
  }
  return out;
}

/** 字（一个表情算一个）、每个字是不是粗体、在字符串里的位置。 */
function charsOf(box) {
  const chars = Array.from(box.x || "");
  const ranges = box.b || [];
  const bold = [];
  const at = [];
  let pos = 0;
  let k = 0;
  for (const char of chars) {
    while (k + 1 < ranges.length && pos >= ranges[k + 1]) k += 2;
    bold.push(k + 1 < ranges.length && pos >= ranges[k]);
    at.push(pos);
    pos += char.length;
  }
  return { chars, bold, at };
}

const startsWith = (list, head) => head.length <= list.length && head.every((char, i) => list[i] === char);

/**
 * 按字合并。返回 {text, bold, caret}；caret(offset)：``mine`` 里 offset 处的光标在合并后的哪里
 * （留在它前面那个字的后面）。
 */
export function mergeText(base, cur, mine) {
  const b = charsOf(base);
  const c = charsOf(cur);
  const m = charsOf(mine);
  const toC = match(b.chars, c.chars);
  const toM = match(b.chars, m.chars);
  const fromC = new Set(toC);
  const fromM = new Set(toM);
  const out = []; // [字, 粗体, 在 mine 里的第几个]
  let atC = 0;
  let atM = 0;
  for (let i = 0; i <= b.chars.length; i++) {
    const last = i === b.chars.length;
    if (!last && (toC[i] < 0 || toM[i] < 0)) continue;
    const endC = last ? c.chars.length : toC[i];
    const endM = last ? m.chars.length : toM[i];
    // 两个都还在的字之间，两边各自写的
    const newC = [];
    const newM = [];
    for (let j = atC; j < endC; j++) if (!fromC.has(j)) newC.push(j);
    for (let j = atM; j < endM; j++) if (!fromM.has(j)) newM.push(j);
    const textC = newC.map((j) => c.chars[j]);
    const textM = newM.map((j) => m.chars[j]);
    // 一样的只算一次；一段是另一段的开头时取长的：回执丢了重发的就是这样
    const longerM = startsWith(textM, textC);
    const longerC = !longerM && startsWith(textC, textM);
    if (!longerM) newC.forEach((j, at) => out.push([c.chars[j], c.bold[j], longerC && at < newM.length ? newM[at] : -1]));
    if (!longerC) for (const j of newM) out.push([m.chars[j], m.bold[j], j]);
    if (!last) {
      const theirs = c.bold[toC[i]];
      const ours = m.bold[toM[i]];
      out.push([b.chars[i], ours !== b.bold[i] ? ours : theirs, toM[i]]);
      atC = endC + 1;
      atM = endM + 1;
    }
  }
  const bold = [];
  const ends = new Array(m.chars.length).fill(-1); // mine 的每个字在合并后结束的位置
  let pos = 0;
  for (const [char, isBold, index] of out) {
    const end = pos + char.length;
    if (isBold) {
      if (bold.length && bold[bold.length - 1] === pos) bold[bold.length - 1] = end;
      else bold.push(pos, end);
    }
    if (index >= 0) ends[index] = end;
    pos = end;
  }
  const caret = (offset) => {
    let at = 0;
    for (let j = 0; j < m.chars.length && m.at[j] < offset; j++) if (ends[j] >= 0) at = ends[j];
    return at;
  };
  return { text: out.map(([char]) => char).join(""), bold, caret };
}

const near = (a, b) => Math.abs(a - b) < EPS;
const sameSize = (a, b) => Math.abs((a.fs || 18) - (b.fs || 18)) < SIZE_EPS;
const sameSpacing = (a, b) => Math.abs((a.lh || 0) - (b.lh || 0)) < SIZE_EPS;
const frameOf = ({ p }) => [p[0], p[1], p[3] - p[0], p[4] - p[1]];
const same = (a, b) => (a || []).length === (b || []).length && (a || []).every((value, i) => value === b[i]);

/** 两份框的内容是不是一样（不看层叠顺序和自动换行的位置）。 */
export function sameBox(a, b) {
  return (
    (a.x || "") === (b.x || "") && same(a.b, b.b) && a.color === b.color && !a.aw === !b.aw &&
    sameSize(a, b) && sameSpacing(a, b) && a.p.every((value, i) => near(value, b.p[i]))
  );
}

/** 三方合并一个框：改之前的、现在的、改成的。 */
export function mergeBox(base, cur, mine) {
  const out = { ...cur };
  for (const key of ["color", "aw", "lh", "dev"]) {
    if ((mine[key] || null) === (base[key] || null)) continue;
    delete out[key];
    if (mine[key]) out[key] = mine[key];
  }
  if (!sameSize(mine, base)) out.fs = mine.fs;
  const [old, now, next] = [base, cur, mine].map(frameOf);
  // 位置是一项：两台拖到两个地方时，不能横着用这台的、竖着用那台的
  const [x, y] = near(old[0], next[0]) && near(old[1], next[1]) ? now : next;
  const [w, h] = [2, 3].map((i) => (near(old[i], next[i]) ? now[i] : next[i]));
  out.p = [x, y, 0, x + w, y + h, 0];
  const { text, bold } = mergeText(base, cur, mine);
  out.x = text;
  delete out.b;
  delete out.br;
  if (bold.length) out.b = bold;
  if (!out.aw) {
    // 自动换行的位置：和哪一份排得一样就用哪一份的，都不一样就不带，画的时候再量
    const from = [mine, cur].find(
      (one) => (one.x || "") === text && same(one.b, bold) && sameSize(one, out) && near(one.p[3] - one.p[0], w),
    );
    if (from && from.br && from.br.length) out.br = from.br;
  }
  return out;
}

/**
 * 没收到回执的一步（net.js 的 outbox 里的一项）算上去之后，文字框 id 是什么样子。box 是算之前的样子，
 * 没有这个框是 null；返回也一样。和服务端的 textmerge.settle 一个规则。
 *
 * merges：服务端会不会合并。1.3 和更早的不会，后送到的整个盖掉先送到的。
 */
export function applyStep(box, { op, base }, id, merges = true) {
  const before = (merges && base && base[id]) || null;
  switch (op.op) {
    case "clear":
      return null;
    case "remove":
      if (!op.ids.includes(id)) return box;
      return box && before && !sameBox(before, box) ? box : null;
    case "add":
    case "restore":
      return box || op.strokes.find((stroke) => stroke.id === id) || null;
    case "update": {
      const mine = op.strokes.find((stroke) => stroke.id === id);
      if (!mine) return box;
      if (!box) return before && !sameBox(before, mine) ? mine : null;
      return before ? mergeBox(before, box, mine) : setMarks({ ...mine }, marksOf(box));
    }
    case "tag": {
      const tag = op.tags.find((one) => one.id === id);
      return box && tag ? setMarks({ ...box }, tag) : box;
    }
    default:
      return box;
  }
}
