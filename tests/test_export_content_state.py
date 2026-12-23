"""原件的内容流没有收拾干净：导出的笔迹和原件的内容仍要和屏幕上一样（033 的 B7）。

导出把笔迹接在原件的内容流后面。原件改了坐标系、裁剪，却少写或者多写了 ``Q``，笔迹就跟着缩小、
错位、被裁掉，原件自己的内容也可能变样，而且不报错。

前半是黑盒：导入、写字、导出，和屏幕上的页面图比。后半拿随机拼出来的内容流，逐个像素比。
"""

import io
import random

import pytest

from tests.test_export import Image, connect, draw, export, make_client, pdf_images, pypdf, run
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
from whiteboard import docs, inkpdf

HALF = b".5 0 0 .5 0 0 cm"  # 改成一半大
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
}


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
    "stream-damaged": raw_pdf(  # 压缩的数据坏了：pypdf 当成空的，pdfium 照着原始字节读，读到没收尾的字符串
        MEDIA,
        common=b"/Resources<<>>/Contents 100 0 R",
        more=[stream(b"not flate (at all").replace(b"<<", b"<</Filter/FlateDecode", 1)],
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
    b"<</K[/q (Q)]>> pop",
    b"/q gs",
    b"% Q Q q\n",
    b"%q\r",
    IMAGE,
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
    from PIL import ImageChops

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
    kinds = {None: 0, 0: 0, 1: 0}
    for number in range(400):
        content = rng.choice([b" ", b"\n"]).join(rng.choice(SNIPPETS) for _ in range(rng.randint(1, 14)))
        data = pages_pdf(content)
        (screen,) = pdf_images(data)
        (exported,) = pdf_images(export_one(tmp_path, data))
        kept = Image.composite(exported, screen, touched)
        assert ImageChops.difference(exported, kept).getbbox() is None, (number, content, "原件的内容变了")
        placed = Image.composite(ink, exported, solid)
        assert ImageChops.difference(exported, placed).getbbox() is None, (number, content, "笔迹不在原处")
        unclosed = inkpdf.unclosed_states(content)
        kinds[unclosed if unclosed is None else min(unclosed, 1)] += 1
    assert min(kinds.values()) > 20, kinds  # 干净的、少 Q 的、要包起来的都碰到了
