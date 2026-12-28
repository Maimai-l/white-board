"""``-p tests.kernel_export``：现有的导出测试改走 iPad 不连 Mac 时的那条路，由内核拼 PDF（kernel/src/pdf.rs）。

真机上笔迹由系统画，这里由 Mac 的那份代码画在一样大的白纸上；拼、核对、看着不一样就整页重画，和
ipad/Whiteboard/Exporting.swift 一样。要先编译内核（kernel/README.zh-CN.md）。做不到和 Mac 一样的写在
DIFFERENT 里，各写明原因。
"""

from __future__ import annotations

import io
import logging
import sys
from pathlib import Path

import pypdf
import pypdfium2 as pdfium
import pytest
from PIL import Image, ImageChops, ImageFilter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, StreamObject

from whiteboard import contentkinds, docs, models

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "kernel" / "python"))

log = logging.getLogger(__name__)
# 用例的名字: 为什么和 Mac 上不一样
DIFFERENT = {
    **dict.fromkeys(
        (
            "test_a_value_the_reader_has_to_draw_is_not_lost",
            "test_a_value_that_cannot_be_drawn_stays_a_field",
            "test_a_byte_that_the_screen_takes_for_a_space_keeps_the_picture",
            "test_a_name_that_cannot_be_compared_stays",
            "test_names_are_written_as_they_were",
        ),
        "看着不一样，整页重画：样子对，填的值、原来的名字不留",
    ),
    **dict.fromkeys(
        (
            "test_a_broken_part_of_the_page_itself_is_still_an_error",
            "test_a_page_that_cannot_be_written_back_is_an_error_not_a_wrong_file",
            "test_a_file_that_cannot_be_written_back_says_so",
            "test_a_damaged_page_only_stops_the_exports_it_would_spoil",
        ),
        "Mac 上报错的，这里整页重画",
    ),
    **dict.fromkeys(
        (
            "test_a_tidy_page_keeps_its_streams_as_they_are",
            "test_only_pages_that_cannot_be_closed_are_wrapped",
            "test_a_page_wrapped_once_is_not_wrapped_again",
            "test_export_pdf_keeps_pages_and_adds_ink",
            "test_a_whole_export_has_everything_the_original_has",
        ),
        "看的是 Mac 怎么写内容流和页面树",
    ),
    **dict.fromkeys(
        (
            *(
                f"test_whatever_the_names_look_like_the_export_is_the_screen[{name}]"
                for name in (
                    *(
                        f"utf-8-with-byte-80-{place}"
                        for place in (
                            "page",
                            "form",
                            "annotation",
                            "font",
                            "font-of-drawings",
                            "opacity",
                            "colour",
                            "layer",
                        )
                    ),
                    *(
                        f"byte-ff-{first}{place}"
                        for first in ("", "first-")
                        for place in ("colour-of-an-image", "check-box")
                    ),
                )
            ),
            "test_pictures_of_other_pages_are_left_out_whatever_their_names[hash-without-digits]",
            "test_what_a_chosen_page_uses_stays[form-with-a-name-that-is-cut]",
        ),
        "名字里的怪字节按规范重写，pdfium 不按规范认；iPad 上写了字的页会核对",
    ),
    **dict.fromkeys(
        (
            "test_the_size_of_the_letters_can_be_guessed",
            "test_the_same_emoji_is_stored_once_in_its_full_size",
            "test_a_size_that_is_not_whole_gets_its_own_picture",
            "test_more_emoji_than_one_font_holds",
        ),
        "看的是 Mac 怎么把表情写成字体；iPad 上由系统画",
    ),
    "test_ink_erased_from_an_annotation_no_longer_touches_it": "擦掉的地方由网页去掉（tests/js/own-export.test.mjs）",
}
ON_MAC = docs.export_pdf
MAX_WRONG = 4  # 核对时有这么多个点不一样，就是写坏了


def blank(boxes) -> bytes:
    writer = pypdf.PdfWriter()
    for box in boxes:
        writer.add_blank_page(box["w"], box["h"])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def trace(stroke, box):
    x, y = box["x"], box["y"]
    if stroke["tool"] in ("text", "image"):
        x0, y0, x1, y1 = contentkinds.export_of(stroke).bounds(stroke)
        ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0), (x1, y1)]
        return [0, *(value for px, py in ring for value in (px - x, py - y))]
    p = stroke["p"]
    return [stroke["w"] / 2, *(value for i in range(0, len(p), 3) for value in (p[i] - x, p[i + 1] - y))]


def show(writer, page, image, box):
    """这一页改成只有这张图。颜色一点不差，用例要比。"""
    picture = StreamObject()
    picture.set_data(image.tobytes())
    picture = picture.flate_encode()
    names = {"/Type": "/XObject", "/Subtype": "/Image", "/ColorSpace": "/DeviceRGB"}
    sizes = {"/Width": image.width, "/Height": image.height, "/BitsPerComponent": 8}
    picture.update({NameObject(key): NameObject(value) for key, value in names.items()})
    picture.update({NameObject(key): NumberObject(value) for key, value in sizes.items()})
    content = StreamObject()
    content.set_data(f"{box['w']} 0 0 {box['h']} 0 0 cm /All Do".encode())
    known = DictionaryObject({NameObject("/All"): writer._add_object(picture)})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): known})
    page[NameObject("/Contents")] = writer._add_object(content)


class Seen:
    """一份 PDF 看起来的样子。"""

    def __init__(self, data):
        self.reader = pypdf.PdfReader(io.BytesIO(data))
        self.pdf = pdfium.PdfDocument(data)
        self.pdf.init_forms()

    def notes(self, index):
        """便笺、附件的图标在哪里。它们要能点开，留在笔迹上面，核对时不看。"""
        out = []
        try:
            page = self.reader.pages[index]
            x, y, _, top = (float(one) for one in page.cropbox)
            for item in page.get("/Annots") or ():
                item = item.get_object()
                if isinstance(item, dict) and item.get("/Subtype") in ("/Text", "/FileAttachment"):
                    a, b, c, d = (float(one) for one in item["/Rect"])
                    out.append((a - x, top - d, c - x, top - b))
        except (ValueError, TypeError, AttributeError, pypdf.errors.PyPdfError) as exc:
            log.info("第 %d 页的批注读不全：%s", index + 1, exc)
        return out

    def page(self, index, box, clear=False):
        page = self.pdf[index]
        scale = min(1, 800 / max(box["w"], box["h"]))
        # 透明的底要自己给，不然 pdfium 画成白的
        color = (0, 0, 0, 0) if clear else (255, 255, 255, 255)
        image = page.render(scale=scale, fill_color=color, maybe_alpha=clear, may_draw_forms=not clear).to_pil()
        page.close()
        return image.convert("RGBA").resize((max(1, round(box["w"] * scale)), max(1, round(box["h"] * scale))))


def differs(made, original, ink, notes, scale):
    """拼好的一页是不是原来的样子加上笔迹。笔迹边上半透明的点不看。"""
    alpha = ink.getchannel("A")
    wanted = Image.composite(ink, original, alpha.point(lambda a: 255 if a > 250 else 0))
    off = ImageChops.difference(made.convert("RGB"), wanted.convert("RGB"))
    off = ImageChops.lighter(ImageChops.lighter(*off.split()[:2]), off.split()[2]).point(lambda d: 255 if d > 80 else 0)
    solid = alpha.point(lambda a: 255 if a in (0, 251, 252, 253, 254, 255) else 0)
    for box in notes:
        solid.paste(0, tuple(round(one * scale) for one in box))
    # 原件是另外画的，边上会差一个点：连着三个点都不对才算
    return ImageChops.multiply(off, solid).filter(ImageFilter.MinFilter(3)).histogram()[255] > MAX_WRONG


def export_pdf(src, strokes, out, doc=None, blank_page=None, wanted=None):
    import whiteboard_kernel

    src, out = Path(src), Path(out)
    sizes = docs.probe(src)["pages"] if doc is None else doc["pages"]
    sources = list(range(len(sizes))) if doc is None else models.doc_sources(doc)
    boxes = docs.layout(sizes)
    groups = docs.group_by_page(strokes, boxes)
    paper, drawn = out.with_suffix(".paper.pdf"), out.with_suffix(".drawn.pdf")
    paper.write_bytes(blank(boxes))
    on_paper = {"pages": sizes, "src": [None if source is None else i for i, source in enumerate(sources)]}
    ON_MAC(paper, strokes, drawn, doc=on_paper, blank_page=blank_page)
    ink = Seen(drawn.read_bytes())

    try:
        direct = Seen(src.read_bytes())
    except (pdfium.PdfiumError, pypdf.errors.PyPdfError, ValueError):
        direct = None

    def original(index):
        box = boxes[index]
        size = ink.page(index, box).size
        try:
            wide, high = direct.pdf.get_page_size(sources[index])
            if abs(wide / high - box["w"] / box["h"]) < 0.001 and max(wide, high) < 14400:
                return direct.page(sources[index], box)
        except (pdfium.PdfiumError, AttributeError, ZeroDivisionError) as exc:
            log.info("原件第 %d 页直接画不出来：%s", sources[index] + 1, exc)
        # 页面框写坏的，屏幕上改成整页
        image, _ = docs.render_page(src, sources[index], max(size[0], 160))
        return Image.open(io.BytesIO(image)).convert("RGBA").resize(size)

    def redrawn(index):
        """整页画成一张图，原件和笔迹都在里面。"""
        log.warning("第 %d 页整页重画", index + 1)
        over = ink.page(index, boxes[index], clear=True)
        page = over if sources[index] is None else original(index)
        page.alpha_composite(over)
        return Image.alpha_composite(Image.new("RGBA", page.size, "white"), page).convert("RGB")

    def drawing(whole):
        writer = pypdf.PdfWriter(clone_from=str(drawn))
        for index in sorted(whole):
            show(writer, writer.pages[index], redrawn(index), boxes[index])
        made = io.BytesIO()
        writer.write(made)
        return made.getvalue()

    whole = set()
    for _ in range(2):
        pages = [
            {
                "source": None if i in whole else source,
                "drawn": i if source is None or groups[i] or i in whole else None,
                "ink": [trace(stroke, boxes[i]) for stroke in groups[i]],
            }
            for i, source in enumerate(sources)
        ]
        try:
            made = whiteboard_kernel.pdf_export(src.read_bytes(), drawing(whole), pages)
            seen = Seen(made)
            assert len(seen.pdf) == len(boxes)
        except (whiteboard_kernel.KernelError, pdfium.PdfiumError, AssertionError) as exc:
            log.warning("内核拼不了，全部重画：%s", exc)
            made = drawing({i for i, source in enumerate(sources) if source is not None})
            break

        def bad(i):
            scale = min(1, 800 / max(boxes[i]["w"], boxes[i]["h"]))
            try:
                return differs(
                    seen.page(i, boxes[i]), original(i), ink.page(i, boxes[i], clear=True), seen.notes(i), scale
                )
            except (MemoryError, pdfium.PdfiumError) as exc:
                log.info("第 %d 页画不出来：%s", i + 1, exc)
                return True

        written = [i for i, source in enumerate(sources) if source is not None and i not in whole and groups[i]]
        wrong = {i for i in written if bad(i)}
        if not wrong:
            break
        whole |= wrong
    out.write_bytes(made)
    return out


docs.export_pdf = export_pdf


def pytest_collection_modifyitems(items):
    for item in items:
        if hasattr(item.module, "assert_logged_once"):  # Mac 的日志，这里没有
            item.module.assert_logged_once = lambda *_: None
        reason = DIFFERENT.get(item.name) or DIFFERENT.get(item.name.split("[")[0])
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))
