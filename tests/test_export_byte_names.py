"""名字不是 UTF-8 编码的、写法特别的 PDF，导出后和屏幕上一样（033 的 B24）。

资源（图片、字体……）的名字写在两个地方：资源表里登记，内容流里用。导出时资源表重新写过，内容流原样搬，两边的名字
要还对得上。这里每个名字放在每个会用到名字的地方，都导入、写字、导出，再和屏幕比。
"""

import io

import pytest

from tests.test_export import pypdf
from tests.test_export_left_out import document, insides, secrets
from tests.test_export_needed import ALL, DRAW, FONT, IMAGE, IMAGES, LETTER, PAGE, TEXT, WITH_FORM, glyphs, image
from tests.test_export_odd_pages import stream
from tests.test_export_over_annotations import both_views, form
from tests.test_export_partial_form import assert_same_picture, exported

WAYS = {"whole": (None, None, [0, 1, 2]), "first": (None, [0], [0])}
GBK = b"/\xbb\xad"
NAMES = {
    "gbk": GBK,
    "gbk-escaped": b"/#bb#AD",
    "latin-1": b"/caf\xe9",
    "utf-8": "/画".encode(),
    "utf-8-with-byte-80": "/图一".encode()[:4] + "一".encode(),  # pdfium 把 0x80 当成空格
    "neither": b"/a\x85\xa0b",
    "byte-ff": b"/a\xffb",
    "byte-ff-first": b"/\xffa",
    "space": b"/A#20B",
    "hash": b"/A#23B",
    "bracket": b"/A#28#2FB",
    "slash-first": b"/#2Fq1",
    "hash-at-the-end": b"/A#1",
    "hash-without-digits": b"/A#zz",
    "vertical-tab": b"/A\x0bB",
    "zero-byte-after-it": b"/A\x00",
}


def assert_like_the_screen(body, screens):
    for page, screen in enumerate(screens):
        assert_same_picture(both_views(body, page)[1], screen, f"第 {page + 1} 页")


def look(content, extra=b""):
    """第 1 页的一个批注，外观是 122 号。"""
    return b"<</Type/Annot/Subtype/Stamp/F 4/Rect[100 200 300 400]/AP<</N 122 0 R>>>>", form(content, extra)


PLACES = {
    "page": {"resources": IMAGES, "content": DRAW, "more": [IMAGE]},
    "form": {
        "resources": WITH_FORM,
        "content": b"/Fm Do\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Resources<</XObject<</Need 120 0 R>>>>")],
    },
    "annotation": {
        "resources": IMAGES,
        "first": b" 121 0 R",
        "more": [
            IMAGE,
            *look(b"q 90 0 0 90 10 10 cm /Need Do Q", b"/BBox[0 0 100 100]/Resources<</XObject<</Need 120 0 R>>>>"),
        ],
    },
    "font": {"resources": IMAGES, "fonts": b"/Need 120 0 R", "content": TEXT.replace(b"/G", b"/Need"), "more": [FONT]},
    "font-of-drawings": {
        "resources": IMAGES,
        "fonts": b"/T 121 0 R",
        "content": LETTER,
        "more": [IMAGE, *(part.replace(b"/a", b"/Need") if b"/Type3" in part else part for part in glyphs())],
    },
    "opacity": {
        "resources": IMAGES + b"/ExtGState<</Need<</ca .2>>>>",
        "content": b"/Need gs 1 0 0 rg 100 200 200 200 re f\n",
        "more": [IMAGE],
    },
    "colour": {
        "resources": IMAGES + b"/ColorSpace<</Need[/Indexed/DeviceRGB 1 <0000FF00FF00>]>>",
        "content": b"/Need cs 1 sc 100 200 200 200 re f\n",
        "more": [IMAGE],
    },
    "colour-of-an-image": {
        "resources": ALL[:-2] + b"/Pic 120 0 R>>/ColorSpace<</Need[/Indexed/DeviceRGB 1 <0000FF00FF00>]>>",
        "content": b"q 200 0 0 200 100 200 cm /Pic Do Q\n",
        "more": [image(b"/Need", b"\x01" * 4)],
    },
    # 藏起来的图层：名字对不上就会显示出来
    "layer": {
        "resources": IMAGES + b"/Properties<</Need 121 0 R>>",
        "content": b"/OC /Need BDC 1 0 0 rg 100 200 200 200 re f EMC\n",
        "root": b"/OCProperties<</OCGs[121 0 R]/D<</OFF[121 0 R]>>>>",
        "more": [IMAGE, b"<</Type/OCG/Name(hidden)>>"],
    },
    # 勾选框勾着的那个样子
    "check-box": {
        "resources": IMAGES,
        "first": b" 121 0 R",
        "root": b"/AcroForm<</Fields[121 0 R]>>",
        "more": [
            IMAGE,
            b"<</Type/Annot/Subtype/Widget/FT/Btn/T(a)/F 4/Rect[100 200 200 300]/V/Need/AS/Need"
            b"/AP<</N<</Off 123 0 R/Need 122 0 R>>>>>>",
            form(b"1 0 0 rg 0 0 100 100 re f", b"/BBox[0 0 100 100]"),
            form(b"0 0 1 rg 0 0 100 100 re f", b"/BBox[0 0 100 100]"),
        ],
    },
}


def renamed(parts, name):
    """``/Need`` 换成 ``name``。流的长度跟着变，所以在拼文件之前换。"""

    def change(value):
        if isinstance(value, list):
            return [change(item) for item in value]
        if b"\nstream\n" in value:
            head, _, rest = value.partition(b"\nstream\n")
            body = rest.removesuffix(b"\nendstream").replace(b"/Need", name)
            head = change(head).replace(b"/Length %d" % (len(rest) - 10), b"/Length %d" % len(body))
            return head + b"\nstream\n" + body + b"\nendstream"
        return value.replace(b"/Need", name)

    return {key: change(value) for key, value in parts.items()}


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", NAMES)
def test_whatever_the_names_look_like_the_export_is_the_screen(tmp_path, name, place):
    data = document(**renamed(PLACES[place], NAMES[name]))
    for way in ("whole", "first"):
        (tmp_path / way).mkdir()
        body, screens = exported(tmp_path / way, data, way, ways=WAYS)
        assert_like_the_screen(body, screens)


def test_two_names_that_read_alike_stay_two(tmp_path):
    """同一个「画」，一张图用 UTF-8 写名字，另一张用 GBK：不能变成同一张。"""
    names = [GBK, NAMES["utf-8"]]
    for number, (first, second) in enumerate([names, names[::-1]]):
        resources = b"/XObject<<%s 105 0 R%s 120 0 R/Im0 105 0 R/Im1 106 0 R/Im2 107 0 R>>" % (first, second)
        data = document(resources=resources, content=DRAW.replace(b"/Need", second), more=[IMAGE])
        for way in ("whole", "first"):
            place = tmp_path / f"{number}-{way}"
            place.mkdir()
            assert_like_the_screen(*exported(place, data, way, ways=WAYS))


@pytest.mark.parametrize("byte", [b"\x80", b"\xff"], ids=["80", "ff"])
def test_a_byte_that_the_screen_takes_for_a_space_keeps_the_picture(tmp_path, byte):
    """0x80、0xFF 在 pdfium 眼里是空格：资源表里登记的名字末尾多这么一个字节，屏幕上 /Need 画的就是它。"""
    resources = ALL[:-2] + b"/Need%s 120 0 R>>" % byte
    body, screens = exported(tmp_path, document(resources=resources, content=DRAW, more=[IMAGE]), "first", ways=WAYS)
    assert_like_the_screen(body, screens)
    assert b"NEEDED" in insides(body)


@pytest.mark.parametrize("name", ["gbk", "latin-1", "space", "hash-without-digits"])
def test_pictures_of_other_pages_are_left_out_whatever_their_names(tmp_path, name):
    """名字特别的图片，也只带选中的页用到的。"""
    name = NAMES[name]
    resources = b"/XObject<</Im0 105 0 R/Im1 106 0 R/Im2 107 0 R%s 120 0 R%sx 106 0 R>>" % (name, name)
    data = document(resources=resources, content=DRAW.replace(b"/Need", name), more=[IMAGE])
    body, screens = exported(tmp_path, data, "first", ways=WAYS)
    assert_like_the_screen(body, screens)
    assert b"NEEDED" in insides(body) and set(secrets(body)) == {0}


def test_names_are_written_as_they_were(tmp_path):
    """别的软件也按名字找东西，所以写法原样留着，不只是画出来一样。"""
    entries = b"".join(b"<<%s 120 0 R>>" % name for name in NAMES.values())
    data = document(resources=IMAGES, page=b"/Mine[" + entries + b"]", more=[stream(b"x")])
    body, _ = exported(tmp_path, data, "whole", ways=WAYS)
    for name in NAMES.values():
        assert name.rstrip(b"\0") + b" " in body, name
    assert len(pypdf.PdfReader(io.BytesIO(body)).pages) == 3
