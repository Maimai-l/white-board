// 分组的规则（docs/backlog/035-paste-image.md「分组和锁定」）：写在图片上的一笔进不进组，整组怎么算。只算数，不碰页面；
// 界面在 groups.js。
//
// 一样东西的 grp 是它那一组的编号，一样的就是一组；只剩一个成员的不算组。lock 是 1 就是锁定。

// 一笔有这么多落在图片上才算写在图上
const ON_IT = 0.5;
// 连着写：隔不到这么久
const RUN_MS = 1000;
// 挨在一起：离得不到这么远（屏幕上的点数）
const RUN_GAP_PX = 32;
// 连着写的几笔加起来比一个字还大，就各算各的：圈了图又在旁边写一句，圈照样进组
const RUN_SIZE_PX = 120;
// 沿着一笔均匀取多少个点
const SAMPLES = 48;

/** 沿着一笔均匀取点 [[x, y], …]。采样点在慢的地方挤成一堆，直接数它们会偏。 */
export function samples({ p }) {
  const at = (i) => [p[i * 3], p[i * 3 + 1]];
  const count = Math.floor(p.length / 3);
  const far = [0];
  for (let i = 1; i < count; i += 1) far.push(far[i - 1] + Math.hypot(at(i)[0] - at(i - 1)[0], at(i)[1] - at(i - 1)[1]));
  const length = far[count - 1];
  if (!length) return count ? [at(0)] : [];
  const out = [];
  for (let n = 0, i = 0; n < SAMPLES; n += 1) {
    const goal = (length * (n + 0.5)) / SAMPLES;
    while (far[i + 1] < goal) i += 1;
    const t = (goal - far[i]) / (far[i + 1] - far[i]);
    out.push([at(i)[0] + (at(i + 1)[0] - at(i)[0]) * t, at(i)[1] + (at(i + 1)[1] - at(i)[1]) * t]);
  }
  return out;
}

/** 点 (x, y) 上最上面的一张。``pictures`` 是 [{ id, n, box }]，box 是看得见的部分。没有是 null。 */
export function topmost(pictures, x, y) {
  let best = null;
  for (const one of pictures) {
    const { x0, y0, x1, y1 } = one.box;
    if (x >= x0 && x <= x1 && y >= y0 && y <= y1 && (!best || one.n > best.n)) best = one;
  }
  return best && best.id;
}

/** 这一笔写在哪张图片上：有一半以上落在上面的那张，没有是 null。 */
export function homeOf(stroke, pictures) {
  const points = samples(stroke);
  const hits = new Map();
  for (const [x, y] of points) {
    const id = topmost(pictures, x, y);
    if (id) hits.set(id, (hits.get(id) || 0) + 1);
  }
  for (const [id, count] of hits) if (count >= points.length * ON_IT) return id;
  return null;
}

const joined = (a, b) => ({ x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) });
const size = (box) => Math.max(box.x1 - box.x0, box.y1 - box.y0);
const apart = (a, b) => Math.max(a.x0 - b.x1, b.x0 - a.x1, a.y0 - b.y1, b.y0 - a.y1, 0);

/**
 * 连着写的几笔（一个字）放在一起判。``run`` 是上一笔之后的样子（没有是 null），``ink`` 是这一笔
 * { id, home, box, from, to }（开始、结束的时间）。返回新的 { inks, box, to, home }：home 是它们都算写在哪张图片上，
 * 半数以上才算，对半时不算。
 */
export function runOn(run, ink, scale) {
  const box = run && joined(run.box, ink.box);
  const same = run && ink.from - run.to < RUN_MS && apart(run.box, ink.box) * scale < RUN_GAP_PX && size(box) * scale < RUN_SIZE_PX;
  const inks = same ? [...run.inks, ink] : [ink];
  const count = new Map();
  for (const { home } of inks) count.set(home, (count.get(home) || 0) + 1);
  const most = [...count].find(([home, n]) => home && n > inks.length / 2);
  return { inks, box: same ? box : ink.box, to: ink.to, home: most ? most[0] : null };
}

/** 和 ``stroke`` 一组的都有谁（连它自己），按层叠顺序。不在组里、组里只剩它时只有它自己。 */
export function membersOf(strokes, stroke) {
  return stroke.grp ? strokes.filter((one) => one.grp === stroke.grp) : [stroke];
}

/** 选中的这些现在能做什么："group" 分组，"ungroup" 取消分组，"" 都不行。 */
export function groupingOf(chosen) {
  if (chosen.length < 2) return "";
  const { grp } = chosen[0];
  return grp && chosen.every((one) => one.grp === grp) ? "ungroup" : "group";
}

/** 把选中的分成一组 ``id``：谁本来在别的组里，那一组整个并进来（只有一层）。 */
export function groupTags(strokes, chosen, id) {
  const ids = new Set(chosen.map((one) => one.id));
  const old = new Set(chosen.map((one) => one.grp).filter(Boolean));
  return strokes.filter((one) => ids.has(one.id) || old.has(one.grp)).map((one) => ({ id: one.id, grp: id }));
}

/** 复制、粘贴出来的 ``strokes`` 自成新的组（编号由 ``makeId`` 给），也不锁着。直接改在上面。 */
export function regrouped(strokes, makeId) {
  const count = new Map();
  for (const { grp } of strokes) if (grp) count.set(grp, (count.get(grp) || 0) + 1);
  const fresh = new Map([...count].filter(([, n]) => n > 1).map(([grp]) => [grp, makeId()]));
  for (const stroke of strokes) {
    if (fresh.has(stroke.grp)) stroke.grp = fresh.get(stroke.grp);
    else delete stroke.grp;
    delete stroke.lock;
  }
  return strokes;
}
