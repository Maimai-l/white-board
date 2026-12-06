"""把笔迹栅格化到 Pillow 图上：文档板的图片导出和分页导出的 PNG 共用。

墨迹交给 pdfium 画：先把这些笔画编成一页只有墨迹的 PDF（``inkpdf.content_stream``，
和 PDF 导出写进文件的是同一段内容流），再用 pdfium 画到透明的位图上、叠到画布上。
这样 PNG 就是 PDF 那一页的样子，按 nonzero 填充，和屏幕（Canvas 的 fill）一致。

以前用 Pillow 的 ``ImageDraw.polygon`` 自己画，它按 even-odd 填充：笔画轮廓自己叠住的
地方（起笔收笔的圆头、来回交叉的线）算成「外面」，破成白圈和白缝（用户 2026-12-06
反馈 PNG 和屏幕对不上）。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence, Tuple

from . import inkpdf

# 一次交给 pdfium 画的区域最大多少像素：再大就分块，免得一张位图吃掉几百 MB 内存
MAX_TILE_PIXELS = 16_000_000


def _pil():
    from PIL import Image  # noqa: WPS433 - 调用方已经确认装了 Pillow

    return Image


def _ink_pdf(content: bytes, alphas, width: float, height: float) -> bytes:
    """一页只有墨迹的 PDF：页面 ``width × height`` pt，透明度照 PDF 导出的写法放进 ExtGState。"""
    num = inkpdf._num
    objects: List[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"",  # 页面，等透明度对象编好号再填
    ]
    states = []
    for alpha in sorted(alphas):
        objects.append(b"<< /Type /ExtGState /ca %s /CA %s >>" % (num(alpha / 100.0), num(alpha / 100.0)))
        states.append(b"/WBa%d %d 0 R" % (alpha, len(objects)))
    objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objects[2] = (
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %s %s] /Resources << /ExtGState << %s >> >> /Contents %d 0 R >>"
        % (
            num(width),
            num(height),
            b" ".join(states),
            len(objects),
        )
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def _ink_bounds(strokes, origin, scale) -> Tuple[float, float, float, float]:
    """这些笔画在画布上的范围（像素）：中心线的包围盒往外放一个笔宽，圆头和压感都框得住。"""
    ox, oy = origin
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for stroke in strokes:
        pad = float(stroke.get("w", 3.0))
        points = inkpdf.points_of(stroke)
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x0, x1 = min(x0, min(xs) - pad), max(x1, max(xs) + pad)
        y0, y1 = min(y0, min(ys) - pad), max(y1, max(ys) + pad)
    return (x0 - ox) * scale, (y0 - oy) * scale, (x1 - ox) * scale, (y1 - oy) * scale


def _render_ink(strokes, left: int, top: int, width: int, height: int, origin, scale):
    """画布上 ``(left, top)`` 起 ``width × height`` 像素这一块的墨迹，返回透明底的 RGBA 图。"""
    from . import docs  # noqa: WPS433 - docs 也引用本模块，用到时再取

    ox, oy = origin
    page_w, page_h = width / scale, height / scale  # pt，也就是白板单位
    corner = (ox + left / scale, oy + top / scale)
    # 页面显示坐标（左上原点、y 向下）→ PDF 用户坐标
    content, alphas = inkpdf.content_stream(strokes, origin=corner, matrix=[1, 0, 0, -1, 0, page_h])
    if not content:
        return None
    pdfium = docs._pdfium()
    with docs._PDFIUM_LOCK:
        pdf = pdfium.PdfDocument(_ink_pdf(content, alphas, page_w, page_h))
        try:
            page = pdf[0]
            try:
                bitmap = page.render(scale=scale, fill_color=(0, 0, 0, 0), may_draw_forms=False)
                try:
                    # to_pil() 和 pdfium 的位图共享内存，必须复制一份再放掉位图
                    image = bitmap.to_pil().convert("RGBA").copy()
                finally:
                    bitmap.close()
            finally:
                page.close()
        finally:
            pdf.close()
    if image.size != (width, height):  # pdfium 按页面尺寸乘比例取整，差一个像素时对齐画布
        image = image.resize((width, height), _pil().LANCZOS)
    return image


def paint_strokes(
    canvas,
    strokes: Sequence[Dict[str, Any]],
    origin: Tuple[float, float] = (0.0, 0.0),
    scale: float = 1.0,
) -> None:
    """把笔画按顺序叠到 RGBA 的 ``canvas`` 上。

    白板坐标 ``(x, y)`` 落在画布的 ``((x - ox) * scale, (y - oy) * scale)``；
    画布之外的部分直接裁掉。笔画之间的先后、半透明叠加和 PDF 导出里一样。
    """
    strokes = [stroke for stroke in strokes if inkpdf.points_of(stroke)]
    if not strokes:
        return
    bx0, by0, bx1, by1 = _ink_bounds(strokes, origin, scale)
    left, top = max(0, math.floor(bx0)), max(0, math.floor(by0))
    right, bottom = min(canvas.width, math.ceil(bx1)), min(canvas.height, math.ceil(by1))
    if right <= left or bottom <= top:
        return
    # 太大就按横条分块画：每块都是同一段内容流，pdfium 只画落在块里的部分
    rows = max(1, math.ceil((right - left) * (bottom - top) / MAX_TILE_PIXELS))
    step = math.ceil((bottom - top) / rows)
    for y in range(top, bottom, step):
        height = min(step, bottom - y)
        ink = _render_ink(strokes, left, y, right - left, height, origin, scale)
        if ink is not None:
            canvas.alpha_composite(ink, (left, y))
