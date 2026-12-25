// 正式操作（docs/protocol.md「操作」）里和网络、界面都无关的部分。

import { copyExtras, kindOf, marksOf, setMarks } from "./kinds.js";
import { sameBox } from "./textmerge.js";

// 一条操作最多带这么多笔、这么多个编号。1.3 和更早的服务端一条只收前 2000 笔、前 5000 个编号，
// 多出来的不声不响地丢掉（docs/backlog/033 的 A3）
const MAX_STROKES = 1000;
const MAX_IDS = 2000;
// 服务端一条消息最多 8 MB，超过就断开连接。大小按坐标的个数估计，每个最多 20 个字符
const MAX_BYTES = 4_000_000;
const NUMBER_BYTES = 20;
// 一样不认识的内容，自己的字段最多这么多才发。服务端一样最多收 5 MB（models.py 的 MAX_OWN_BYTES），
// 两边写成 JSON 的长短差一点，留了余地
const MAX_OWN_BYTES = 3_900_000;
// 每一笔都有的几项，算在固定的 200 里；点列另算
const BASIC = new Set(["id", "tool", "color", "w", "p", "n", "dev"]);

const LISTS = { add: "strokes", restore: "strokes", update: "strokes", mask: "masks", tag: "tags", remove: "ids" };

function bytesOf(item, base) {
  if (typeof item === "string") return base && base.has(item) ? bytesOf(base.get(item)) : 0;
  const before = base && base.has(item.id) ? bytesOf(base.get(item.id)) : 0;
  let size = before + 200 + (item.p ? item.p.length : 0) * NUMBER_BYTES;
  for (const key of Object.keys(item)) if (!BASIC.has(key) && !key.startsWith("_")) size += weigh(item[key]);
  return size;
}

/** 一个字段写成 JSON 最多多少字节：一个字最多 6 个（控制字符写成 \\u001f）。 */
function weigh(value) {
  if (typeof value === "string") return value.length * 6;
  if (!value || typeof value !== "object") return NUMBER_BYTES;
  let size = 0;
  if (Array.isArray(value)) for (const item of value) size += weigh(item);
  else for (const key of Object.keys(value)) size += key.length * 6 + weigh(value[key]);
  return size;
}

/**
 * 真正发出去的样子。更新的版本写的内容自己就比一条消息还大时，不带它自己的字段：服务端有这一样（刚清空、删掉的
 * 也记着），照它的补上（models.py 的 with_own_fields）。带着发会断开连接，重连后又是同一条，后面的都送不到。
 * 服务端重启过、补不出来时不收，这一项完整地留在队列里。
 */
export function fitted(op) {
  if (!op.strokes || !op.strokes.some(tooLarge)) return op;
  const bare = ({ id, tool, color, w, p, n, dev }) => ({ id, tool, color, w, p, n, dev });
  return { ...op, strokes: op.strokes.map((stroke) => (tooLarge(stroke) ? bare(stroke) : stroke)) };
}

function tooLarge(stroke) {
  if (!kindOf(stroke).unknown || bytesOf(stroke) <= MAX_OWN_BYTES) return false;
  return new TextEncoder().encode(JSON.stringify(copyExtras({}, stroke))).length > MAX_OWN_BYTES;
}

/**
 * 一步动了很多笔（清空后撤销、挪一大片、粘贴、删除）时切成几条，按顺序发，合起来和原来的一条一样。
 * 只管怎么发：撤销记录里仍是一步。``base``：编号 → 跟着一起发的文字框原来的样子，也算在大小里。
 */
export function splitOp(op, base = null) {
  const key = LISTS[op.op];
  const items = key ? op[key] : null;
  if (!Array.isArray(items)) return [op];
  const most = key === "ids" ? MAX_IDS : MAX_STROKES;
  const parts = [];
  let part = [];
  let bytes = 0;
  for (const item of items) {
    const size = bytesOf(item, base);
    if (part.length && (part.length >= most || bytes + size > MAX_BYTES)) {
      parts.push(part);
      part = [];
      bytes = 0;
    }
    part.push(item);
    bytes += size;
  }
  if (!parts.length) return [op];
  parts.push(part);
  return parts.map((list) => ({ ...op, [key]: list }));
}

/** 一条操作拆成一笔一条。没有笔画的原样返回。 */
export function eachStroke(op) {
  const key = LISTS[op.op];
  return key && key !== "ids" && Array.isArray(op[key]) ? op[key].map((item) => ({ ...op, [key]: [item] })) : [op];
}

/** 去掉 ``op`` 里动到 ``ids``（null 是全部）的那部分；什么都不剩时返回 null。 */
export function withoutStrokes(op, ids) {
  const key = LISTS[op.op];
  if (!key) return op;
  const left = ids ? op[key].filter((item) => !ids.has(typeof item === "string" ? item : item.id)) : [];
  if (left.length === op[key].length) return op;
  return left.length ? { ...op, [key]: left } : null;
}

/** 把 ``meta`` 操作的补丁算到一份白板信息上：给了的几项换掉，``data`` 按键合并（null 是删掉这个键）。 */
export function patchMeta(meta, patch) {
  const out = { ...meta };
  if (!patch) return out;
  for (const key of ["name", "background", "layers"]) if (key in patch) out[key] = patch[key];
  if (patch.data && typeof patch.data === "object") {
    out.data = { ...(out.data || {}) };
    for (const [key, value] of Object.entries(patch.data)) {
      if (value === null) delete out.data[key];
      else out.data[key] = value;
    }
  }
  return out;
}

/**
 * 待发的几步依次算到几笔上。``now``：编号 → 服务端上现在的样子（没有是 null），原地改成算完的样子；不在里面的
 * 编号不管。和服务端（inksync/hub.py 的 BoardRuntime.apply）一个规则，只是文字框不在这里合（textmerge.js）。
 */
export function replaySteps(now, ops) {
  for (const op of ops) {
    if (op.op === "clear") for (const id of now.keys()) now.set(id, null);
    if (op.op === "remove") for (const id of op.ids || []) if (now.has(id)) now.set(id, null);
    if (op.op === "add" || op.op === "restore") {
      for (const stroke of op.strokes || []) if (now.get(stroke.id) === null) now.set(stroke.id, stroke);
    }
    if (op.op === "update") {
      for (const stroke of op.strokes || []) {
        const old = now.get(stroke.id);
        if (old) now.set(stroke.id, setMarks({ ...stroke, n: old.n }, marksOf(old)));
      }
    }
    if (op.op === "tag") {
      for (const tag of op.tags || []) if (now.get(tag.id)) now.set(tag.id, setMarks({ ...now.get(tag.id) }, tag));
    }
    if (op.op === "mask") {
      for (const { id, m } of op.masks || []) if (now.get(id)) now.set(id, { ...now.get(id), m });
    }
  }
}

/** 一条操作里动了哪些 id；null 表示全部（清空）。 */
function touched(op) {
  if (op.op === "clear") return null;
  const items = op[LISTS[op.op]];
  return Array.isArray(items) ? items.map((item) => (typeof item === "string" ? item : item.id)) : [];
}

/**
 * 待发队列里对同一个文字框连着改的几步并成一步：改之前的样子用第一步的，改成的样子用最后一步的，编号也用
 * 最后一步的，并掉的编号记在 ``covers`` 里。打几个字存一步，断线时攒了十几步，一步步和别人的改动合并会合
 * 出不同的结果；并成一步，「打了又撤销」也就等于没改。
 *
 * 只并单个文字框的修改、删除、放回，而且后一步是接着前一步改的（中间收到过别人的改动就不是了）。
 * ``ready(item)``：这一项能不能并。
 */
export function mergeOutbox(items, ready) {
  const out = [];
  const open = new Map(); // 文字框 id → {at: 在 out 里的位置, now: 这一步之后的样子（删了是 null）}
  for (const item of items) {
    const { op, base, board } = item;
    const ids = touched(op);
    const id = ids && ids.length === 1 ? ids[0] : null;
    const chain = id === null ? null : open.get(id);
    const stroke = op.strokes ? op.strokes[0] : null;
    const follows = chain && ready(item) && out[chain.at].board === board;
    const before = base && base[id];
    let next = null;
    if (follows && chain.now && before && sameBox(before, chain.now)) {
      if (op.op === "update") next = { op, now: stroke };
      if (op.op === "remove") next = { op, now: null };
    } else if (follows && !chain.now && op.op === "restore") {
      next = { op: { op: "update", strokes: [stroke] }, now: stroke };
    }
    if (next) {
      const first = out[chain.at];
      const covers = [...(first.covers || []), first.cid, ...(item.covers || [])];
      out[chain.at] = { ...first, cid: item.cid, op: next.op, covers };
      chain.now = next.now;
      continue;
    }
    out.push(item);
    if (ids === null) open.clear();
    else for (const one of ids) open.delete(one);
    if (before && ready(item) && (op.op === "update" || op.op === "remove")) {
      open.set(id, { at: out.length - 1, now: op.op === "update" ? stroke : null });
    }
  }
  return out;
}
