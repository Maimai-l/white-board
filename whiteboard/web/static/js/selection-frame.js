// 选中的样子（docs/backlog/042-shared-icons.md 第 3 步）：蓝色实线框加圆点，选中的东西各描一层淡蓝。Mac 和触摸设备
// 相同，只有圆点大小不同。粘贴的图片（035）用同一个，所以框在哪里、有哪几个圆点、描哪几样都由调用的人给。
//
// 描的那一层自己是一个图层：拖动、平移、缩放时只用 CSS 挪它，一笔都不重画，停下来再按新的位置画清楚。
// 几百笔重画一次要十几毫秒，每一帧都画的话拖动会卡（和画布的 followView 是同一个办法）。

import { kindOf } from "/inksync/kinds.js";
import { maskCovers, strokeBBox, strokeSweep } from "/inksync/stroke.js";
import { el } from "/inksync/util.js";

const SVG = "http://www.w3.org/2000/svg";
// 圆点画多大（半径）
const DOT_R = { desk: 5, touch: 7 };
// 四边中点的把手：长、粗（两头是圆的）
const BAR = { desk: [18, 6], touch: [27, 9] };
// 圆点的命中半径：手指粗，鼠标准
const DOT_HIT = { mouse: 10, pen: 16, touch: 26 };
// 框离里面的东西多远
export const FRAME_PAD = 10.5;
// 框最小多大：只选了一个点、一条横线时，圆点不叠在一起，中间还按得住
const FRAME_MIN = { desk: 28, touch: 48 };
// 描的边比笔迹宽多少（两边加起来）
const HALO_PX = 6;
// 停下来多久按新的位置重画描边（毫秒）
const SETTLE_MS = 120;

export function svgNode(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  return node;
}

/** 笔迹的中心线（世界坐标的 SVG 路径），擦掉的地方断开。 */
export function centreLine(stroke) {
  const p = stroke.p;
  let d = "";
  let open = false;
  for (let i = 0; i + 2 < p.length; i += 3) {
    if (stroke.m && stroke.m.length && maskCovers(stroke, p[i], p[i + 1])) {
      open = false;
      continue;
    }
    const at = `${p[i].toFixed(2)} ${p[i + 1].toFixed(2)}`;
    // 只有一个点的一笔（点了一下）：画一段零长的线，圆头就是一个圆点
    d += open ? `L${at}` : `M${at}L${at}`;
    open = true;
  }
  return d;
}

const at = ([x, y]) => `${x.toFixed(2)} ${y.toFixed(2)}`;

/** 荧光笔扫过的那一片（世界坐标的 SVG 路径）。 */
function nibArea(stroke) {
  return strokeSweep(stroke).flat().map((poly) => `M${poly.map(at).join("L")}Z`).join("");
}

function boxLine({ x0, y0, x1, y1 }) {
  return `M${x0} ${y0}H${x1}V${y1}H${x0}Z`;
}

/** 四个角（窗口坐标），左上、右上、左下、右下：第 n 个的对角是第 3 - n 个。 */
export function cornersOf({ x0, y0, x1, y1 }) {
  return [
    [x0, y0],
    [x1, y0],
    [x0, y1],
    [x1, y1],
  ];
}

/** 笔迹的框：往外留一点，太小的撑到最小的尺寸。图片的框就是它自己的边，不用这个。 */
export function roomyBox({ x0, y0, x1, y1 }, desk) {
  const least = desk ? FRAME_MIN.desk : FRAME_MIN.touch;
  const padX = Math.max(FRAME_PAD, (least - (x1 - x0)) / 2);
  const padY = Math.max(FRAME_PAD, (least - (y1 - y0)) / 2);
  return { x0: x0 - padX, y0: y0 - padY, x1: x1 + padX, y1: y1 + padY };
}

/** 窗口坐标 (x, y) 落在哪：第几个圆点、框里（"inside"），或者 null。 */
export function hitFrame(box, dots, x, y, pointerType) {
  let best = null;
  let nearest = DOT_HIT[pointerType] || DOT_HIT.pen;
  dots.forEach(([dx, dy], index) => {
    const distance = Math.hypot(x - dx, y - dy);
    if (distance <= nearest) {
      best = index;
      nearest = distance;
    }
  });
  if (best !== null) return best;
  return x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1 ? "inside" : null;
}

export class SelectionFrame {
  /** ``layer``：盖满窗口、不接输入的一层；``desk``：Mac 的样子（圆点小一点）。 */
  constructor(layer, desk) {
    this.dotR = desk ? DOT_R.desk : DOT_R.touch;
    this.barSize = desk ? BAR.desk : BAR.touch;
    this.marks = svgNode("g");
    const marks = svgNode("svg");
    marks.append(this.marks);
    this.halo = el("div", { class: "selection-halo", "aria-hidden": "true", hidden: "" });
    this.halo.append(marks);
    this.box = svgNode("rect", { class: "selection-box" });
    this.dots = svgNode("g");
    this.bars = svgNode("g");
    this.frame = svgNode("svg", { class: "selection-frame", "aria-hidden": "true" });
    this.frame.append(this.box, this.bars, this.dots);
    layer.append(this.halo);
    this.drawn = null; // 描边是按哪个位置画的 {x, y, scale}
    this.view = null; // 现在该在哪个位置
    this.timer = 0;
  }

  /**
   * 框和圆点（窗口坐标）。``dots`` 是每个圆点的中心，不给就是四个角；``bars`` 是四边中点的把手（只有图片有），
   * 每个是 {x, y, upright}，upright 是竖着的。
   */
  show(box, dots = cornersOf(box), bars = []) {
    if (!this.frame.isConnected) this.halo.after(this.frame);
    for (const [key, value] of [["x", box.x0], ["y", box.y0], ["width", box.x1 - box.x0], ["height", box.y1 - box.y0]]) {
      this.box.setAttribute(key, value.toFixed(1));
    }
    while (this.dots.childElementCount > dots.length) this.dots.lastChild.remove();
    while (this.dots.childElementCount < dots.length) this.dots.append(svgNode("circle", { class: "selection-dot", r: this.dotR }));
    dots.forEach(([x, y], index) => {
      this.dots.children[index].setAttribute("cx", x.toFixed(1));
      this.dots.children[index].setAttribute("cy", y.toFixed(1));
    });
    while (this.bars.childElementCount > bars.length) this.bars.lastChild.remove();
    while (this.bars.childElementCount < bars.length) this.bars.append(svgNode("rect", { class: "selection-dot selection-side", rx: this.barSize[1] / 2 }));
    bars.forEach(({ x, y, upright }, index) => {
      const [w, h] = upright ? [this.barSize[1], this.barSize[0]] : this.barSize;
      for (const [key, value] of [["x", x - w / 2], ["y", y - h / 2], ["width", w], ["height", h]]) {
        this.bars.children[index].setAttribute(key, value.toFixed(1));
      }
    });
  }

  hide() {
    if (this.halo.hidden && !this.frame.isConnected) return;
    this.frame.remove();
    this.mark([]);
  }

  /**
   * 描哪几样（白板坐标的笔画），画在哪里由 moveTo 说。笔迹沿着中心线描；荧光笔是扁笔尖，横竖不一样粗、两头是平的，
   * 描它的轮廓；文字框这样按外框算的描外框。
   */
  mark(strokes) {
    clearTimeout(this.timer);
    this.drawn = null;
    this.halo.hidden = !strokes.length;
    const lines = new Map(); // 一样宽的接成一条路径
    let areas = "";
    for (const stroke of strokes) {
      if (stroke.tool === "highlighter" && !(stroke.m && stroke.m.length)) {
        areas += nibArea(stroke);
        continue;
      }
      const traced = kindOf(stroke).traced;
      const width = traced ? stroke.w || 3 : 0;
      lines.set(width, (lines.get(width) || "") + (traced ? centreLine(stroke) : boxLine(strokeBBox(stroke))));
    }
    this.widths = [0, ...lines.keys()];
    this.marks.replaceChildren(svgNode("path", { class: "area", d: areas }), ...[...lines.values()].map((d) => svgNode("path", { d })));
  }

  /**
   * 描的东西现在在屏幕上哪里：窗口坐标 = 白板坐标 × scale + (x, y)。第一次画出来，之后先整层挪过去，停下来再
   * 画清楚；放大缩小超过一倍就当场重画，不然糊得看得出来。
   */
  moveTo(view) {
    if (this.halo.hidden) return;
    this.view = view;
    const { drawn } = this;
    const k = drawn ? view.scale / drawn.scale : 0;
    if (k < 0.5 || k > 2) {
      this.draw();
      return;
    }
    const x = view.x - drawn.x * k;
    const y = view.y - drawn.y * k;
    if (this.moved === `${x} ${y} ${k}`) return;
    this.moved = `${x} ${y} ${k}`;
    this.halo.style.transform = `translate(${x}px, ${y}px) scale(${k})`;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.settle(this.moved), SETTLE_MS);
  }

  /** 一帧比 SETTLE_MS 还久的时候，时间到了不等于停了：再过两帧位置没变才算，不然越卡越要重画。 */
  settle(at) {
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (this.drawn && this.moved === at) this.draw();
      })
    );
  }

  draw() {
    clearTimeout(this.timer);
    const { x, y, scale } = (this.drawn = this.view);
    this.moved = "0 0 1";
    this.halo.style.transform = "";
    this.marks.setAttribute("transform", `translate(${x} ${y}) scale(${scale})`);
    // 线宽是白板坐标里的：换算一下，描出来的边在屏幕上总是一样宽
    this.widths.forEach((width, index) => this.marks.children[index].setAttribute("stroke-width", width + HALO_PX / scale));
  }
}
