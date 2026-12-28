// iPad 不连 Mac 时的导出：没有 whiteboard/export.py，每一页画什么在这里算好，交给 App 画成 PDF 或者图片
// （ipad/Whiteboard/Exporting.swift，原件由内核的 kernel/src/pdf.rs 拼）。轮廓、换行都用页面自己的那一份，
// 所以和屏幕上一样。规矩和 export.py、inkpdf.py 相同：各种内容的先后、背景纹理、荧光笔的混色、橡皮擦掉的地方。
//
// 发给 App 的是一段字节：四个字节的长度（小端），那么长的 JSON（说明），后面全是 float32（小端）的坐标。
// JSON 里的路径写成 [从第几个数起, 几个数]：
//
//   {board, format: "pdf" | "png", pages: [{
//     paper: [宽, 高],                 // pt
//     at: [缩放, 左, 上], frame: [宽, 高],  // 页框放在纸上哪里；下面的坐标都从页框的左上角算起，y 向下
//     size: [宽, 高],                  // 像素，只有 PNG 有
//     back: 纸色 | null,
//     source: 原件的第几页 | null,
//     draw: [
//       {fill: 颜色, alpha, blend: 0 照常 | 1 取深 | 2 取浅, paths: [路径…], not: [路径…]},  // not 里面的不画，每条各剪一次
//       {text, bold, color, x, y, zoom, width},
//       {picture: src, missing: 没有图时的颜色, box: [左, 上, 右, 下], turn: [a, b, c, d], part: [左, 上, 宽, 高]},
//     ],
//     ink: [[半径, x, y, x, y, …]…],   // 笔迹走过哪里、文字和图片占哪里，拼的时候看碰到了哪些批注
//   }]}
//
// 路径是一串 [0, x, y]（挪到）、[1, x, y]（直线）、[2, cx, cy, x, y]（二次）、[3, …六个]（三次）、[4]（闭合）。

import { docOf } from "./boards.js";
import { contentSheet, pixelSize, placement, rawName } from "./export-pages.js";
import { boardPages, strokeBox } from "./own-pages.js";
import { zipped } from "./zip.js";
import { kindOf } from "/inksync/kinds.js";
import { layerBox } from "/inksync/layers.js";
import { MISSING, isPicture, placedPicture } from "/inksync/pictures.js";
import { backgroundOf } from "/inksync/renderer.js";
import { inkAlpha, inkBlend, strokeOutline, strokeSweep } from "/inksync/stroke.js";
import { isText, placedRuns, textBBox } from "/inksync/text.js";
import { sheetAt, splitUnder } from "/inksync/underlay.js";

const STEP = 40;
const PATTERN_COLOR = "#d7dbe6";
const PATTERN_LINE = 0.75;
const DOT_RADIUS = 1.2;
const MIN_STEP_PT = 10;
const MIN_STEP_PX = 8;
const MAX_DOTS = 40_000;
const WHITE = "#ffffff";
const BLENDS = { "source-over": 0, darken: 1, lighten: 2 };
// 看碰没碰到批注时，中心线上的点隔这么远（pt）取一个就够
const TRACE = 4;

/** 攒坐标的地方。 */
class Points {
  constructor() {
    this.data = new Float32Array(1 << 16);
    this.length = 0;
  }

  push(...values) {
    if (this.length + values.length > this.data.length) {
      const more = new Float32Array(this.data.length * 2);
      more.set(this.data);
      this.data = more;
    }
    this.data.set(values, this.length);
    this.length += values.length;
  }

  /** ``draw`` 画的这一条在哪里。 */
  path(draw) {
    const from = this.length;
    draw();
    return [from, this.length - from];
  }
}

/** 这一笔的轮廓，和 stroke.js 的 strokePaths 一样，坐标从 (ox, oy) 算起。 */
function inkPaths(points, stroke, ox, oy) {
  if (stroke.tool === "highlighter") {
    return strokeSweep(stroke).map((run) =>
      points.path(() => {
        for (const poly of run) {
          poly.forEach(([x, y], i) => points.push(i ? 1 : 0, x - ox, y - oy));
          points.push(4);
        }
      }),
    );
  }
  const outline = strokeOutline(stroke);
  if (outline.length < 4) return [];
  return [
    points.path(() => {
      points.push(0, outline[0][0] - ox, outline[0][1] - oy);
      for (let i = 1; i < outline.length - 1; i++) {
        const [a, b] = [outline[i], outline[i + 1]];
        points.push(2, a[0] - ox, a[1] - oy, (a[0] + b[0]) / 2 - ox, (a[1] + b[1]) / 2 - oy);
      }
      points.push(4);
    }),
  ];
}

// ------------------------------------------------------------ 橡皮擦掉的地方

const near = (px, py, ax, ay, bx, by) => {
  const [ux, uy] = [bx - ax, by - ay];
  const span = ux * ux + uy * uy;
  const t = span > 0 ? Math.max(0, Math.min(1, ((px - ax) * ux + (py - ay) * uy) / span)) : 0;
  return Math.hypot(px - ax - ux * t, py - ay - uy * t);
};

const side = (ax, ay, bx, by, px, py) => Math.sign((bx - ax) * (py - ay) - (by - ay) * (px - ax));

const crossing = ([ax, ay, bx, by], [cx, cy, dx, dy]) =>
  side(ax, ay, bx, by, cx, cy) * side(ax, ay, bx, by, dx, dy) < 0 && side(cx, cy, dx, dy, ax, ay) * side(cx, cy, dx, dy, bx, by) < 0;

const touching = ([ax, ay, bx, by, r], [cx, cy, dx, dy, s]) =>
  crossing([ax, ay, bx, by], [cx, cy, dx, dy]) ||
  Math.min(near(ax, ay, cx, cy, dx, dy), near(bx, by, cx, cy, dx, dy), near(cx, cy, ax, ay, bx, by), near(dx, dy, ax, ay, bx, by)) <= r + s;

/** 一条折线抽稀到最多偏 ``eps``。 */
function thinned(line, eps) {
  if (line.length < 3) return line;
  const [a, b] = [line[0], line[line.length - 1]];
  let far = 0;
  let most = eps;
  for (let i = 1; i < line.length - 1; i++) {
    const away = near(line[i][0], line[i][1], a[0], a[1], b[0], b[1]);
    if (away > most) [far, most] = [i, away];
  }
  if (!far) return [a, b];
  return [...thinned(line.slice(0, far + 1), eps).slice(0, -1), ...thinned(line.slice(far), eps)];
}

/**
 * 擦掉的地方分成几组，同一组里的互不重叠：剪的时候按 even-odd 算，叠着的地方会又变回来。每组各剪一次，
 * 剩下的就是哪一组都没擦到的（inkpdf.py 的 _disjoint_groups）。
 */
function erased(points, stroke, ox, oy) {
  const groups = [];
  for (const chain of stroke.m || []) {
    const r = chain[0];
    let line = [];
    for (let i = 1; i + 1 < chain.length; i += 2) line.push([chain[i], chain[i + 1]]);
    if (line.length === 1) line.push(line[0]);
    line = thinned(line, r / 6);
    for (let i = 0; i + 1 < line.length; i++) {
      const cap = [...line[i], ...line[i + 1], r];
      const group = groups.find((one) => one.every((other) => !touching(cap, other)));
      if (group) group.push(cap);
      else groups.push([cap]);
    }
  }
  return groups.map((group) =>
    points.path(() => {
      for (const [ax, ay, bx, by, r] of group) capsule(points, ax - ox, ay - oy, bx - ox, by - oy, r);
    }),
  );
}

function capsule(points, ax, ay, bx, by, r) {
  const a = Math.atan2(by - ay, bx - ax) + Math.PI / 2;
  points.push(0, ax + Math.cos(a) * r, ay + Math.sin(a) * r);
  points.push(1, bx + Math.cos(a) * r, by + Math.sin(a) * r);
  halfTurn(points, bx, by, r, a);
  points.push(1, ax - Math.cos(a) * r, ay - Math.sin(a) * r);
  halfTurn(points, ax, ay, r, a + Math.PI);
  points.push(4);
}

/** 从 ``from`` 往回转半圈，两条三次曲线。 */
function halfTurn(points, cx, cy, r, from) {
  const k = (4 / 3) * Math.tan(-Math.PI / 8);
  for (const a of [from, from - Math.PI / 2]) {
    const b = a - Math.PI / 2;
    const [ca, sa, cb, sb] = [Math.cos(a), Math.sin(a), Math.cos(b), Math.sin(b)];
    points.push(3, cx + r * (ca - k * sa), cy + r * (sa + k * ca), cx + r * (cb + k * sb), cy + r * (sb - k * cb), cx + r * cb, cy + r * sb);
  }
}

// ------------------------------------------------------------ 一页

/** 纸和背景纹理，和 export.py 的 _pattern_lines 一样：格子在纸上太密就合并。``pixels`` 是每 pt 几个像素，PDF 没有。 */
function background(points, page, scale, meta, pixels) {
  const { pattern, paper } = backgroundOf(meta);
  const { w, h } = page;
  let step = STEP;
  while (step * scale < MIN_STEP_PT || (pixels && step * scale * pixels < MIN_STEP_PX)) step *= 2;
  if (pattern === "dots") while ((w / step + 1) * (h / step + 1) > MAX_DOTS) step *= 2;
  const along = (from, length) => {
    const out = [];
    for (let k = Math.ceil(from / step); k * step <= from + length; k++) out.push(k * step - from);
    return out;
  };
  const bar = (x, y, wide, high) => {
    points.push(0, x, y, 1, x + wide, y, 1, x + wide, y + high, 1, x, y + high, 4);
  };
  const half = PATTERN_LINE / 2;
  const path = points.path(() => {
    if (pattern === "grid") for (const x of along(page.x, w)) bar(x - half, 0, PATTERN_LINE, h);
    if (pattern === "grid" || pattern === "lines") for (const y of along(page.y, h)) bar(0, y - half, w, PATTERN_LINE);
    if (pattern !== "dots") return;
    for (const y of along(page.y, h)) for (const x of along(page.x, w)) capsule(points, x, y, x, y, DOT_RADIUS);
  });
  return { paper: paper.toLowerCase(), marks: path[1] ? [{ fill: PATTERN_COLOR, alpha: 1, blend: 0, paths: [path], not: [] }] : [] };
}

const isDark = (paper) => {
  const channel = (at) => parseInt(paper.slice(at, at + 2), 16) || 0;
  return 0.299 * channel(1) + 0.587 * channel(3) + 0.114 * channel(5) < 128;
};

function drawnOn(points, page, strokes, dark) {
  const draw = [];
  const { x: ox, y: oy } = page;
  const [under, over] = splitUnder(strokes);
  for (const stroke of [...under, ...over]) {
    if (kindOf(stroke).unknown) continue;
    if (isPicture(stroke)) {
      const { x0, y0, x1, y1, turn, part } = placedPicture(stroke);
      draw.push({ picture: stroke.src, missing: MISSING, box: [x0 - ox, y0 - oy, x1 - ox, y1 - oy], turn, part });
    } else if (isText(stroke)) {
      for (const run of placedRuns(stroke)) draw.push({ ...run, x: run.x - ox, y: run.y - oy, color: stroke.color || "#1b1b1f" });
    } else {
      const paths = inkPaths(points, stroke, ox, oy);
      if (!paths.length) continue; // 荧光笔切碎以后，有的碎段两头一切什么都不剩
      const blend = BLENDS[inkBlend(stroke, dark)];
      draw.push({ fill: stroke.color, alpha: inkAlpha(stroke), blend, paths, not: erased(points, stroke, ox, oy) });
    }
  }
  return draw;
}

/** 这一点连同半个笔宽都擦掉了。 */
const rubbedOut = (stroke, x, y) =>
  (stroke.m || []).some((chain) => {
    const reach = chain[0] - stroke.w / 2;
    for (let i = 1; i + 1 < chain.length; i += 2) {
      const at = i + 3 < chain.length ? i + 2 : i;
      if (near(x, y, chain[i], chain[i + 1], chain[at], chain[at + 1]) <= reach) return true;
    }
    return false;
  });

/** 笔迹走过哪里：一笔一条中心线，文字和图片是一条对角线那么大的框。 */
function traces(strokes, ox, oy) {
  const out = [];
  for (const stroke of strokes) {
    if (kindOf(stroke).unknown) continue;
    if (isText(stroke) || isPicture(stroke)) {
      const { x0, y0, x1, y1 } = isText(stroke) ? textBBox(stroke) : placedPicture(stroke);
      out.push([0, x0 - ox, y0 - oy, x1 - ox, y0 - oy, x1 - ox, y1 - oy, x0 - ox, y1 - oy, x0 - ox, y0 - oy, x1 - ox, y1 - oy]);
      continue;
    }
    let line = [stroke.w / 2];
    const { p } = stroke;
    for (let i = 0; i + 1 < p.length; i += 3) {
      if (rubbedOut(stroke, p[i], p[i + 1])) {
        if (line.length > 1) out.push(line);
        line = [stroke.w / 2];
        continue;
      }
      const [x, y] = [p[i] - ox, p[i + 1] - oy];
      const last = i + 5 > p.length;
      if (line.length === 1 || last || Math.hypot(x - line[line.length - 2], y - line[line.length - 1]) >= TRACE) line.push(x, y);
    }
    if (line.length > 1) out.push(line);
  }
  return out.map((line) => line.map((value) => Math.round(value * 100) / 100));
}

/** 文档板：每一笔归哪一页，看它的中间在哪里（docs.group_by_page）。 */
function byPage(strokes, boxes) {
  const groups = boxes.map(() => []);
  for (const stroke of strokes) {
    const box = strokeBox(stroke);
    if (box) groups[sheetAt(boxes, (box[1] + box[3]) / 2)].push(stroke);
  }
  return groups;
}

/** 把选中的几页写成交给 App 的那段字节。``pages`` 是全部页框，``chosen`` 是其中哪几页。 */
export function drawing(state, { board, format, dpi, pages, chosen }) {
  const points = new Points();
  const doc = docOf(state.meta);
  const sources = doc && (Array.isArray(doc.src) && doc.src.length === doc.pages.length ? doc.src : doc.pages.map((_, i) => i));
  const boxes = doc ? state.layers.filter((layer) => layer.sheet).map((layer) => layerBox(layer)) : [];
  const groups = doc && byPage(state.strokes, boxes);
  const placed = doc ? null : state.strokes.map((stroke) => [strokeBox(stroke), stroke]).filter(([box]) => box);
  const drawn = chosen.map((index) => {
    const page = pages[index];
    const { scale, left, top } = placement(page);
    const strokes = doc
      ? groups[index]
      : placed.filter(([b]) => b[0] < page.x + page.w && page.x < b[2] && b[1] < page.y + page.h && page.y < b[3]).map(([, stroke]) => stroke);
    const out = { paper: page.paper, at: [scale, left, top], frame: [page.w, page.h], source: doc ? sources[index] : null, back: null };
    if (format === "png") out.size = pixelSize(page, dpi);
    if (out.source !== null) return { ...out, draw: drawnOn(points, page, strokes, false), ink: traces(strokes, page.x, page.y) };
    const { paper, marks } = background(points, page, scale, state.meta, format === "png" ? dpi / 72 : 0);
    // 荧光笔要和纸色混，白纸也得画出来
    if (format === "png" || paper !== WHITE || strokes.some((stroke) => stroke.tool === "highlighter")) out.back = paper;
    return { ...out, draw: [...marks, ...drawnOn(points, page, strokes, isDark(paper))], ink: [] };
  });
  const about = new TextEncoder().encode(JSON.stringify({ board, format, pages: drawn }));
  const coordinates = points.data.subarray(0, points.length);
  const body = new Uint8Array(4 + about.length + coordinates.byteLength);
  new DataView(body.buffer).setUint32(0, about.length, true);
  body.set(about, 4);
  body.set(new Uint8Array(coordinates.buffer, 0, coordinates.byteLength), 4 + about.length);
  return body;
}

// ------------------------------------------------------------ 导出

/** 导出文件的主名：文档板是「原件名-批注」，别的是白板名。 */
export function baseName(meta) {
  const doc = docOf(meta);
  if (!doc) return rawName(meta && meta.name).slice(0, -".wbz".length);
  const file = (doc.name || "document").split("/").pop().replace(/(.)\.[^.]*$/, "$1");
  return `${file || "document"}-批注`;
}

/**
 * 照对话框给的请求体（export-pages.js 的 exportRequest）导出，返回 ``{name, blob}``。
 * PNG 一页画一次：几十页一起放在内存里太大。
 */
export async function ownExport(state, board, body) {
  const { pages: auto, whole } = boardPages(state, body.paper);
  const withPaper = (frame) => (frame.paper ? frame : { ...frame, ...contentSheet(frame.w, frame.h) });
  const pages = body.frames === "whole" ? [whole] : Array.isArray(body.frames) ? body.frames.map(withPaper) : auto;
  const chosen = body.select || pages.map((_, index) => index);
  const base = baseName(state.meta);
  const draw = async (format, indexes) => {
    const response = await fetch(`/api/export/${encodeURIComponent(board)}/drawn`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: drawing(state, { board, format, dpi: body.dpi, pages, chosen: indexes }),
    });
    if (!response.ok) throw Object.assign(new Error((await response.text()) || String(response.status)), { status: response.status });
    return response.blob();
  };
  if (body.format === "pdf") return { name: `${base}.pdf`, blob: await draw("pdf", chosen) };
  const digits = Math.max(2, String(pages.length).length);
  const nameOf = (index) => `${base}-${String(index + 1).padStart(digits, "0")}.png`;
  if (body.format === "png") {
    return { name: pages.length === 1 ? `${base}.png` : nameOf(chosen[0]), blob: await draw("png", chosen) };
  }
  const files = [];
  for (const index of chosen) files.push({ name: nameOf(index), blob: await draw("png", [index]) });
  return { name: `${base}.zip`, blob: await zipped(files) };
}
