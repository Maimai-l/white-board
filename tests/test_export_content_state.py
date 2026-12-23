"""原件的内容流没有收拾干净：导出的笔迹和原件的内容仍要和屏幕上一样（033 的 B7）。

导出把笔迹接在原件的内容流后面。原件改了坐标系、裁剪，却少写或者多写了 ``Q``，笔迹就跟着缩小、
错位、被裁掉，原件自己的内容也可能变样，而且不报错。

前半是黑盒：导入、写字、导出，和屏幕上的页面图比。后半拿随机拼出来的内容流，逐个像素比。
"""

import base64
import binascii
import io
import random
import time
import zlib

import pytest
from PIL import ImageChops

from tests.test_export import Image, connect, draw, export, make_client, pdf_images, pdfium, pypdf, run
from tests.test_export_odd_pages import (
    BLUE,
    GREEN,
    MEDIA,
    RED,
    area_of,
    assert_page_matches_screen,
    import_pdf,
    page_boxes,
    page_ink,
    raw_pdf,
    screen_page,
    stream,
)
from whiteboard import docs, inkpdf, pagecontent

HALF = b".5 0 0 .5 0 0 cm"  # 改成一半大
FONT = b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold>>"
BLOCK = b"0 0 1 rg 120 120 60 40 re f"  # 蓝块
BIG = b"0 0 1 rg 240 240 120 80 re f"  # 缩成一半以后和 BLOCK 在同一个地方
IMAGE = b"BI /W 9 /H 1 /BPC 8 /CS /G ID 1 q q Q 2 EI"  # 二进制里恰好有 q、Q 的内嵌图片

CONTENTS = {
    # 收拾干净的
    "balanced": b"q " + HALF + b" q " + BIG + b" Q Q",
    "string-with-q": BLOCK + b" BT (q \\) q (Q) q) Tj ET",
    "hex-name-and-comment": BLOCK + b" /q gs <71 51> Tj % q q\n [(q) 3 (Q)] TJ",
    # 少写了 Q
    "one-q-left": b"q " + HALF + b" " + BIG,
    "three-q-left": b"q " + HALF + b" q q " + BIG,
    "scale-then-q": HALF + b" q " + BIG,
    "q-in-strings-too": HALF + b" BT (Q Q) Tj ET q " + BIG,
    "clip-then-q": BLOCK + b" 0 0 200 200 re W n q",
    # 多写了 Q：屏幕上不理它，坐标系还是一半大
    "stray-q-after-scale": HALF + b" Q " + BIG,
    "stray-q-first": b"Q Q " + HALF + b" " + BIG,
    # 没写完
    "path-left-open": BLOCK + b" 0 0 400 600 re",
    "clip-left-open": BLOCK + b" 0 0 200 200 re W",
    "string-left-open": BLOCK + b" (q",
    "array-left-open": BLOCK + b" [1 2",
    "comment-at-the-end": HALF + b" q " + BIG + b" % end",
    # 内嵌图片
    "q-inside-an-image": HALF + b" q " + BIG + b" " + IMAGE,
    "balanced-with-an-image": b"q " + HALF + b" " + BIG + b" Q " + IMAGE,
    "empty": b"",
    # 多余的 Q 后面不再画东西，或者前面还没改过什么：不用整个包起来
    "stray-q-last": HALF + b" q " + BIG + b" Q Q\n Q",
    "stray-q-before-anything": b"% nothing yet\nQ q " + HALF + b" " + BIG + b" Q",
    # 文字对象、标记没有收尾。7 Tr 是拿文字当裁剪范围，ET 才生效
    "text-left-open": BLOCK + b" BT",
    "text-clip-left-open": BLOCK + b" BT 7 Tr (x) Tj",
    "marks-left-open": BLOCK + b" /Span BMC q /Span <</MCID 0>> BDC " + HALF,
    "marks-and-text-crossed": BLOCK + b" q /Span BMC BT Q " + HALF + b" ET EMC EMC",
}


PIXELS = bytes(range(32, 122))  # 30 × 3，8 位灰度；数据里没有 EI
RAW = b"ab EI q Q ( q " * 3  # 数据里就有 EI、q 和左括号的，14 × 3
# 内嵌图片，能不能认出在哪里结束：能认出来的只补 Q，不用整个包起来
INLINE = {
    "raw": b"BI /W 14 /H 3 /BPC 8 /CS /G ID " + RAW + b" EI",
    "raw-long-names": b"BI /Width 14/Height 1/BitsPerComponent 8/ColorSpace/DeviceRGB ID " + RAW + b"\nEI",
    "mask": b"BI /W 9 /H 3 /IM true /D[1 0] ID Q Q Q EI",
    "indexed": b"BI /W 9 /H 3 /BPC 4 /CS [/Indexed /DeviceRGB 1 <000000ffffff>] ID Q EI Q EI Q EI_ EI",
    "flate": b"BI /W 30 /H 3 /BPC 8 /CS /G /F /Fl ID " + zlib.compress(PIXELS) + b" EI",
    "flate-predictor": b"BI /W 29 /H 3 /BPC 8 /CS /G /F /Fl /DP <</Predictor 15/Columns 29>> ID "
    + zlib.compress(b"\0" * 90)
    + b"\nEI",
    "hex": b"BI /W 30 /H 3 /BPC 8 /CS /G /F [/AHx] ID " + binascii.hexlify(PIXELS) + b"> EI",
    "a85-flate": b"BI /W 30 /H 3 /BPC 8 /CS /G /F [/A85 /Fl] ID " + base64.a85encode(zlib.compress(PIXELS)) + b"~> EI",
    "named-colors": b"BI /W 30 /H 3 /BPC 8 /CS /Mine ID " + PIXELS + b" EI",
}
# 写坏的：说不准在哪里结束，整个包起来
INLINE_BROKEN = {
    "too-short": b"BI /W 90 /H 90 /BPC 8 /CS /G ID abc EI",
    "bad-flate": b"BI /W 30 /H 3 /BPC 8 /CS /G /F /Fl ID nonsense EI",
    "no-size": b"BI /BPC 8 /CS /G ID abc EI",
    "never-ends": b"BI /W 1 /H 1 /BPC 8 /CS /G ID a",
}
CONTENTS.update({f"image-{name}": HALF + b" q " + image + b" " + BIG for name, image in INLINE.items()})
CONTENTS.update({f"image-{name}": BLOCK + b" " + image for name, image in INLINE_BROKEN.items()})
# 两张算不出长度的内嵌图片挨得很近：夹在中间的操作符不能当成第一张的数据跳过
PACKED = b"BI /W 2 /H 2 /BPC 8 /CS /G /F /RL ID \x03abcd\x80 EI"
NAMED = b"BI /W 2 /H 2 /BPC 8 /CS /Mine ID \x91\x92\x93\x94 EI"
CLOSE = {
    "close-images-q": HALF + b" " + PACKED + b" q " + PACKED + b" " + BIG,
    "close-images-named-colors": HALF + b" " + NAMED + b" q " + NAMED + b" " + BIG,
    "close-images-text": BLOCK + b" " + PACKED + b" BT 7 Tr (x) Tj " + PACKED,
}
CONTENTS.update(CLOSE)


# 「用 Flate 压缩」的几种写法，都是一个意思
FLATE = {
    "name": b"/Filter/FlateDecode",
    "short-name": b"/Filter/Fl",
    "array": b"/Filter[/FlateDecode]",
    "with-parameters": b"/Filter/FlateDecode/DecodeParms<</Predictor 1>>",
    "null-parameters": b"/Filter[/FlateDecode]/DecodeParms[null]",
    "indirect": b"/Filter 101 0 R",
    "indirect-in-array": b"/Filter[102 0 R]",
}


def damaged(entry, alone=False):
    """标着压缩、其实没压缩的内容流：屏幕上照原始字节读，看得到缩小一半的蓝块。"""
    return raw_pdf(
        MEDIA,
        common=b"/Resources<<>>/Contents" + (b"[100 0 R]" if alone else b"[100 0 R 3 0 R]"),
        content=b"1 g 0 0 9 9 re f",
        more=[
            stream(HALF + b" q " + BIG).replace(b"<<", b"<<" + entry, 1),
            b"[/FlateDecode]",
            b"/FlateDecode",
        ],
    )


def pages_pdf(content, count=1):
    return raw_pdf(*[MEDIA] * count, content=content)


CASES = {
    **{name: pages_pdf(content) for name, content in CONTENTS.items()},
    "streams-balanced": raw_pdf(
        MEDIA,
        content=b"q " + HALF,
        common=b"/Resources<<>>/Contents[3 0 R 100 0 R 101 0 R]",
        more=[stream(b"q " + BIG), stream(b"Q Q")],
    ),
    "streams-leave-q-open": raw_pdf(
        MEDIA,
        content=HALF + b" q",
        common=b"/Resources<<>>/Contents[3 0 R 99 0 R 100 0 R]",
        more=[stream(BIG + b" q")],
    ),
    "streams-with-stray-q": raw_pdf(
        MEDIA, content=HALF + b" Q", common=b"/Resources<<>>/Contents[3 0 R 100 0 R]", more=[stream(BIG)]
    ),
    "streams-one-unreadable": raw_pdf(  # 有一段解不开：别的照常，不能因此整份导不出来
        MEDIA,
        content=b"q " + BIG + b" Q",
        common=b"/Resources<<>>/Contents[3 0 R 100 0 R]",
        more=[stream(b"junk").replace(b"<<", b"<</Filter/JBIG2Decode", 1)],
    ),
    **{  # /Filter 写的不是名字：当成解不开，不能因此整份导不出来
        f"streams-filter-{name}": raw_pdf(
            MEDIA,
            content=b"q " + BIG + b" Q",
            common=b"/Resources<<>>/Contents[3 0 R 100 0 R]",
            more=[stream(b"junk").replace(b"<<", b"<</Filter" + entry, 1)],
        )
        for name, entry in {"dictionary": b"<</A 1>>", "nested-array": b"[[/FlateDecode]]", "number": b" 5"}.items()
    },
    "stream-damaged": raw_pdf(  # 压缩的数据坏了：pypdf 当成空的，pdfium 照着原始字节读，读到没收尾的字符串
        MEDIA,
        common=b"/Resources<<>>/Contents 100 0 R",
        more=[stream(b"not flate (at all").replace(b"<<", b"<</Filter/FlateDecode", 1)],
    ),
    # 几段里有一段的压缩数据坏了（其实没压缩）：屏幕上照原始字节读，看得到蓝块；这一段不能丢
    "streams-one-damaged": raw_pdf(
        MEDIA,
        common=b"/Resources<<>>/Contents[100 0 R 3 0 R]",
        content=HALF + b" Q 1 g 0 0 9 9 re f",
        more=[stream(BLOCK).replace(b"<<", b"<</Filter/FlateDecode", 1)],
    ),
    **{f"streams-damaged-{name}": damaged(entry) for name, entry in FLATE.items()},
    **{f"stream-damaged-{name}": damaged(entry, alone=True) for name, entry in FLATE.items()},
    "streams-one-empty": raw_pdf(  # 压缩过的空内容不算坏
        MEDIA,
        common=b"/Resources<<>>/Contents[3 0 R 100 0 R]",
        content=BLOCK,
        more=[stream(zlib.compress(b"")).replace(b"<<", b"<</Filter/FlateDecode", 1)],
    ),
    "layer-left-open": raw_pdf(  # 图层关着，标记没有收尾：笔迹不能跟着隐藏
        MEDIA,
        root=b"/OCProperties<</OCGs[100 0 R]/D<</OFF[100 0 R]/Order[100 0 R]>>>>",
        common=b"/Resources<</Properties<</L 100 0 R>>>>/Contents 3 0 R",
        content=BLOCK + b" /OC /L BDC 0 1 1 rg 200 200 90 90 re f",
        more=[b"<</Type/OCG/Name(L)>>"],
    ),
    "stream-cut-off": raw_pdf(  # 压缩的数据只剩一个头，什么都解不出来
        MEDIA,
        common=b"/Resources<<>>/Contents[3 0 R 100 0 R]",
        content=BLOCK,
        more=[stream(zlib.compress(BIG)[:2]).replace(b"<<", b"<</Filter/FlateDecode", 1)],
    ),
    "no-streams": raw_pdf(MEDIA, common=b"/Resources<<>>/Contents[]"),
    "no-contents": raw_pdf(MEDIA, common=b"/Resources<<>>"),
    "contents-missing-object": raw_pdf(MEDIA, common=b"/Resources<<>>/Contents 99 0 R"),
    "resources-null": raw_pdf(MEDIA, common=b"/Resources null/Contents 3 0 R", content=HALF + b" q " + BIG),
    "resources-missing": raw_pdf(MEDIA, common=b"/Contents 3 0 R", content=HALF + b" Q " + BIG),
    "resources-inherited": raw_pdf(
        MEDIA, common=b"/Contents 3 0 R", tree=b"/Resources<</ExtGState<</G<</ca 1>>>>>>", content=b"/G gs Q " + BLOCK
    ),
    "rotated-page": raw_pdf(MEDIA + b"/CropBox[20 30 700 500]/Rotate 90", content=HALF + b" Q q " + BIG),
}


@pytest.mark.parametrize("name", CASES)
def test_ink_is_not_moved_by_what_the_page_left_behind(tmp_path, name):
    """导入、写两笔、导出 PDF：两笔的位置和原件的内容都和屏幕上一样。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, CASES[name])
            ws, _ = await connect(client, board=board_id)
            (box,) = await page_boxes(client, board_id)
            await draw(ws, page_ink("s", box))
            pdf = await export(client, board_id, format="pdf")
            assert pdf.status == 200, await pdf.text()
            screen = await screen_page(client, board_id, 0, box[2])
            body = await pdf.read()
            await ws.close()
        return screen, body

    screen, body = run(main())
    (exported,) = pdf_images(body)
    assert_page_matches_screen(exported, screen, name)


@pytest.mark.parametrize("content", [HALF + b" q " + BIG, HALF + b" Q " + BIG], ids=["q-left", "stray-q"])
def test_pages_that_share_one_content_stream_stay_apart(tmp_path, content):
    """几页用同一个内容流，只在其中两页上写了字：每一页都和屏幕上一样，没写字的那页也不变。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, pages_pdf(content, count=3))
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            for index in (0, 2):
                await draw(ws, page_ink(f"p{index}", boxes[index]))
            screens = [await screen_page(client, board_id, i, box[2]) for i, box in enumerate(boxes)]
            pdf = await export(client, board_id, format="pdf")
            assert pdf.status == 200, await pdf.text()
            body = await pdf.read()
            await ws.close()
        return screens, body

    screens, body = run(main())
    images = pdf_images(body)
    for index in (0, 2):
        assert_page_matches_screen(images[index], screens[index], f"第 {index + 1} 页")
    assert area_of(images[1], RED) is None and area_of(images[1], GREEN) is None
    assert area_of(images[1], BLUE) == area_of(images[0], BLUE)


def export_one(tmp_path, data, strokes=None):
    source, out = tmp_path / "in.pdf", tmp_path / "out.pdf"
    source.write_bytes(data)
    docs.export_pdf(source, page_ink("s", (0, 0, 400, 600)) if strokes is None else strokes, out)
    return out.read_bytes()


def test_a_tidy_page_keeps_its_streams_as_they_are(tmp_path):
    """收拾干净的页（绝大多数 PDF）：原来的内容流还是页面的内容流，只是前后各多一个 q、Q，没有多包一层。"""
    page = pypdf.PdfReader(io.BytesIO(export_one(tmp_path, CASES["streams-balanced"]))).pages[0]
    streams = [item.get_object().get_data().strip() for item in page["/Contents"]]
    assert streams[:-1] == [b"q", b"q " + HALF, b"q " + BIG, b"Q Q", b"Q"]
    assert "/XObject" not in page["/Resources"]


WRAPPED = {"stray-q-after-scale", "string-left-open", "array-left-open"}


@pytest.mark.parametrize("name", CONTENTS)
def test_only_pages_that_cannot_be_closed_are_wrapped(tmp_path, name):
    """能补上收尾的就补，原来的内容流还是页面自己的；包起来的只有说不准怎么收尾的。"""
    page = pypdf.PdfReader(io.BytesIO(export_one(tmp_path, pages_pdf(CONTENTS[name])))).pages[0]
    wrapped = name in WRAPPED or name in CLOSE or name.removeprefix("image-") in INLINE_BROKEN
    assert ("/XObject" in page["/Resources"]) is wrapped
    if not wrapped:
        assert page["/Contents"][1].get_object().get_data().strip() == CONTENTS[name].strip()


def marked_text(data):
    """页面自己的内容里（不进表单找）每个标记编号画的字：读屏软件就是按编号找到标题、正文的。"""
    raw = pdfium.raw
    pdf = pdfium.PdfDocument(data)
    page, found = pdf[0], {}
    text = page.get_textpage()
    for obj in page.get_objects(max_depth=1):
        number = raw.FPDFPageObj_GetMarkedContentID(obj)
        if number >= 0 and obj.type == raw.FPDF_PAGEOBJ_TEXT:
            left, bottom, right, top = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
            found[number] = text.get_text_bounded(left - 1, bottom - 1, right + 1, top + 1).strip()
    text.close()
    page.close()
    pdf.close()
    return found


def test_a_tagged_page_with_an_inline_image_keeps_its_tags(tmp_path):
    """带无障碍标签的页：标签指的是页面自己的内容，包进表单以后读屏软件就读不到了。"""
    content = (
        b"/H1 <</MCID 0>> BDC BT /F1 30 Tf 100 400 Td (Heading) Tj ET EMC "
        b"/P <</MCID 1>> BDC BT /F1 20 Tf 100 300 Td (Body text) Tj ET EMC " + INLINE["raw"]
    )
    data = raw_pdf(
        MEDIA + b"/StructParents 0",
        root=b"/MarkInfo<</Marked true>>/StructTreeRoot 101 0 R",
        common=b"/Resources<</Font<</F1 100 0 R>>>>/Contents 3 0 R",
        content=content,
        more=[
            FONT,
            b"<</Type/StructTreeRoot/K 102 0 R/ParentTree<</Nums[0[103 0 R 104 0 R]]>>>>",
            b"<</Type/StructElem/S/Document/P 101 0 R/K[103 0 R 104 0 R]>>",
            b"<</Type/StructElem/S/H1/P 102 0 R/Pg 10 0 R/K 0>>",
            b"<</Type/StructElem/S/P/P 102 0 R/Pg 10 0 R/K 1>>",
        ],
    )
    assert marked_text(export_one(tmp_path, data)) == marked_text(data) == {0: "Heading", 1: "Body text"}


def test_an_annotation_still_finds_its_font_on_a_wrapped_page(tmp_path):
    """批注的外观自己没写资源，字体要到页面上找：页面整个包起来以后，资源不能只剩那个表单。"""
    look = stream(b"BT /F1 40 Tf 100 200 Td (Annot) Tj ET").replace(
        b"<<", b"<</Type/XObject/Subtype/Form/BBox[0 0 400 600]", 1
    )
    data = raw_pdf(
        MEDIA + b"/Annots[101 0 R]",
        common=b"/Resources<</Font<</F1 100 0 R>>>>/Contents 3 0 R",
        content=HALF + b" Q " + BIG,
        more=[FONT, b"<</Type/Annot/Subtype/Stamp/F 4/Rect[0 0 400 600]/AP<</N 102 0 R>>>>", look],
    )
    exported = export_one(tmp_path, data)
    page = pypdf.PdfReader(io.BytesIO(exported)).pages[0]
    assert "/F1" in page["/Resources"]["/Font"] and "/WBpage" in page["/Resources"]["/XObject"]
    # 批注的字在 y 370–400；笔迹在 y 90 和 150–270
    before, after = [pdf_images(d)[0].crop((90, 350, 390, 420)) for d in (data, exported)]
    assert before.getextrema()[0][0] < 50, "原件里本来就看不见"
    assert ImageChops.difference(before, after).getbbox() is None


def test_a_page_that_opens_only_once_can_be_imported(tmp_path):
    """对象编号撞了的文件：pdfium 第二次打开同一页会失败。整份照常导入，别的页照常能写字、导出图片。"""
    junk = b"<</Length 5>>\nstream\nq Q  \nendstream"
    data = raw_pdf(*[MEDIA] * 95, more=[junk] * 3)

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            await draw(ws, page_ink("s", boxes[0]))
            png = await export(client, board_id, format="png", dpi=72, select=[0])
            await ws.close()
            return len(boxes), Image.open(io.BytesIO(await png.read())).convert("RGB")

    count, image = run(main())
    assert count == 95 and area_of(image, RED) is not None


def test_a_page_that_never_opens_is_named(tmp_path):
    data = raw_pdf(MEDIA, MEDIA).replace(b"/Kids[10 0 R 11 0 R]", b"/Kids[10 0 R 99 0 R]")

    async def main():
        async with make_client(tmp_path) as (client, _app):
            response = await client.post("/api/doc?name=odd.pdf", data=data)
            return response.status, await response.text()

    status, text = run(main())
    assert status == 400 and "第 2 页" in text


def test_a_large_drawing_is_scanned_in_one_go(monkeypatch):
    """图纸里几百万个画线的操作符：成片跳过，不一个个拿出来看（那样 300 页的图纸导出要多半分钟）。"""
    calls = []
    real = pagecontent._MARK

    class Counting:
        def search(self, *args):
            calls.append(args[1])
            return real.search(*args)

    monkeypatch.setattr(pagecontent, "_MARK", Counting())
    drawing = b"q\n" + b"10.5 20 m 300 400.25 l S\n" * 20000 + b"1 2 3 4 re f\nQ\n"
    assert pagecontent.ending(drawing).tidy
    assert len(calls) == 3
    calls.clear()  # 文字多的页：一长串 TJ 一次跳过
    text = b"BT\n" + b"1 0 0 1 9 9 Tm [(He\\)llo)-20(w q)3<51>]TJ\n" * 1000 + b"ET\n"
    assert pagecontent.ending(text).tidy
    assert len(calls) < 10


def test_scanning_hostile_content_takes_no_longer():
    """故意写得让正则反复试的内容：步数跟着长度走，不会成倍地涨（涨的话这里永远跑不完）。"""
    for piece in (
        b"/a1",
        b"/a1 ",
        b"1 ",
        b"Td",
        b"Td 1",
        b"(a)/a1 ",
        b"[(a)1 ",
        b"(\\",
        b"[<1>",
        b"(a",
        b"<",
        b"BI /W 1 ",
        b"m ",
    ):
        pagecontent.ending(b"(x)" + piece * 3000 + b"!")
        pagecontent.ending(b"BI " + piece * 3000 + b"!")


def test_closing_what_was_never_opened_takes_no_longer():
    """几十万个没收尾的记号，再来几十万个收不到东西的收尾：以前每个都从头找一遍，几百 KB 的内容要几十秒。"""
    start = time.process_time()
    for opening, closing in ((b"q ", b"EMC "), (b"/a BMC ", b"ET "), (b"/a BMC ", b"BT ET "), (b"BT /a BMC ", b"BT ")):
        pagecontent.ending(opening * 100_000 + closing * 100_000)
    assert time.process_time() - start < 20  # 现在一共不到一秒，以前每一种都要一分钟以上


def test_what_is_open_is_closed_from_the_inside_out():
    ending = pagecontent.ending(b"q /a BMC BT q /b BMC Q ET q BT EMC")
    assert ending.after.split() == [b"ET", b"Q", b"EMC", b"Q", b"Q"]


def test_a_page_wrapped_once_is_not_wrapped_again(tmp_path):
    """导出的文件再导入、再写字、再导出：原件的内容还在，不会越包越多层。"""
    once = export_one(tmp_path, CASES["stray-q-after-scale"])
    twice = export_one(tmp_path, once)
    images = [pdf_images(data)[0] for data in (once, twice)]
    for color in (RED, GREEN, BLUE):
        assert area_of(images[0], color) == area_of(images[1], color) != None  # noqa: E711
    page = pypdf.PdfReader(io.BytesIO(twice)).pages[0]
    assert list(page["/Resources"]["/XObject"]) == ["/WBpage"]


# ------------------------------------------------------------------ 随机拼的内容流

SNIPPETS = [
    *[b"q"] * 5,
    *[b"Q"] * 5,
    b"1 0 0 1 15 -10 cm",
    b".8 0 0 .8 0 0 cm",
    b"0 0 380 560 re W n",
    b"0 0 1 rg",
    b"0 .5 1 rg",
    b"60 80 50 40 re f",
    b"150 60 40 70 re f",
    b"200 100 m 260 160 l 300 90 l f",
    b"(q Q (Q) \\( q) Tj",
    b"[(Q) 5 <51> (q)] TJ",
    b"[(q (Q) \\) q)-1.5<71>] TJ",
    b"[(q) Q] TJ",
    b"((q) Q) Tj",
    b"<</K[/q (Q)]>> pop",
    b"/q gs",
    b"% Q Q q\n",
    b"%q\r",
    IMAGE,
    *INLINE.values(),
    *INLINE_BROKEN.values(),
    b"/Span BMC",
    b"/Span <</MCID 3>> BDC",
    b"EMC",
    b"Qq",
    b"q1",
    b"(Q",
    b"[ q",
    b"BT",
    b"ET",
    b"7 Tr",
    b"n",
    b"30 30 30 30 re",
]


def test_random_content_exports_as_the_screen_draws_it(tmp_path):
    """随机拼的内容流：没有笔迹的地方，导出和原件渲染出来逐个像素一样；笔迹和画在白纸上的逐个像素一样。"""
    rng = random.Random(7)
    (ink,) = pdf_images(export_one(tmp_path, pages_pdf(b"")))
    white = Image.new("RGB", ink.size, "#ffffff")
    touched = ImageChops.difference(ink, white).convert("L").point(lambda v: 255 if v else 0)
    solid = ImageChops.lighter(
        *[
            ImageChops.difference(ink, Image.new("RGB", ink.size, c)).convert("L").point(lambda v: 0 if v else 255)
            for c in (RED, GREEN)
        ]
    )
    kinds = {"包起来": 0, "不用补": 0, "补上": 0}
    for number in range(400):
        content = rng.choice([b" ", b"\n"]).join(rng.choice(SNIPPETS) for _ in range(rng.randint(1, 14)))
        data = pages_pdf(content)
        (screen,) = pdf_images(data)
        (exported,) = pdf_images(export_one(tmp_path, data))
        kept = Image.composite(exported, screen, touched)
        assert ImageChops.difference(exported, kept).getbbox() is None, (number, content, "原件的内容变了")
        placed = Image.composite(ink, exported, solid)
        assert ImageChops.difference(exported, placed).getbbox() is None, (number, content, "笔迹不在原处")
        ending = pagecontent.ending(content)
        kinds["包起来" if ending is None else "不用补" if ending.tidy else "补上"] += 1
    assert min(kinds.values()) > 20, kinds  # 三种都碰到了
