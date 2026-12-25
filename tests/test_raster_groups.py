"""PNG 导出里荧光笔和别的笔交错着来：该叠在上面的还在上面，互不挨着的合成少数几组一起画。"""

from __future__ import annotations

import io
import random

import pytest
from PIL import Image, ImageChops

from whiteboard import export, inkpdf, inkraster

YELLOW, BLUE, BLACK = "#fed031", "#1971c2", "#000000"


def line(tool, color, y, x=20, length=200, width=None):
    width = width or (24 if tool == "highlighter" else 6)
    points = [v for i in range(21) for v in (x + length * i / 20, y, 0.5)]
    return {"id": f"{tool}{x}{y}", "tool": tool, "color": color, "w": width, "p": points}


def painted(strokes):
    canvas = Image.new("RGBA", (300, 900), (255, 255, 255, 255))
    inkraster.paint_strokes(canvas, strokes)
    return canvas.convert("RGB")


def one_at_a_time(strokes):
    canvas = Image.new("RGBA", (300, 900), (255, 255, 255, 255))
    for stroke in strokes:
        inkraster.paint_strokes(canvas, [stroke])
    return canvas.convert("RGB")


def test_lines_marked_one_by_one_are_painted_together():
    strokes = []
    for y in range(40, 860, 40):
        strokes += [line("marker", BLACK, y), line("highlighter", YELLOW, y)]
    assert [(kind, len(group)) for kind, group, _ in inkraster._groups(strokes)] == [(None, 21), (YELLOW, 21)]


def test_ink_over_the_highlighter_stays_over_it():
    strokes = [line("highlighter", YELLOW, 100), line("marker", BLUE, 100), line("highlighter", YELLOW, 300)]
    strokes += [line("marker", BLACK, 300), line("highlighter", YELLOW, 104)]
    image = painted(strokes)
    assert image.getpixel((100, 300)) == (0, 0, 0)
    assert image.getpixel((100, 100)) == one_at_a_time(strokes).getpixel((100, 100))


def test_any_order_looks_like_painting_one_after_another():
    rng = random.Random(39)
    for _ in range(6):
        strokes = []
        for i in range(30):
            tool, color = rng.choice([("highlighter", YELLOW), ("highlighter", "#7bdf62"), ("marker", BLUE)])
            y, x = rng.randrange(30, 870), rng.randrange(10, 120)
            strokes.append(dict(line(tool, color, y, x, rng.randrange(40, 160)), id=f"s{i}"))
        difference = ImageChops.difference(painted(strokes), one_at_a_time(strokes))
        off = sum(difference.convert("L").point(lambda v: 255 if v > 24 else 0).histogram()[255:])
        assert off <= 60, f"{off} 个像素不一样"


def test_a_scrap_of_highlighter_with_nothing_left_does_not_stop_the_export():
    """荧光笔被橡皮切碎以后，有的碎段两头一切什么都不剩，又被橡皮擦过一次：别的内容照样导得出来。"""
    points = [103.609, 111.904, 0.5, 101.995, 116.564, 0.5, 99.291, 111.685, 0.5, 100.466, 105.753, 0.5]
    points += [101.037, 104.009, 0.5, 100.227, 106.526, 0.5, 99.841, 107.04, 0.5]
    scrap = {"id": "a", "tool": "highlighter", "color": YELLOW, "w": 40, "cut": 3, "p": points}
    scrap["m"] = [[3, 98.6, 111.9, 108.6, 111.9]]
    assert inkpdf.ink_paths(inkpdf.points_of(scrap), "highlighter", 40, 3) == []
    assert painted([scrap, line("marker", BLUE, 300)]).getpixel((100, 300)) == (0x19, 0x71, 0xC2)
    content, _ = inkpdf.content_stream([scrap, line("marker", BLUE, 300)])
    assert content == inkpdf.content_stream([line("marker", BLUE, 300)])[0]


def test_words_marked_side_by_side_are_painted_together():
    strokes = []
    for x in range(10, 280, 30):
        strokes += [line("marker", BLACK, 100, x, 20), line("highlighter", YELLOW, 100, x, 20)]
    assert len(inkraster._groups(strokes)) == 2


def test_two_highlighters_over_each_other_look_the_same_in_pdf_and_png():
    pdfium = pytest.importorskip("pypdfium2")
    black = dict(line("highlighter", BLACK, 100), id="under")
    strokes = [black, line("highlighter", YELLOW, 100)]
    frame = {"x": 0, "y": 0, "w": 300, "h": 200, "paper": [300, 200], "margin": 0}
    meta = {"background": {"pattern": "blank", "paper": "#ffffff"}}
    seen = {}
    for kind in ("png", "pdf"):
        body = export.export(meta, strokes, export.parse_options({"format": kind, "frames": [frame], "dpi": 72}))[0]
        image = pdfium.PdfDocument(body)[0].render(scale=1).to_pil() if kind == "pdf" else Image.open(io.BytesIO(body))
        seen[kind] = image.convert("RGB").getpixel((100, 100))
    assert max(abs(a - b) for a, b in zip(seen["png"], seen["pdf"])) <= 2, seen


def test_the_round_nib_of_a_clean_shape_stays_inside_its_box():
    """形状识别画的荧光笔矩形用圆笔尖，左右两边比扁笔尖粗：算出来的范围要包住它，不然挨着的别的笔会叠错。"""
    corners = [(100, 60), (220, 60), (220, 160), (100, 160), (100, 60)]
    # 角写三遍、边上的点写两遍：规整图形的记号（docs/format.md）
    middle = [((ax + bx) / 2, (ay + by) / 2) for (ax, ay), (bx, by) in zip(corners, corners[1:])]
    points = [corners[0]]
    for between, corner in zip(middle, corners[1:]):
        points += [between] * 2 + [corner] * 3
    points = points[:-2]
    box = {"id": "s", "tool": "highlighter", "color": BLUE, "w": 60, "p": [v for q in points for v in (*q, 0.5)]}
    assert inkpdf.drawn_shape(inkpdf.points_of(box))[1], "没有认成规整的图形"
    white = Image.new("RGB", (300, 900), (255, 255, 255))
    x0, y0, x1, y1 = ImageChops.difference(painted([box]), white).getbbox()
    left, top, right, bottom = inkraster._box(box)
    assert left <= x0 and top <= y0 and right >= x1 and bottom >= y1
