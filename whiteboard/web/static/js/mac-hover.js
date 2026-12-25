// Mac 上指针指着的东西描一圈边（docs/backlog/025-mac-ui-excalidraw.md 第 2 步）：拿着选择工具时是笔迹和
// 文字，拿着文字工具时只有文字，告诉你点下去会选中哪一个。选中的框、选区的四角和左右边上换成对应的箭头。
//
// 只管画和指针的样子，点下去做什么在 lasso.js 和 text-tool.js。触摸设备不用这里的东西。

import { kindOf } from "/inksync/kinds.js";
import { isText } from "/inksync/text.js";
import { maskCovers, strokeBBox, strokeHit } from "/inksync/stroke.js";

const SVG = "http://www.w3.org/2000/svg";
// 光晕比笔迹宽多少（屏幕像素，两边加起来）
const HALO_PX = 7;
// 指针离细笔迹这么近也算指着它（屏幕像素）
const NEAR_PX = 6;
const EDGE_CURSOR = { nw: "nwse-resize", se: "nwse-resize", ne: "nesw-resize", sw: "nesw-resize", e: "ew-resize", w: "ew-resize" };

/**
 * 世界坐标 (x, y) 指着哪一笔。正压着的笔迹最先，然后是文字框这样按外框算的，再是离得很近的笔迹，荧光笔排最后
 * （它又宽又常常垫在字下面，排前面就点不到上面的字了）。同一档里取最上面的。被橡皮擦掉的地方不算。
 */
export function pickAt(state, x, y, scale, { ink = true, text = true } = {}) {
  const reach = NEAR_PX / scale;
  let best = null;
  let bestRank = 9;
  for (const stroke of state.near(x, y, x, y, reach)) {
    let rank = 9;
    const kind = kindOf(stroke);
    if (kind.unknown) continue;
    if (!kind.traced) {
      if (!(isText(stroke) ? text : ink)) continue;
      const b = strokeBBox(stroke);
      if (x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1) rank = 1;
    } else if (ink && strokeHit(stroke, x, y, reach)) {
      rank = stroke.tool === "highlighter" ? 3 : strokeHit(stroke, x, y, 1 / scale) ? 0 : 2;
    }
    if (rank === 9 || rank > bestRank) continue;
    if (rank < bestRank || (stroke.n || 0) > (best.n || 0)) {
      best = stroke;
      bestRank = rank;
    }
  }
  return best;
}

/** 笔迹的中心线（世界坐标的 SVG 路径），擦掉的地方断开。 */
function centreLine(stroke) {
  const p = stroke.p;
  let d = "";
  let open = false;
  let last = "";
  for (let i = 0; i + 2 < p.length; i += 3) {
    if (stroke.m && stroke.m.length && maskCovers(stroke, p[i], p[i + 1])) {
      open = false;
      continue;
    }
    const at = `${p[i].toFixed(2)} ${p[i + 1].toFixed(2)}`;
    // 只有一个点的一笔（点了一下）：画一段零长的线，圆头就是一个圆点
    d += open ? `L${at}` : `M${at}L${at}`;
    open = true;
    last = at;
  }
  return last ? d : "";
}

export class MacHover {
  constructor(app, lasso, text) {
    this.app = app;
    this.lasso = lasso;
    this.text = text;
    this.at = null; // 指针停在白板上的位置，按着、不在白板上时是 null
    this.id = null;
    this.frame = 0;
    this.ring = document.createElementNS(SVG, "path");
    this.ring.setAttribute("class", "hover-ring");
    lasso.svg.prepend(this.ring);
    this.clear();
    const stage = app.input.stage;
    stage.addEventListener("pointermove", (event) => {
      if (event.pointerType === "touch") return;
      this.at = event.buttons ? null : [event.clientX, event.clientY];
      this.update();
    });
    stage.addEventListener("pointerdown", () => {
      this.at = null;
      this.clear();
    });
    stage.addEventListener("pointerup", (event) => {
      if (event.pointerType === "touch") return;
      this.at = [event.clientX, event.clientY];
      this.soon();
    });
    stage.addEventListener("pointerleave", () => {
      this.at = null;
      this.update();
    });
    // 指针没动、底下的东西变了（缩放、撤销、别的设备在写）：下一帧再看一次
    for (const name of ["view", "change", "meta"]) app.on(name, () => this.soon());
  }

  soon() {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.update();
    });
  }

  clear() {
    this.id = null;
    this.ring.style.display = "none";
  }

  update() {
    const { lasso, text } = this;
    const stage = this.app.input.stage;
    const idle = this.at && (lasso.active || text.active) && !lasso.drag && !text.drag && !text.session && lasso.canEdit();
    if (!idle) {
      this.clear();
      if (!lasso.drag && !text.drag) stage.style.cursor = "";
      return;
    }
    const edge = this.edge();
    stage.style.cursor = edge ? EDGE_CURSOR[edge] : "";
    if (edge) {
      this.clear();
      return;
    }
    const [x, y] = this.app.toWorld(...this.at);
    const hit = pickAt(this.app.state, x, y, this.app.viewport.scale, { ink: lasso.active });
    const chosen = hit && (hit.id === text.selected || (lasso.selection && lasso.selection.ids.includes(hit.id)));
    if (!hit || chosen) {
      this.clear();
      return;
    }
    this.draw(hit);
  }

  /** 指针在选中东西的哪个角、哪条边上（拖它会改大小）。 */
  edge() {
    const [x, y] = this.at;
    const handle = this.text.handleAt(x, y, "mouse");
    if (handle) return handle;
    const corner = this.lasso.active ? this.lasso.hitTest(x, y, "mouse") : null;
    return typeof corner === "number" ? ["nw", "ne", "sw", "se"][corner] : null;
  }

  draw(stroke) {
    this.id = stroke.id;
    const { scale } = this.app.viewport;
    const [ox, oy] = this.lasso.toClient(0, 0);
    const ring = this.ring;
    const boxed = !kindOf(stroke).traced;
    if (boxed) {
      const b = strokeBBox(stroke);
      ring.setAttribute("d", `M${b.x0} ${b.y0}H${b.x1}V${b.y1}H${b.x0}Z`);
    } else {
      ring.setAttribute("d", centreLine(stroke));
    }
    ring.classList.toggle("is-box", boxed);
    // 路径用世界坐标，整个变换到屏幕上；线宽按屏幕算，换算回世界单位
    ring.setAttribute("transform", `translate(${ox} ${oy}) scale(${scale})`);
    ring.style.strokeWidth = String(boxed ? 1.5 / scale : (stroke.w || 3) + HALO_PX / scale);
    ring.style.display = "";
  }
}
