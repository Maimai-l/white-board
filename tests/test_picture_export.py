"""图片怎么导出：PDF 和 PNG 里的位置、裁剪、旋转、先后，和屏幕上一致（屏幕那边在 e2e/test_pictures.py）。"""

from __future__ import annotations

import io
import zipfile

import pytest
from picture_help import BLUE, GREEN, RED, YELLOW, encoded, near, picture, premultiplied_grey, quarters
from PIL import Image

from inksync import models as ink_models
from whiteboard import docs, export, models, picturepdf
from whiteboard.store import BoardStore

pdfium = pytest.importorskip("pypdfium2")
pypdf = pytest.importorskip("pypdf")

FRAME = {"x": 0, "y": 0, "w": 400, "h": 400, "paper": [472, 472], "margin": 36}
GREY = tuple(int(picturepdf.MISSING[at : at + 2], 16) for at in (1, 3, 5))
WHITE, BLACK = (255, 255, 255), (0, 0, 0)
FORMATS = ["png", "pdf"]


@pytest.fixture
def store(tmp_path):
    return BoardStore(tmp_path)


def cleaned(*raw):
    strokes = [ink_models.sanitize_stroke(stroke) for stroke in raw]
    assert None not in strokes
    return [{**stroke, "n": at} for at, stroke in enumerate(strokes)]


def painted(store, strokes, fmt, meta=None, path=None, page=0, **options):
    """导出，返回按白板坐标取颜色的函数和文件内容。白板坐标的一个单位是两个像素。"""
    given = {"background": False, "format": fmt, **options}
    if meta is None:
        meta, given = models.new_board_meta("b", {}), {"frames": [FRAME], **given}
    if fmt == "png":
        given |= {"dpi": 144, "select": [page]}
    strokes = picturepdf.attach(cleaned(*strokes), store.pictures)
    body = export.export(meta, strokes, export.parse_options(given), path).body
    if fmt == "png":
        image = Image.open(io.BytesIO(body))
        paper = Image.new("RGBA", image.size, WHITE)
        paper.alpha_composite(image.convert("RGBA"))
        image = paper.convert("RGB")
    else:
        image = pdfium.PdfDocument(body)[page].render(scale=2).to_pil().convert("RGB")
    margin = 0 if path is not None else 36
    return lambda x, y: image.getpixel((round((x + margin) * 2), round((y + margin) * 2))), body


def corners(at, x0, y0, x1, y1):
    """框里四个角附近的颜色：左上、右上、左下、右下。"""
    inset_x, inset_y = (x1 - x0) / 8, (y1 - y0) / 8
    return [at(x, y) for y in (y0 + inset_y, y1 - inset_y) for x in (x0 + inset_x, x1 - inset_x)]


def images_in(body):
    """PDF 里一共放了几张图（按对象数，不按用了几次），透明度的那一层不算。"""
    reader = pypdf.PdfReader(io.BytesIO(body))
    found = set()
    for number in range(1, reader.trailer["/Size"]):
        item = reader.get_object(number)
        if hasattr(item, "get") and item.get("/Subtype") == "/Image" and item.get("/Type") == "/XObject":
            found.add(number)
            if "/SMask" in item:
                found.discard(item.raw_get("/SMask").idnum)
    return [number for number in found if not is_mask(reader, number)]


def is_mask(reader, number):
    return any(
        hasattr(item, "raw_get") and "/SMask" in item and getattr(item.raw_get("/SMask"), "idnum", None) == number
        for item in (reader.get_object(n) for n in range(1, reader.trailer["/Size"]))
    )


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("kind", ["PNG", "JPEG"])
def test_a_picture_is_exported_where_it_was_put(store, fmt, kind):
    src = store.pictures.add(encoded(quarters(), kind))["src"]
    at, _ = painted(store, [picture(src)], fmt)
    for got, color in zip(corners(at, 100, 100, 300, 200), (RED, GREEN, BLUE, YELLOW)):
        assert near(got, color)
    for x, y in ((90, 150), (310, 150), (200, 90), (200, 210)):
        assert at(x, y) == WHITE


TURNED = [
    (RED, GREEN, BLUE, YELLOW),
    (BLUE, RED, YELLOW, GREEN),
    (YELLOW, BLUE, GREEN, RED),
    (GREEN, YELLOW, RED, BLUE),
]


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("rot", range(4))
def test_turning_is_clockwise(store, fmt, rot):
    src = store.pictures.add(encoded(quarters()))["src"]
    one = picture(src, rot=rot)
    at, _ = painted(store, [one], fmt)
    for got, color in zip(corners(at, *(one["p"][i] for i in (0, 1, 3, 4))), TURNED[rot]):
        assert near(got, color)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("rot", range(4))
def test_what_was_cut_off_is_not_shown_and_the_rest_stays_put(store, fmt, rot):
    """裁掉左边一半：剩下绿和黄，框外什么都没有。"""
    src = store.pictures.add(encoded(quarters()))["src"]
    one = picture(src, crop=(200, 0, 0, 0), rot=rot)
    x0, y0, x1, y1 = (one["p"][i] for i in (0, 1, 3, 4))
    at, _ = painted(store, [one], fmt)
    left = [
        (GREEN, GREEN, YELLOW, YELLOW),
        (YELLOW, GREEN, YELLOW, GREEN),
        (YELLOW, YELLOW, GREEN, GREEN),
        (GREEN, YELLOW, GREEN, YELLOW),
    ]
    for got, color in zip(corners(at, x0, y0, x1, y1), left[rot]):
        assert near(got, color)
    for x, y in ((x0 - 5, 150), (x1 + 5, 150), (110, y0 - 5), (110, y1 + 5)):
        assert at(x, y) == WHITE


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("turn", range(2, 9))
def test_a_photo_taken_sideways_is_exported_upright(store, fmt, turn):
    T = Image.Transpose
    back = [
        None,
        None,
        T.FLIP_LEFT_RIGHT,
        T.ROTATE_180,
        T.FLIP_TOP_BOTTOM,
        T.TRANSPOSE,
        T.ROTATE_90,
        T.TRANSVERSE,
        T.ROTATE_270,
    ]
    exif = Image.Exif()
    exif[0x0112] = turn
    src = store.pictures.add(encoded(quarters().transpose(back[turn]), "JPEG", exif=exif, quality=95))["src"]
    at, _ = painted(store, [picture(src, crop=(0, 50, 0, 0))], fmt)
    for got, color in zip(corners(at, 100, 100, 300, 175), (RED, GREEN, BLUE, YELLOW)):
        assert near(got, color)


@pytest.mark.parametrize("fmt", FORMATS)
def test_pictures_are_under_the_ink_and_later_ones_on_top(store, fmt):
    """笔迹写在图片之前也在上面；后放的图片盖住先放的，不盖笔迹；半透明的地方看得见下面。"""
    first = store.pictures.add(encoded(quarters(colors=(RED,) * 4)))["src"]
    second = store.pictures.add(
        encoded(quarters(200, 200, "RGBA", ((*BLUE, 255), (*BLUE, 255), (0, 0, 0, 0), (0, 0, 0, 0))))
    )["src"]
    ink = {"id": "ink", "tool": "marker", "color": "#000000", "w": 10, "p": [80, 120, 1, 320, 120, 1]}
    strokes = [ink, picture(first), picture(second, (200, 200), (150, 100), picture_id="pic2")]
    at, _ = painted(store, strokes, fmt)
    assert near(at(110, 150), RED) and near(at(170, 135), BLUE) and near(at(170, 175), RED)
    for x in (90, 110, 170, 310):
        assert near(at(x, 120), BLACK), x


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_highlighter_over_a_picture_is_blended_with_it(store, fmt):
    src = store.pictures.add(encoded(quarters(colors=(BLUE,) * 4)))["src"]
    marker = {"id": "ink", "tool": "highlighter", "color": "#ffe14d", "w": 24, "p": [80, 150, 1, 320, 150, 1]}
    at, _ = painted(store, [picture(src), marker], fmt)
    assert at(200, 150)[2] < 200 and at(200, 150)[0] <= BLUE[0] + 6, "荧光笔和图片取深的，不把图片盖黄"


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_picture_whose_file_is_gone_or_broken_is_a_grey_box_of_the_same_size(store, fmt, caplog):
    broken = store.pictures.add(encoded(quarters()))["src"]
    store.pictures.path(broken).write_bytes(b"\x89PNG\r\n\x1a\nbroken")
    at, _ = painted(store, [picture("0" * 40), picture(broken, at=(100, 250), picture_id="b")], fmt)
    for y in (100, 250):
        assert corners(at, 100, y, 300, y + 100) == [GREY] * 4
        assert at(90, y + 50) == WHITE and at(310, y + 50) == WHITE
    assert "的文件不在" in caplog.text and "读不出来" in caplog.text


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_grey_picture_with_premultiplied_transparency_is_exported(store, fmt):
    src = store.pictures.add(premultiplied_grey())["src"]
    at, _ = painted(store, [picture(src, (64, 64), scale=2)], fmt)
    assert at(150, 150) not in (WHITE, GREY)


@pytest.mark.parametrize("fmt", FORMATS)
def test_whatever_goes_wrong_with_one_picture_the_rest_is_exported(store, fmt, monkeypatch, caplog):
    src = store.pictures.add(encoded(quarters()))["src"]

    real = picturepdf.docproc.call

    def broken(op, *args, **kwargs):
        if op == "picture_embed":
            raise RuntimeError("MemoryError()")
        return real(op, *args, **kwargs)

    monkeypatch.setattr(picturepdf.docproc, "call", broken)
    line = {"id": "ink", "tool": "marker", "color": "#000000", "w": 20, "p": [110, 300, 1, 290, 300, 1]}
    at, _ = painted(store, [picture(src), line], fmt)
    assert corners(at, 100, 100, 300, 200) == [GREY] * 4 and near(at(200, 300), BLACK)
    assert "导出成灰框" in caplog.text


def test_one_picture_used_many_times_is_in_the_pdf_once(store):
    body = encoded(quarters(), "JPEG")
    src = store.pictures.add(body)["src"]
    strokes = [picture(src, at=(20 * n, 30 * n), picture_id=f"p{n}", rot=n % 4) for n in range(8)]
    frames = [FRAME, {**FRAME, "x": 100}, {**FRAME, "y": 100}]
    _, made = painted(store, strokes, "pdf", frames=frames)
    assert len(images_in(made)) == 1
    assert body in made, "JPEG 原样放进去，不重新压缩"


def test_a_photo_keeps_its_colour_profile(store):
    profile = b"\0" * 16 + b"RGB " + b"\0" * 200
    src = store.pictures.add(encoded(quarters(), "JPEG", icc_profile=profile))["src"]
    _, made = painted(store, [picture(src)], "pdf")
    reader = pypdf.PdfReader(io.BytesIO(made))
    image = reader.pages[0]["/Resources"]["/XObject"][f"/WBp{src[:24]}"]
    assert image["/ColorSpace"][0] == "/ICCBased"
    assert image["/ColorSpace"][1].get_object().get_data() == profile


# ---------------------------------------------------------------- 文档板


def pdf_board(store, sources=None, pages=2):
    """两页 300 × 400 的 PDF；``sources`` 里的 None 是加的空白页。"""
    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(300, 400)
    buffer = io.BytesIO()
    writer.write(buffer)
    prepared = store.prepare_doc(buffer.getvalue(), "a.pdf")
    if sources is not None:
        prepared["info"] = {**prepared["info"], "pages": [{"w": 300, "h": 400}] * len(sources), "src": sources}
        if not isinstance(docs.probe(store.doc_path(prepared["id"]))["pages"][0], dict):
            prepared["info"]["pages"] = [[300, 400]] * len(sources)
    meta = store.doc_meta(prepared)
    return meta, store.doc_path(meta["id"]), docs.layout(models.doc_of(meta)["pages"])


@pytest.mark.parametrize("fmt", FORMATS)
def test_only_the_part_on_its_own_page_is_exported(store, fmt):
    """图片横在页缝上：归中间落在的那一页，伸出去的部分两页上都没有。"""
    src = store.pictures.add(encoded(quarters(200, 200, colors=(RED,) * 4)))["src"]
    meta, path, boxes = pdf_board(store)
    first, second = boxes
    bottom = first["y"] + first["h"]
    one = picture(src, (200, 200), (first["x"] + 250, bottom - 60), 0.5)
    top, _ = painted(store, [one], fmt, meta, path)
    assert near(top(270, 370), RED) and top(240, 370) == WHITE
    after, _ = painted(store, [one], fmt, meta, path, page=1)
    assert after(270, 5) == WHITE, "伸到下一页的部分不画"


def test_a_picture_on_every_kind_of_page_of_a_document_is_in_the_pdf_once(store):
    src = store.pictures.add(encoded(quarters()))["src"]
    meta, path, boxes = pdf_board(store, sources=[0, None, 1, None])
    strokes = [picture(src, at=(box["x"] + 50, box["y"] + 50), picture_id=f"p{n}") for n, box in enumerate(boxes)]
    for select in (None, [1, 2]):
        _, made = painted(store, strokes, "pdf", meta, path, **({"select": select} if select else {}))
        document = pdfium.PdfDocument(made)
        assert len(document) == (4 if select is None else 2)
        for page in document:
            shown = page.render(scale=1).to_pil().convert("RGB")
            hits = sum(near(pixel, RED) for pixel in shown.getdata())
            assert hits > 3000, "每一页上都有"
        assert len(images_in(made)) == 1


def test_pictures_on_an_image_board_are_exported_with_the_original(store):
    src = store.pictures.add(encoded(quarters(colors=(BLUE,) * 4)))["src"]
    prepared = store.prepare_doc(encoded(quarters(600, 600, colors=(YELLOW,) * 4)), "a.png")
    meta = store.doc_meta(prepared)
    path = store.doc_path(meta["id"])
    for fmt in FORMATS:
        options = export.parse_options({"format": fmt, **({"select": [0]} if fmt == "png" else {})})
        body = export.export(meta, picturepdf.attach(cleaned(picture(src)), store.pictures), options, path).body
        image = (
            Image.open(io.BytesIO(body)).convert("RGB")
            if fmt == "png"
            else pdfium.PdfDocument(body)[0].render(scale=1).to_pil().convert("RGB")
        )
        assert near(image.getpixel((200, 150)), BLUE) and near(image.getpixel((400, 400)), YELLOW), fmt


def test_every_page_of_a_zip_shows_its_pictures(store):
    src = store.pictures.add(encoded(quarters(colors=(RED,) * 4)))["src"]
    strokes = picturepdf.attach(cleaned(picture(src)), store.pictures)
    options = export.parse_options({"format": "zip", "frames": [FRAME, {**FRAME, "x": 1000}]})
    body = export.export(models.new_board_meta("b", {}), strokes, options).body
    archive = zipfile.ZipFile(io.BytesIO(body))
    red = [
        any(near(p, RED) for p in Image.open(archive.open(name)).convert("RGB").getdata())
        for name in archive.namelist()
    ]
    assert red == [True, False]
