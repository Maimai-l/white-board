// 正式操作（docs/protocol.md「操作」）里和网络、界面都无关的部分。

// 一条操作最多带这么多笔、这么多个编号。1.3 和更早的服务端一条只收前 2000 笔、前 5000 个编号，
// 多出来的不声不响地丢掉（docs/backlog/033 的 A3）
const MAX_STROKES = 1000;
const MAX_IDS = 2000;
// 服务端一条消息最多 8 MB，超过就断开连接。大小按坐标的个数估计，每个最多 20 个字符
const MAX_BYTES = 4_000_000;
const NUMBER_BYTES = 20;

const LISTS = { add: "strokes", restore: "strokes", update: "strokes", mask: "masks", remove: "ids" };

function bytesOf(item) {
  if (typeof item === "string") return 0;
  let numbers = item.p ? item.p.length : 0;
  for (const chain of item.m || []) numbers += chain.length;
  return 200 + numbers * NUMBER_BYTES + (item.x ? item.x.length * 6 : 0);
}

/**
 * 一步动了很多笔（清空后撤销、挪一大片、粘贴、删除）时切成几条，按顺序发，合起来和原来的一条一样。
 * 只管怎么发：撤销记录里仍是一步。
 */
export function splitOp(op) {
  const key = LISTS[op.op];
  const items = key ? op[key] : null;
  if (!Array.isArray(items)) return [op];
  const most = key === "ids" ? MAX_IDS : MAX_STROKES;
  const parts = [];
  let part = [];
  let bytes = 0;
  for (const item of items) {
    const size = bytesOf(item);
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
