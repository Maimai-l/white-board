// 导出时怎么分页，在页面里算：iPad 自己的白板库导出时用，那里没有 Mac。
//
// 和 whiteboard/pagination.py 是同一套规则，为什么这样分写在那边；改一边要改另一边，两边对着
// tests/fixtures/pages.json 测（tests/js/own-pages.test.mjs、tests/test_pagination.py）。

import { kindOf } from "/inksync/kinds.js";
import { layerBox } from "/inksync/layers.js";
import { docOf } from "./boards.js";
import { MARGIN, PAPERS, contentSheet } from "./export-pages.js";

const NOTE_WIDTH = 1000;
const NOTE_CUT_SEARCH = 0.25;
const FLOW_PAD = 12;
const FLOW_CUT_SEARCH = 0.4;
const MAX_PAGES = 10_000;
const MAX_COORD = 1e15;
const EPS = 1e-6;

const round = (value, digits) => Math.round(value * 10 ** digits) / 10 ** digits;
const atMost = (list, pick, start) => list.reduce((most, one) => Math.max(most, pick(one)), start);
const atLeast = (list, pick, start) => list.reduce((least, one) => Math.min(least, pick(one)), start);

/** 一笔占的地方 [左, 上, 右, 下]：中心线往外放半个笔宽。没有点的是 null。 */
export function strokeBox(stroke) {
  const flat = stroke.p || [];
  if (flat.length < 3) return null;
  const r = kindOf(stroke).unknown ? 0 : Math.max(0.3, (stroke.w ?? 3) / 2);
  const box = [Infinity, Infinity, -Infinity, -Infinity];
  for (let i = 0; i + 1 < flat.length; i += 3) {
    box[0] = Math.min(box[0], flat[i] - r);
    box[1] = Math.min(box[1], flat[i + 1] - r);
    box[2] = Math.max(box[2], flat[i] + r);
    box[3] = Math.max(box[3], flat[i + 1] + r);
  }
  return box.map((value) => Math.max(-MAX_COORD, Math.min(MAX_COORD, value)));
}

function pageOf(x, y, w, h, { paper: [pw, ph], margin }) {
  const page = { x: round(x, 3), y: round(y, 3), w: round(w, 3), h: round(h, 3), paper: [round(pw, 2), round(ph, 2)] };
  if (margin !== undefined) page.margin = round(margin, 3);
  return page;
}

const contentArea = ([w, h]) => [Math.max(1, w - 2 * MARGIN), Math.max(1, h - 2 * MARGIN)];

function blankPage(sheet = PAPERS.a4) {
  const [w, h] = contentArea(sheet);
  return pageOf(-w / 2, -h / 2, w, h, { paper: sheet });
}

/** 上下之间没有笔迹的空白 [从, 到]，最后一段到无穷远。 */
function freeGaps(boxes) {
  const spans = boxes.map((box) => [box[1], box[3]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (!spans.length) return [];
  const gaps = [];
  let end = spans[0][1];
  for (const [start, stop] of spans.slice(1)) {
    if (start > end) gaps.push([end, start]);
    end = Math.max(end, stop);
  }
  gaps.push([end, Infinity]);
  return gaps;
}

function cutBetween(gaps, lowest, end) {
  let best = null;
  for (const [start, stop] of gaps) {
    const lo = Math.max(start, lowest);
    const hi = Math.min(stop, end);
    if (hi < lo || start >= end) continue;
    const at = stop === Infinity ? hi : Math.max(lo, Math.min(hi, (start + stop) / 2));
    best = best === null ? at : Math.max(best, at);
  }
  return best;
}

/** 一页在哪里切，没有地方可切是 null。 */
function cutAt(boxes, gaps, lowest, end) {
  const best = cutBetween(gaps, lowest, end);
  if (best !== null) return best;
  // 整段都被贯穿的东西（边线、大括号）占着，它反正要切开：看别的东西之间有没有空白
  const others = boxes.filter((b) => b[3] > lowest && b[1] < end && !(b[1] < lowest && b[3] > end));
  if (!others.length) return null;
  return cutBetween([[lowest, atLeast(others, (b) => b[1], Infinity)], ...freeGaps(others)], lowest, end);
}

/** 笔记：宽是固定的，往下切。 */
function columnPages(width, boxes, sheet) {
  const [aw, ah] = contentArea(sheet);
  const full = (width * ah) / aw;
  const bottom = boxes.length ? atMost(boxes, (box) => box[3], -Infinity) : 0;
  const gaps = freeGaps(boxes);
  const pages = [];
  let y = atLeast(boxes, (box) => box[1], 0);
  for (;;) {
    const end = y + full;
    if (!(end < bottom - EPS)) return [...pages, pageOf(0, y, width, full, { paper: sheet })];
    if (pages.length === MAX_PAGES - 1 || !(end > y)) return [...pages, pageOf(0, y, width, bottom - y, { paper: sheet })];
    const best = cutAt(boxes, gaps, y + full * (1 - NOTE_CUT_SEARCH), end);
    const cut = best !== null && best > y + EPS ? best : end;
    pages.push(pageOf(0, y, width, cut - y, { paper: sheet }));
    y = cut;
  }
}

function inkRange(boxes, top, bottom) {
  const within = boxes.filter((box) => box[3] > top && box[1] < bottom);
  if (!within.length) return null;
  return [atLeast(within, (box) => box[0], Infinity), atMost(within, (box) => box[2], -Infinity)];
}

/** 大白板：整块当成一列从上往下读，每页的宽跟着那一段的笔迹。``paper`` 是 null 时纸张跟随内容。 */
function flowPages(boxes, paper) {
  const sheet = paper || PAPERS.a4;
  const [aw, ah] = contentArea(sheet);
  const ratio = ah / aw;
  if (!boxes.length) return [blankPage(sheet)];
  const bottom = atMost(boxes, (box) => box[3], -Infinity);
  const gaps = freeGaps(boxes);
  const pages = [];
  let y = atLeast(boxes, (box) => box[1], Infinity) - FLOW_PAD;
  while (y < bottom) {
    let width = aw;
    for (let i = 0; i < 8; i++) {
      const span = inkRange(boxes, y, y + width * ratio);
      const grown = span ? Math.max(aw, span[1] - span[0] + 2 * FLOW_PAD) : aw;
      if (Math.abs(grown - width) < 0.5) break;
      width = grown;
    }
    const end = y + width * ratio;
    let cut;
    if (end + FLOW_PAD >= bottom || pages.length === MAX_PAGES - 1) cut = bottom + FLOW_PAD;
    else {
      const best = cutAt(boxes, gaps, y + width * ratio * (1 - FLOW_CUT_SEARCH), end);
      cut = best !== null && best > y + EPS ? best : end;
    }
    const [left, right] = inkRange(boxes, y, cut) || [0, 0];
    const w = Math.max(width, right - left + 2 * FLOW_PAD);
    const x = (left + right) / 2 - w / 2;
    const h = cut - y;
    pages.push(paper ? pageOf(x, y, w, h, { paper: sheet }) : pageOf(x, y, w, h, contentSheet(w, h)));
    const rest = boxes.filter((box) => box[3] > cut);
    const after = rest.length ? Math.max(cut, atLeast(rest, (box) => box[1], Infinity) - FLOW_PAD) : bottom;
    if (!(after > y)) break;
    y = after;
  }
  return pages;
}

const noteWidth = (meta) => {
  const canvas = meta && meta.canvas;
  return canvas && ["column", "fixed"].includes(canvas.mode) ? canvas.width || NOTE_WIDTH : 0;
};

/** 自动分页，和 ``GET /api/export/{board}/pages`` 一样：``{pages, whole}``。``state`` 是打开着的白板。 */
export function boardPages(state, paperName) {
  const { meta, layers, strokes } = state;
  if (docOf(meta)) {
    const boxes = layers.filter((layer) => layer.sheet).map((layer) => layerBox(layer));
    return { pages: boxes.map(({ x, y, w, h }) => pageOf(x, y, w, h, { paper: [w, h], margin: 0 })), whole: null };
  }
  const paper = paperName === "content" ? null : PAPERS[paperName];
  const boxes = strokes.map(strokeBox).filter(Boolean);
  const width = noteWidth(meta);
  let pages;
  if (!width) pages = flowPages(boxes, paper);
  else if (paper) pages = columnPages(width, boxes, paper);
  else {
    // 纸张跟随内容：页框照 A4 的形状切，纸换成页框加留白
    pages = columnPages(width, boxes, PAPERS.a4).map(({ x, y, w, h }) => pageOf(x, y, w, h, contentSheet(w, h)));
  }
  return { pages, whole: wholePage(boxes, width) };
}

/** 整块白板一页：框住全部笔迹，纸是页框加留白。 */
function wholePage(boxes, noteWide) {
  if (!boxes.length) return blankPage();
  let x0 = atLeast(boxes, (box) => box[0], Infinity);
  let x1 = atMost(boxes, (box) => box[2], -Infinity);
  if (noteWide) [x0, x1] = [Math.min(0, x0), Math.max(noteWide, x1)];
  const [x, y] = [Math.floor(x0), Math.floor(atLeast(boxes, (box) => box[1], Infinity))];
  const w = Math.max(1, Math.ceil(x1) - x);
  const h = Math.max(1, Math.ceil(atMost(boxes, (box) => box[3], -Infinity)) - y);
  return pageOf(x, y, w, h, contentSheet(w, h));
}
