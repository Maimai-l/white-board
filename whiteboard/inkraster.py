"""把笔迹栅格化到 Pillow 图上：文档板的图片导出和分页导出的 PNG 共用。

墨迹交给 pdfium 画：先把这些笔画编成一页只有墨迹的 PDF（``inkpdf.content_stream``，
和 PDF 导出写进文件的是同一段内容流），再用 pdfium 画到透明的位图上、叠到画布上。
这样 PNG 就是 PDF 那一页的样子，按 nonzero 填充，和屏幕（Canvas 的 fill）一致。

以前用 Pillow 的 ``ImageDraw.polygon`` 自己画，它按 even-odd 填充：笔画轮廓自己叠住的
地方（起笔收笔的圆头、来回交叉的线）算成「外面」，破成白圈和白缝（用户 2026-12-06
反馈 PNG 和屏幕对不上）。
"""

from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Sequence, Tuple

from . import docproc, inkpdf, textpdf

# 一次交给 pdfium 画的区域最大多少像素：再大就分块，免得一张位图吃掉几百 MB 内存
MAX_TILE_PIXELS = 16_000_000


def _pil():
    from PIL import Image  # noqa: WPS433 - 调用方已经确认装了 Pillow

    return Image


def _ink_pdf(ink: "inkpdf.Ink", width: float, height: float) -> bytes:
    """一页只有墨迹和文字的 PDF：页面 ``width × height`` pt，透明度和字体照 PDF 导出的写法登记。"""
    from pypdf import PdfWriter  # noqa: WPS433
    from pypdf.generic import DictionaryObject, NameObject, StreamObject  # noqa: WPS433

    writer = PdfWriter()
    page = writer.add_blank_page(width=width, height=height)
    resources = DictionaryObject()
    inkpdf.add_resources(writer, resources, ink)
    page[NameObject("/Resources")] = resources
    stream = StreamObject()
    stream._data = ink.content
    page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _ink_bounds(strokes, origin, scale) -> Tuple[float, float, float, float]:
    """这些笔画在画布上的范围（像素）：中心线的包围盒往外放一个笔宽，圆头和压感都框得住。"""
    ox, oy = origin
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for stroke in strokes:
        if textpdf.is_text(stroke):
            tx0, ty0, tx1, ty1 = textpdf.bbox(stroke)
            fs = textpdf.font_size(stroke)  # 斜体、仿粗体和外伸的字形可能出框一点
            x0, x1 = min(x0, tx0 - fs), max(x1, tx1 + fs)
            y0, y1 = min(y0, ty0 - fs), max(y1, ty1 + fs)
            continue
        pad = float(stroke.get("w", 3.0))
        points = inkpdf.points_of(stroke)
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x0, x1 = min(x0, min(xs) - pad), max(x1, max(xs) + pad)
        y0, y1 = min(y0, min(ys) - pad), max(y1, max(ys) + pad)
    return (x0 - ox) * scale, (y0 - oy) * scale, (x1 - ox) * scale, (y1 - oy) * scale


def _render_ink(strokes, left: int, top: int, width: int, height: int, origin, scale, dark: bool = False):
    """画布上 ``(left, top)`` 起 ``width × height`` 像素这一块的墨迹，返回透明底的 RGBA 图。"""
    ox, oy = origin
    page_w, page_h = width / scale, height / scale  # pt，也就是白板单位
    corner = (ox + left / scale, oy + top / scale)
    # 页面显示坐标（左上原点、y 向下）→ PDF 用户坐标
    ink = inkpdf.page_ink(strokes, origin=corner, matrix=[1, 0, 0, -1, 0, page_h], dark=dark)
    if not ink.content:
        return None
    done = docproc.call("ink", blob=_ink_pdf(ink, page_w, page_h), limit=docproc.EXPORT_LIMIT, scale=scale)
    image = done.pixels.image()
    if image.size != (width, height):  # pdfium 按页面尺寸乘比例取整，差一个像素时对齐画布
        image = image.resize((width, height), _pil().LANCZOS)
    return image


def paint_strokes(
    canvas,
    strokes: Sequence[Dict[str, Any]],
    origin: Tuple[float, float] = (0.0, 0.0),
    scale: float = 1.0,
    dark: bool = False,
) -> None:
    """把笔画按顺序叠到 RGBA 的 ``canvas`` 上。``dark``：画在深色的纸上，见 ``inkpdf.is_dark``。

    白板坐标 ``(x, y)`` 落在画布的 ``((x - ox) * scale, (y - oy) * scale)``；
    画布之外的部分直接裁掉。笔画之间的先后、半透明叠加和 PDF 导出里一样。
    """
    strokes = [stroke for stroke in strokes if inkpdf.points_of(stroke) or textpdf.is_text(stroke)]
    # 荧光笔要和底下的画面混色，墨迹单独画成一张图之后就看不到底下了，所以挨着的、同一种颜色的荧光笔
    # 自成一组，一组一组地叠
    for marker, group in _groups(strokes):
        _paint_group(canvas, group, origin, scale, dark, marker is not None)


def _groups(strokes) -> List[Tuple[Any, List[Dict[str, Any]]]]:
    """按能不能一起画分组：``(荧光笔的颜色，别的笔是 None, 笔画)``，从下往上。

    每组都要调一次 pdfium。写几个字、涂一下、再写几个字这样交错着来，照先后分会有几百组；和上面几组都
    不挨着的笔画挪到下面同类的那一组里，画出来一样。
    """
    groups: List[Tuple[Any, List[Dict[str, Any]], List[Tuple[float, float, float, float]]]] = []
    for stroke in strokes:
        marker = stroke.get("color") if stroke.get("tool") == "highlighter" else None
        box = _box(stroke)
        for kind, members, boxes in reversed(groups):
            if kind == marker:
                members.append(stroke)
                boxes.append(box)
                break
            if any(b[0] < box[2] and box[0] < b[2] and b[1] < box[3] and box[1] < b[3] for b in boxes):
                groups.append((marker, [stroke], [box]))
                break
        else:
            groups.append((marker, [stroke], [box]))
    return [(kind, members) for kind, members, _ in groups]


def _box(stroke) -> Tuple[float, float, float, float]:
    """一笔最多画到哪里（白板坐标）：每边多算一个单位，边缘的半透明像素也不会碰到。"""
    if textpdf.is_text(stroke):
        return _ink_bounds([stroke], (0.0, 0.0), 1.0)
    points = inkpdf.points_of(stroke)
    half = float(stroke.get("w", 3.0)) / 2
    across = half
    if stroke.get("tool") == "highlighter" and not inkpdf.drawn_shape(points)[1]:
        across = half * inkpdf.NIB_THICKNESS  # 荧光笔的笔尖是竖的
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs) - across - 1, min(ys) - half - 1, max(xs) + across + 1, max(ys) + half + 1


def _paint_group(canvas, strokes, origin, scale, dark: bool, highlighter: bool) -> None:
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
        ink = _render_ink(strokes, left, y, right - left, height, origin, scale, dark)
        if ink is None:
            continue
        if highlighter:
            ink = _blended(canvas.crop((left, y, right, y + height)), ink, dark)
        canvas.alpha_composite(ink, (left, y))


def _blended(under, ink, dark: bool):
    """墨迹的颜色换成和 ``under`` 混过的，透明度不变；``under`` 透明的地方颜色照旧（PDF 的混色公式）。"""
    from PIL import ImageChops  # noqa: WPS433

    mix = ImageChops.lighter if dark else ImageChops.darker
    color = ink.convert("RGB")
    out = _pil().composite(mix(under.convert("RGB"), color), color, under.getchannel("A"))
    out.putalpha(ink.getchannel("A"))
    return out
