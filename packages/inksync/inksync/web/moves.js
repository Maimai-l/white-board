// 整块挪过内容之后，按挪之前的版面写的操作落到哪里。和服务端的（inksync/moves.py）一个规则，说明在那里；
// 两边用同一份数据检查（tests/js/moves.test.mjs）。
//
// 页面自己也算一遍：没送到的几步马上显示在对的地方，不等服务端的回执。

const START = "0";

/** 签发这个 epoch 时的版面。 */
export function layoutIn(epoch) {
  return String(epoch || "").split("-")[0].split(".")[3] || START;
}

/** 从 ``layout`` 到现在挪过的几次；没挪过、不认识的版面返回空的。 */
export function movesSince(meta, layout) {
  const known = (meta && Array.isArray(meta.moves) && meta.moves) || [];
  for (let i = known.length - 1; i >= 0; i -= 1) if (known[i].from === layout) return known.slice(i);
  return [];
}

function forward(center, moves) {
  let [now, total] = [center, 0];
  for (const { at, dy } of moves) {
    if (now > at) {
      now += dy;
      total += dy;
    }
  }
  return total;
}

function backward(center, moves) {
  let [then, total] = [center, 0];
  for (const { at, dy } of [...moves].reverse()) {
    if (then > at + dy) {
      then -= dy;
      total += dy;
    }
  }
  return total;
}

function span(values) {
  let [low, high] = [Infinity, -Infinity];
  for (const value of values) {
    if (value < low) low = value;
    if (value > high) high = value;
  }
  return low <= high ? [low, high] : null;
}

const rowsOf = (stroke) => span(stroke.p.filter((_, i) => i % 3 === 1));
const middle = ([low, high]) => (low + high) / 2;
const shiftMask = (chains, dy) => chains.map((chain) => chain.map((v, i) => (i && i % 2 === 0 ? v + dy : v)));

/** 不认识的内容（kinds.js）的 m 不一定是遮罩：不像的不动。 */
const isMask = (m) => Array.isArray(m) && m.length > 0
  && m.every((chain) => Array.isArray(chain) && chain.every((value) => typeof value === "number"));

function shift(stroke, dy) {
  if (!dy) return stroke;
  const out = { ...stroke, p: stroke.p.map((v, i) => (i % 3 === 1 ? v + dy : v)) };
  if (isMask(stroke.m)) out.m = shiftMask(stroke.m, dy);
  return out;
}

function carryMask(item, moves, stroke) {
  const rows = span((item.m || []).flatMap((chain) => chain.filter((_, i) => i && i % 2 === 0)));
  if (!rows) return item;
  let dy = forward(middle(rows), moves);
  const at = stroke && rowsOf(stroke);
  if (at) {
    const away = (by) => Math.max(at[0] - (middle(rows) + by), middle(rows) + by - at[1], 0);
    const back = backward(middle(at), moves);
    if (away(back) <= away(dy)) dy = back;
  }
  return dy ? { ...item, m: shiftMask(item.m, dy) } : item;
}

/**
 * 按旧版面写的一个操作（和它的 ``base``）换到现在的版面上，不改传进来的。``strokeOf(id)``：那一笔现在的样子。
 */
export function carry(op, base, moves, strokeOf) {
  if (!moves.length) return { op, base };
  const by = new Map(Object.entries(base || {}).map(([id, box]) => [id, forward(middle(rowsOf(box)), moves)]));
  const one = (stroke) => {
    const before = base && base[stroke.id];
    const stays = before && before.p[0] === stroke.p[0] && before.p[1] === stroke.p[1];
    return shift(stroke, stays ? by.get(stroke.id) : forward(middle(rowsOf(stroke)), moves));
  };
  let out = op;
  if (op.op === "add" || op.op === "restore" || op.op === "update") out = { ...op, strokes: op.strokes.map(one) };
  if (op.op === "mask") out = { ...op, masks: op.masks.map((item) => carryMask(item, moves, strokeOf(item.id))) };
  const moved = base && Object.fromEntries(Object.entries(base).map(([id, box]) => [id, shift(box, by.get(id))]));
  return { op: out, base: moved };
}
