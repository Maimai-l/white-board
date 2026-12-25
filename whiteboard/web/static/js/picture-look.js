// 挪、裁图片时画在白板上面的东西（docs/backlog/035-paste-image.md）：对齐的线、裁剪框，和露在外面的淡淡一圈。
// 都是窗口坐标，盖满窗口、不接输入；选中的框和操作条是共用的 selection-frame.js、selection-bar.js。

import { drawPicture } from "/inksync/pictures.js";
import { el } from "/inksync/util.js";
import { ringPath } from "./picture-place.js";
import { svgNode } from "./selection-frame.js";

// 裁剪框四角的一折、四边的一杠有多长、多粗，外面那圈白边多粗（屏幕上的点数）
const HOLD = { desk: { long: 16, thick: 3, edge: 6 }, touch: { long: 22, thick: 4, edge: 7 } };
// 淡影最多多少像素：只是看个大概，几千万像素的图不整张画一遍
const SHADE_PIXELS = 1_500_000;

const line = (points) => points.map(([x, y], at) => `${at ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`).join("");

export class PictureLook {
  /** ``layer``：盖满窗口的一层；``desk``：Mac 的样子。 */
  constructor(layer, desk) {
    this.layer = layer;
    this.size = desk ? HOLD.desk : HOLD.touch;
    this.shade = null; // {canvas, w, h}：整张图的淡影，手势开始时画一次，之后只挪
    this.guides = svgNode("path", { class: "picture-guides" });
    this.thirds = svgNode("path", { class: "crop-thirds" });
    this.border = svgNode("rect", { class: "crop-border" });
    this.holds = ["crop-hold-edge", "crop-hold"].map((name) => svgNode("path", { class: name }));
    this.holds[0].setAttribute("stroke-width", this.size.edge);
    this.holds[1].setAttribute("stroke-width", this.size.thick);
    this.crop = svgNode("g", { class: "crop-frame" });
    this.crop.append(this.border, this.thirds, ...this.holds);
    this.svg = svgNode("svg", { class: "picture-svg", "aria-hidden": "true" });
    this.svg.append(this.guides);
    layer.append(this.svg);
  }

  /** 画好整张图（``whole`` 是没裁剪的那份，白板坐标），``scale`` 是现在的倍数。 */
  prepareShade(whole, scale) {
    this.dropShade();
    const [x0, y0, , x1, y1] = whole.p;
    const [w, h] = [(x1 - x0) * scale, (y1 - y0) * scale];
    const ratio = Math.min(window.devicePixelRatio || 1, Math.sqrt(SHADE_PIXELS / (w * h)));
    const canvas = el("canvas", { class: "picture-shade", "aria-hidden": "true", hidden: "" });
    canvas.width = Math.max(1, Math.round(w * ratio));
    canvas.height = Math.max(1, Math.round(h * ratio));
    const ctx = canvas.getContext("2d");
    ctx.setTransform(canvas.width / (x1 - x0), 0, 0, canvas.height / (y1 - y0), 0, 0);
    ctx.translate(-x0, -y0);
    drawPicture(ctx, whole);
    this.shade = canvas;
    this.svg.before(canvas);
  }

  dropShade() {
    if (!this.shade) return;
    this.shade.remove();
    this.shade.width = this.shade.height = 0; // Safari 要这样才马上还内存
    this.shade = null;
  }

  /** 整张图现在在 ``whole``，画出 ``area`` 里面、``hole`` 外面的部分。没有就藏起来。 */
  showShade(whole, area, hole) {
    const { shade } = this;
    if (!shade) return;
    const path = ringPath(whole, area, hole);
    shade.hidden = !path;
    if (!path) return;
    const [w, h] = [whole.x1 - whole.x0, whole.y1 - whole.y0];
    shade.style.transform = `translate(${whole.x0}px, ${whole.y0}px) scale(${w / shade.width}, ${h / shade.height})`;
    shade.style.webkitClipPath = path;
    shade.style.clipPath = path;
  }

  /** 吸住的线：``lines`` 每条是 {x} 或 {y}，画满 ``span``（页在窗口上的框）。 */
  showGuides(lines, span) {
    const from = (value, low, high) => Math.min(Math.max(value, low), high);
    const [left, right] = [from(span.x0, 0, innerWidth), from(span.x1, 0, innerWidth)];
    const [top, bottom] = [from(span.y0, 0, innerHeight), from(span.y1, 0, innerHeight)];
    // 落在像素正中，一条线就是一个像素宽，不会糊成淡淡的两个
    const crisp = (value) => Math.floor(value) + 0.5;
    const d = lines.map(({ x, y }) => (x !== undefined ? line([[crisp(x), top], [crisp(x), bottom]]) : line([[left, crisp(y)], [right, crisp(y)]]))).join("");
    this.guides.setAttribute("d", d);
  }

  /** 裁剪框：细线、三分线、四角四边的粗杠。``box`` 为空就收起。 */
  showCrop(box) {
    if (!box) {
      this.crop.remove();
      return;
    }
    if (!this.crop.isConnected) this.svg.append(this.crop);
    const { x0, y0, x1, y1 } = box;
    const [w, h] = [x1 - x0, y1 - y0];
    for (const [key, value] of [["x", x0], ["y", y0], ["width", w], ["height", h]]) this.border.setAttribute(key, value.toFixed(1));
    const thirds = [1, 2].map((n) => [x0 + (w * n) / 3, y0 + (h * n) / 3]);
    this.thirds.setAttribute("d", thirds.map(([x, y]) => line([[x, y0], [x, y1]]) + line([[x0, y], [x1, y]])).join(""));
    // 框很小时粗杠短一点，不连成一圈
    const [a, b] = [Math.min(this.size.long, w / 3), Math.min(this.size.long, h / 3)];
    const [cx, cy] = [(x0 + x1) / 2, (y0 + y1) / 2];
    const d = [
      ...[[x0, y0, 1, 1], [x1, y0, -1, 1], [x1, y1, -1, -1], [x0, y1, 1, -1]].map(([x, y, sx, sy]) => [[x, y + sy * b], [x, y], [x + sx * a, y]]),
      ...[y0, y1].map((y) => [[cx - a / 2, y], [cx + a / 2, y]]),
      ...[x0, x1].map((x) => [[x, cy - b / 2], [x, cy + b / 2]]),
    ].map(line).join("");
    for (const node of this.holds) node.setAttribute("d", d);
  }
}
