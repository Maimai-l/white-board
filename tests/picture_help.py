"""测试用的图片：四角颜色不同，转了、裁了、翻了都看得出来。"""

from __future__ import annotations

import io
import struct

from PIL import Image, ImageDraw, PngImagePlugin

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


TURNED_XMP = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/></rdf:RDF></x:xmpmeta>'
)


def turned(how):
    """一张横着存、要顺时针转 90 度看的图：转好以后四角是蓝、红、黄、绿。``how``：哪种格式，方向写在 EXIF 还是 XMP。"""
    fmt, where = how.split()
    exif = Image.Exif()
    exif[0x0112] = 6
    if (fmt, where) == ("PNG", "xmp"):
        info = PngImagePlugin.PngInfo()
        info.add_itxt("XML:com.adobe.xmp", TURNED_XMP.decode())
        return encoded(quarters(), fmt, pnginfo=info)
    return encoded(quarters(), fmt, **({"exif": exif} if where == "exif" else {"xmp": TURNED_XMP}))


def premultiplied_grey():
    """灰度、透明度已经乘进去的 TIFF（Pillow 打开后叫 La）：Pillow 自己写不出来，改一个字节。"""
    raw = bytearray(encoded(Image.new("LA", (64, 64), (120, 200)), "TIFF"))
    at = struct.unpack("<I", raw[4:8])[0]
    for entry in range(at + 2, at + 2 + 12 * struct.unpack("<H", raw[at : at + 2])[0], 12):
        if struct.unpack("<H", raw[entry : entry + 2])[0] == 338:  # ExtraSamples
            raw[entry + 8] = 1
    assert Image.open(io.BytesIO(bytes(raw))).mode == "La"
    return bytes(raw)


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
