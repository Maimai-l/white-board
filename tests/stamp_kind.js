// 只在测试里登记的一种内容「印章」在页面上的全部，见 stamp_kind.py。

function frame({ p }) {
  return { x0: Math.min(p[0], p[3]), y0: Math.min(p[1], p[4]), x1: Math.max(p[0], p[3]), y1: Math.max(p[1], p[4]), r: 0 };
}

export const stamp = {
  tools: ["stamp"],
  fields: ["src"],
  box: frame,
  draw(ctx, stroke) {
    const { x0, y0, x1, y1 } = frame(stroke);
    ctx.save();
    ctx.fillStyle = stroke.color;
    ctx.strokeStyle = stroke.color;
    ctx.lineWidth = 4;
    ctx.fillRect((x0 + x1) / 2, y0, (x1 - x0) / 2, y1 - y0);
    ctx.strokeRect(x0 + 2, y0 + 2, x1 - x0 - 4, y1 - y0 - 4);
    ctx.restore();
  },
  resize() {},
};
