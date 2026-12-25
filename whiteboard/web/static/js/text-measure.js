// 文字框的字排成哪几行：text-tool.js 和它的两种编辑器（text-editor.js、text-lines.js）共用，结果和画布上的一样。

import { measureAuto, measureBreaks, textLines } from "/inksync/text.js";

export function stripCache(stroke) {
  const out = {};
  for (const [key, value] of Object.entries(stroke)) if (!key.startsWith("_")) out[key] = value;
  return out;
}

/**
 * 量好再存：定宽的框量换行位置；自动宽度的字量宽高，框正好包住字。
 */
export function withBreaks(stroke) {
  const next = stripCache(stroke);
  delete next.br;
  if (next.aw) {
    const size = measureAuto(next);
    if (size) next.p = [next.p[0], next.p[1], 0, next.p[0] + size.width, next.p[1] + size.height, 0];
    return next;
  }
  const breaks = measureBreaks(next);
  if (breaks.length) next.br = breaks;
  return next;
}

/** 第 ``at`` 个字在 ``rows`` 的第几行。 */
export function rowOf(rows, at) {
  return rows.filter(({ start }) => start <= at).length - 1;
}

let measured = { key: "", lines: [] };

/** 排成的每一行 ``{ start, end }``。按一次键要问好几遍，字多的时候量一遍要十几毫秒，所以记着上一次的。 */
export function linesOf(stroke) {
  const key = JSON.stringify([stroke.x, stroke.b, stroke.fs, stroke.aw, stroke.p[3] - stroke.p[0]]);
  if (measured.key !== key) measured = { key, lines: textLines(withBreaks(stroke)) };
  return measured.lines;
}

/** 每一段（回车分开的）排成几行。 */
export function rowsEach(stroke) {
  const rows = [0];
  for (const { start } of linesOf(stroke)) {
    if (start && stroke.x[start - 1] === "\n") rows.push(0);
    rows[rows.length - 1] += 1;
  }
  return rows;
}
