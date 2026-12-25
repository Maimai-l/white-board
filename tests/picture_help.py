"""测试用的图片：四角颜色不同，转了、裁了、翻了都看得出来。"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

RED, GREEN, BLUE, YELLOW = (224, 40, 40), (30, 160, 60), (40, 70, 220), (240, 200, 20)
CORNERS = (RED, GREEN, BLUE, YELLOW)  # 左上、右上、左下、右下


def quarters(width=400, height=200, mode="RGB", colors=CORNERS):
    image = Image.new(mode, (width, height))
    draw = ImageDraw.Draw(image)
    for at, color in enumerate(colors):
        x, y = (at % 2) * width / 2, (at // 2) * height / 2
        draw.rectangle((x, y, x + width / 2, y + height / 2), fill=color)
    return image


def encoded(image, fmt="PNG", **options):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def picture(src, size=(400, 200), at=(100, 100), scale=0.5, picture_id="pic", crop=None, rot=0, **extra):
    """贴在 ``at`` 的一张图片，外框照裁剪和旋转算好。"""
    left, top, right, bottom = crop or (0, 0, 0, 0)
    shown = (size[0] - left - right) * scale, (size[1] - top - bottom) * scale
    if rot % 2:
        shown = shown[::-1]
    out = {
        "id": picture_id,
        "tool": "image",
        "color": "#000000",
        "w": 1.0,
        "p": [at[0], at[1], 0.0, at[0] + shown[0], at[1] + shown[1], 0.0],
        "src": src,
        "size": list(size),
        **extra,
    }
    if crop:
        out["crop"] = list(crop)
    if rot:
        out["rot"] = rot
    return out


def near(pixel, color, slack=30):
    return all(abs(a - b) <= slack for a, b in zip(pixel[:3], color))
