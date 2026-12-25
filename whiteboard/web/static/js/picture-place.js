// 图片放在哪、拖到哪的计算（docs/backlog/035-paste-image.md）：归哪一页、新放的一张多大、拖动时和什么对齐、手指落在
// 哪个把手上、露在外面的那一圈怎么裁。只算数，不碰页面；界面在 picture-tool.js。
//
// 页是白板坐标的 {x, y, w, h}。笔记只有左右和顶上有边，h 是 Infinity；大白板没有页，是空的一组。

import { pictureBox } from "/inksync/pictures.js";
import { sheetAt } from "/inksync/underlay.js";

// 放进来最宽占页宽的多少
const WIDEST = 0.6;
// 页边距占页宽的多少，四边一样。讲义、试卷多在 8% 到 12% 之间
const MARGIN = 0.1;
// 离一条线这么近就吸过去（屏幕上的点数），手指粗一点
const SNAP_PX = { mouse: 6, pen: 6, touch: 8 };
// 把手：四个角和四边中点（屏幕上的点数）。手指粗，鼠标准
const REACH = { mouse: 10, pen: 16, touch: 26 };
// 框的哪一边比这还短，就只留四个角：四边中点和角挤在一起，分不清拖的是哪个
const BARS_FROM = 60;
// 同一个地方连着贴两张，后一张错开多少，不然看着像没贴上
const STEP_PX = 24;

const inside = (value, from, to) => (to < from ? (from + to) / 2 : Math.min(Math.max(value, from), to));
const middleOf = ({ x0, y0, x1, y1 }) => [(x0 + x1) / 2, (y0 + y1) / 2];

/** 一块白板的页：文档是各页，笔记是一张往下没有头的纸，大白板没有。 */
export function pagesOf({ layers, limits }) {
  const sheets = (layers || []).filter((layer) => layer.sheet);
  if (sheets.length) return sheets.map(({ x, y, width, height }) => ({ x, y, w: width, h: height || width }));
  if (!limits) return [];
  const { x0, y0, x1, y1 = Infinity } = limits;
  return [{ x: x0, y: y0, w: x1 - x0, h: y1 - y0 }];
}

/** (x, y) 算哪一页，页间空隙里的归最近的一页。没有页是 null。 */
export function pageAt(pages, y) {
  return pages.length ? pages[sheetAt(pages, y)] : null;
}

/** 挪动一张图，别的不变。 */
export function shifted(stroke, dx, dy) {
  const [x0, y0, a, x1, y1, b] = stroke.p;
  return { ...stroke, p: [x0 + dx, y0 + dy, a, x1 + dx, y1 + dy, b] };
}

/** 中心不能离开页面：出去了就挪回来。 */
export function keptOnPage(stroke, pages) {
  const [cx, cy] = middleOf(pictureBox(stroke));
  const page = pageAt(pages, cy);
  if (!page) return stroke;
  const dx = inside(cx, page.x, page.x + page.w) - cx;
  const dy = inside(cy, page.y, page.y + page.h) - cy;
  return dx || dy ? shifted(stroke, dx, dy) : stroke;
}

/**
 * 新放一张：``at`` 是想放的地方，``view`` 是看得见的那一块 {x0, y0, x1, y1}（都是白板坐标），``size`` 是图的 [宽, 高]。
 * 按原大小，宽不超过页宽的六成，高不超过一页（没有页时按看得见的那一块算）。整张放在页里，和已经有的一张正好重合
 * 就错开一点（``step``）。返回 newPicture 要的 {cx, cy, maxWidth}。
 */
export function landing({ at, size, pages, view, taken = [], step = 0 }) {
  const page = pageAt(pages, at[1]);
  const [w, h] = size;
  const across = page ? page.w : view.x1 - view.x0;
  const down = page && page.h < Infinity ? page.h : view.y1 - view.y0;
  const maxWidth = Math.min(across * WIDEST, (down * w) / h);
  const k = Math.min(1, maxWidth / w);
  const [cx, cy] = freeSpot({ at, size: [w * k, h * k], page, taken, step });
  return { cx, cy, maxWidth };
}

/** 宽高是 ``size`` 的一张图片放在 ``at``：整张在 ``page`` 里，中心和已有的 ``taken`` 重合时每次错开 ``step``。 */
export function freeSpot({ at, size: [w, h], page, taken = [], step = 0 }) {
  const place = ([x, y]) => {
    if (!page) return [x, y];
    return [inside(x, page.x + w / 2, page.x + page.w - w / 2), inside(y, page.y + h / 2, page.y + page.h - h / 2)];
  };
  let [cx, cy] = place(at);
  const crowded = () => taken.some((box) => {
    const [x, y] = middleOf(box);
    return Math.hypot(x - cx, y - cy) < step / 2;
  });
  // 先往右下，在页角上被页边挡住了就换个方向
  for (const [sx, sy] of [[step, step], [-step, -step], [step, -step], [-step, step]]) {
    for (let n = 0; step > 0 && n < 20 && crowded(); n++) [cx, cy] = place([cx + sx, cy + sy]);
  }
  return [cx, cy];
}

/** 指针不在页上时放在哪：看得见的那一页，看得见的部分的正中。没有页就是屏幕正中。 */
export function viewSpot(pages, view) {
  const [cx, cy] = middleOf(view);
  const page = pageAt(pages, cy);
  if (!page) return [cx, cy];
  const mid = (from, to, low, high) => (Math.max(from, low) + Math.min(to, high)) / 2;
  return [
    inside(mid(page.x, page.x + page.w, view.x0, view.x1), page.x, page.x + page.w),
    inside(mid(page.y, page.y + page.h, view.y0, view.y1), page.y, page.y + page.h),
  ];
}

export const stepAt = (scale) => STEP_PX / scale;

/**
 * 拖动时吸住：``box`` 是现在拖到的框，``others`` 是同一页上别的图片的框。左右方向和上下方向各找最近的一条：图的中间
 * 对页面中线，边对页边距，边对别的图片的边。返回要再挪多少，和吸住的线 {x} 或 {y}。
 */
export function snapped(box, page, others, { scale = 1, pointer = "mouse" } = {}) {
  const near = (SNAP_PX[pointer] || SNAP_PX.mouse) / scale;
  const [cx, cy] = middleOf(box);
  const axis = (from, middle, to, start, length, sides) => {
    const pairs = [];
    if (length > 0 && length < Infinity) pairs.push([middle, start + length / 2]);
    if (page) {
      const margin = page.w * MARGIN;
      pairs.push([from, start + margin]);
      if (length < Infinity) pairs.push([to, start + length - margin]);
    }
    for (const side of others.flatMap(sides)) pairs.push([from, side], [to, side]);
    let best = null;
    for (const [mine, line] of pairs) {
      const by = line - mine;
      if (Math.abs(by) <= near && (!best || Math.abs(by) < Math.abs(best.by))) best = { by, line };
    }
    return best;
  };
  const x = axis(box.x0, cx, box.x1, page ? page.x : 0, page ? page.w : 0, (one) => [one.x0, one.x1]);
  const y = axis(box.y0, cy, box.y1, page ? page.y : 0, page ? page.h : 0, (one) => [one.y0, one.y1]);
  return { dx: x ? x.by : 0, dy: y ? y.by : 0, lines: [...(x ? [{ x: x.line }] : []), ...(y ? [{ y: y.line }] : [])] };
}

/** 四边中点的把手 {x, y, upright}，左、上、右、下；框太小时没有（窗口坐标）。 */
export function barsOf({ x0, y0, x1, y1 }) {
  if (Math.min(x1 - x0, y1 - y0) < BARS_FROM) return [];
  const [cx, cy] = middleOf({ x0, y0, x1, y1 });
  return [
    { x: x0, y: cy, upright: true },
    { x: cx, y: y0, upright: false },
    { x: x1, y: cy, upright: true },
    { x: cx, y: y1, upright: false },
  ];
}

/**
 * 窗口坐标 (x, y) 落在哪：{corner: 0–3}（左上、右上、右下、左下，和 pictures.js 的 dragCorner 一样）、{side: 0–3}
 * （左、上、右、下）、{inside: true}，或者 null。图很小的时候中间留出三分之一给挪动，不然怎么按都是把手。
 */
export function handleAt(box, x, y, pointer = "mouse") {
  const { x0, y0, x1, y1 } = box;
  const within = x >= x0 && x <= x1 && y >= y0 && y <= y1;
  let reach = REACH[pointer] || REACH.mouse;
  if (within) reach = Math.min(reach, Math.min(x1 - x0, y1 - y0) / 3);
  const spots = [
    ...[[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map((at, corner) => ({ at, hit: { corner } })),
    ...barsOf(box).map((bar, side) => ({ at: [bar.x, bar.y], hit: { side } })),
  ];
  let best = null;
  for (const { at, hit } of spots) {
    const away = Math.hypot(x - at[0], y - at[1]);
    if (away <= reach) {
      reach = away;
      best = hit;
    }
  }
  return best || (within ? { inside: true } : null);
}

/**
 * 裁剪时拖一个把手：``box`` 是手势开始时的裁剪框，(dx, dy) 是手挪了多少。返回新的框，交给 pictures.js 的
 * cropPicture 收进图里。拖过对面那条边时停在对面。
 */
export function draggedCrop(box, { corner, side }, dx, dy) {
  const next = { ...box };
  if (side === 0 || corner === 0 || corner === 3) next.x0 = Math.min(box.x0 + dx, box.x1);
  if (side === 2 || corner === 1 || corner === 2) next.x1 = Math.max(box.x1 + dx, box.x0);
  if (side === 1 || corner === 0 || corner === 1) next.y0 = Math.min(box.y0 + dy, box.y1);
  if (side === 3 || corner === 2 || corner === 3) next.y1 = Math.max(box.y1 + dy, box.y0);
  return next;
}

/** 两个框重合的部分，不挨着是 null。 */
export function overlap(a, b) {
  const both = { x0: Math.max(a.x0, b.x0), y0: Math.max(a.y0, b.y0), x1: Math.min(a.x1, b.x1), y1: Math.min(a.y1, b.y1) };
  return both.x1 > both.x0 && both.y1 > both.y0 ? both : null;
}

export const pageBox = ({ x, y, w, h }) => ({ x0: x, y0: y, x1: x + w, y1: y + h });

/** 图片真正看得见的部分：伸出自己那一页的不画。整张都在外面是 null（中心离不开页，正常不会）。 */
export function visibleBox(stroke, pages) {
  const box = pictureBox(stroke);
  const page = pageAt(pages, (box.y0 + box.y1) / 2);
  return page ? overlap(box, pageBox(page)) : box;
}

/**
 * 淡淡的那一圈：``whole`` 里面、``shown`` 外面。写成 clip-path 的多边形，坐标是占 ``whole`` 的百分比；没有东西
 * 露在外面是空的。``hole`` 是看得见的部分，已经画在画布上。
 */
export function ringPath(whole, area, hole) {
  const outer = overlap(whole, area);
  if (!outer) return "";
  const inner = hole && overlap(outer, hole);
  const slack = 1e-3 * Math.max(whole.x1 - whole.x0, whole.y1 - whole.y0);
  const same = inner && ["x0", "y0", "x1", "y1"].every((key) => Math.abs(inner[key] - outer[key]) < slack);
  if (same) return "";
  const point = (x, y) =>
    `${(((x - whole.x0) / (whole.x1 - whole.x0)) * 100).toFixed(3)}% ${(((y - whole.y0) / (whole.y1 - whole.y0)) * 100).toFixed(3)}%`;
  const loop = ({ x0, y0, x1, y1 }) => [point(x0, y0), point(x1, y0), point(x1, y1), point(x0, y1), point(x0, y0)];
  return `polygon(evenodd, ${[...loop(outer), ...(inner ? [...loop(inner), point(outer.x0, outer.y0)] : [])].join(", ")})`;
}
