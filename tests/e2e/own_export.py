"""替 iPad 画导出的页（ipad/Whiteboard/Exporting.swift）：照网页给的清单写成 PDF，写在原件上的由内核拼。

清单的格式写在 whiteboard/web/static/js/own-export.js 开头。真的由系统画的在模拟器里检查（tools/ipad_offline/）。
"""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path

import pypdf
import pypdfium2 as pdfium
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.basePen import decomposeQuadraticSegment
from PIL import Image
from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject

from whiteboard import textpdf

BLENDS = ("/Normal", "/Darken", "/Lighten")


def numbers(*values):
    return " ".join(f"{value:.4f}" for value in values)


def color(text):
    return numbers(*(int(text[i : i + 2], 16) / 255 for i in (1, 3, 5))) + " rg"


def cubic(a, b, c):
    """二次曲线写成三次的。"""
    return [(a[0] + 2 * (b[0] - a[0]) / 3, a[1] + 2 * (b[1] - a[1]) / 3)] + [
        (c[0] + 2 * (b[0] - c[0]) / 3, c[1] + 2 * (b[1] - c[1]) / 3),
        c,
    ]


class Page:
    def __init__(self, writer, sheet, points, pictures):
        self.writer, self.points, self.pictures = writer, points, pictures
        self.parts, self.states, self.objects = [], DictionaryObject(), DictionaryObject()
        wide, high = sheet["paper"]
        scale, left, top = sheet["at"]
        if sheet["back"]:
            self.parts.append(f"{color(sheet['back'])} 0 0 {numbers(wide, high)} re f")
        self.parts.append(f"{numbers(scale, 0, 0, -scale, left, high - top)} cm 0 0 {numbers(*sheet['frame'])} re W n")
        for mark in sheet["draw"]:
            self.parts.append("q")
            (self.write if "text" in mark else self.paste if "picture" in mark else self.ink)(mark)
            self.parts.append("Q")
        self.page = writer.add_blank_page(wide, high)
        self.page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/ExtGState"): self.states, NameObject("/XObject"): self.objects}
        )
        stream = StreamObject()
        stream._data = "\n".join(self.parts).encode()
        self.page[NameObject("/Contents")] = writer._add_object(stream)

    def path(self, span):
        at, end = span[0], span[0] + span[1]
        here, out = (0, 0), []
        while at < end:
            kind = int(self.points[at])
            count = (2, 2, 4, 6, 0)[kind]
            values = self.points[at + 1 : at + 1 + count]
            pairs = list(zip(values[::2], values[1::2]))
            if kind == 2:
                pairs = cubic(here, *pairs)
            out.append(f"{numbers(*(v for pair in pairs for v in pair))} {'mlcch'[kind]}")
            here = pairs[-1] if pairs else here
            at += 1 + count
        return "\n".join(out)

    def ink(self, mark):
        for span in mark["not"]:
            self.parts.append(f"-99999 -99999 199998 199998 re\n{self.path(span)}\nW* n")
        name = f"/G{len(self.states)}"
        self.states[NameObject(name)] = DictionaryObject(
            {NameObject("/ca"): FloatObject(mark["alpha"]), NameObject("/BM"): NameObject(BLENDS[mark["blend"]])}
        )
        self.parts.append(f"{name} gs {color(mark['fill'])}")
        self.parts.extend(f"{self.path(span)}\nf" for span in mark["paths"])

    def write(self, mark):
        """每个字用头一个有它的字体；没有粗体字形的描边加粗，和 textpdf.py 一样。"""
        chain = textpdf.font_chain()
        placed, own = [], 0
        for ch in mark["text"]:
            pair = next((one for one in chain if ord(ch) in one.regular.cmap), chain[0])
            face = (mark["bold"] and pair.bold) or pair.regular
            glyph = face.font.getGlyphSet()[face.cmap.get(ord(ch), ".notdef")]
            size = 100 / face.upem
            placed.append((glyph, size, own, mark["bold"] and not pair.bold))
            own += glyph.width * size
        self.parts.append(f"{color(mark['color'])} {color(mark['color']).upper()}")
        self.parts.append(f"{numbers(mark['zoom'], 0, 0, -mark['zoom'], mark['x'], mark['y'])} cm")
        self.parts.append(f"{numbers(mark['width'] / (own or 1), 0, 0, 1, 0, 0)} cm")
        for glyph, size, x, thicken in placed:
            pen = DecomposingRecordingPen(glyph.glyphSet)
            glyph.draw(pen)
            paint = f"{numbers(100 * textpdf.FAKE_BOLD / size)} w B" if thicken else "f"
            self.parts.append(f"q {numbers(size, 0, 0, size, x, 0)} cm {outline(pen.value)} {paint} Q")

    def paste(self, mark):
        x0, y0, x1, y1 = mark["box"]
        path = self.pictures.path(mark["picture"])
        if path is None:
            self.parts.append(f"{color(mark['missing'])} {numbers(x0, y0, x1 - x0, y1 - y0)} re f")
            return
        with Image.open(path) as image:
            image = image.convert("RGBA")
        left, top, wide, high = mark["part"]
        area = (left * image.width, top * image.height, (left + wide) * image.width, (top + high) * image.height)
        image = image.crop(tuple(round(value) for value in area))
        a, b, c, d = mark["turn"]
        w, h = (y1 - y0, x1 - x0) if a == 0 else (x1 - x0, y1 - y0)
        name = f"/I{len(self.objects)}"
        self.objects[NameObject(name)] = self.image(image)
        self.parts.append(f"{numbers(a, b, c, d, (x0 + x1) / 2, (y0 + y1) / 2)} cm")
        self.parts.append(f"{numbers(w, 0, 0, -h, -w / 2, h / 2)} cm {name} Do")

    def image(self, image, mask=None):
        def stream(data, space, **more):
            one = StreamObject()
            one._data = data
            names = {"/Type": "/XObject", "/Subtype": "/Image", "/ColorSpace": space}
            one.update({NameObject(key): NameObject(value) for key, value in names.items()})
            sizes = {"/Width": image.width, "/Height": image.height, "/BitsPerComponent": 8}
            one.update({NameObject(key): NumberObject(value) for key, value in sizes.items()})
            one.update({NameObject(f"/{key}"): value for key, value in more.items()})
            return self.writer._add_object(one)

        see_through = stream(image.getchannel("A").tobytes(), "/DeviceGray")
        return stream(image.convert("RGB").tobytes(), "/DeviceRGB", SMask=see_through)


def outline(moves):
    out, here = [], (0, 0)
    for what, points in moves:
        if what == "moveTo":
            out.append(f"{numbers(*points[0])} m")
        elif what == "lineTo":
            out.append(f"{numbers(*points[0])} l")
        elif what == "curveTo":
            out.append(f"{numbers(*(v for point in points for v in point))} c")
        elif what == "qCurveTo":
            for middle, end in decomposeQuadraticSegment(points):
                out.append(f"{numbers(*(v for point in cubic(here, middle, end) for v in point))} c")
                here = end
        else:
            out.append("h")
        here = points[-1] if points else here
    return "\n".join(out)


def draw(body: bytes, originals: Path, pictures, merge):
    """返回 ``(类型, 内容)``。原件不在时抛 ``FileNotFoundError``，和 App 一样。"""
    length = struct.unpack("<I", body[:4])[0]
    order = json.loads(body[4 : 4 + length])
    points = struct.unpack(f"<{(len(body) - 4 - length) // 4}f", body[4 + length :])
    writer = pypdf.PdfWriter()
    for sheet in order["pages"]:
        Page(writer, sheet, points, pictures)
    out = io.BytesIO()
    writer.write(out)
    made = out.getvalue()
    if any(sheet["source"] is not None for sheet in order["pages"]):
        original = next(iter(originals.glob(f"{order['board']}.*")), None)
        if original is None:
            raise FileNotFoundError(order["board"])
        data = original.read_bytes()
        if original.suffix != ".pdf":
            page = io.BytesIO()
            with Image.open(original) as image:
                image.convert("RGB").save(page, "PDF", resolution=72, quality=95)
            data = page.getvalue()
        plan = [{"source": sheet["source"], "drawn": i, "ink": sheet["ink"]} for i, sheet in enumerate(order["pages"])]
        made = merge(data, made, plan)
    if order["format"] == "pdf":
        return "application/pdf", made
    (sheet,) = order["pages"]
    pdf = pdfium.PdfDocument(made)
    pdf.init_forms()
    image = pdf[0].render(scale=max(size / side for size, side in zip(sheet["size"], sheet["paper"]))).to_pil()
    out = io.BytesIO()
    image.convert("RGB").resize(sheet["size"]).save(out, "PNG")
    return "image/png", out.getvalue()
