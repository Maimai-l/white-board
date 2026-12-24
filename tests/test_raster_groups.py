"""PNG 导出里荧光笔和别的笔交错着来：该叠在上面的还在上面，互不挨着的合成少数几组一起画。"""

from __future__ import annotations

import random

from PIL import Image, ImageChops

from whiteboard import inkraster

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
    assert [(kind, len(group)) for kind, group in inkraster._groups(strokes)] == [(None, 21), (YELLOW, 21)]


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
