"""只导出几页时，几页共用的资源里别的页的要去掉，选中的页用的一样都不能少（033 的 B14）。

每个例子里，第 1 页换一种方式用到一样东西，里面写着 ``NEEDED``；三页的资源里都登记着它，所以判断错了就会被去掉。
"""

import io
import logging
import zlib

import pytest

from tests.test_export import pypdf
from tests.test_export_left_out import ALL, HELVETICA, LINK, WAYS, document, insides, link, secrets
from tests.test_export_odd_pages import stream
from tests.test_export_over_annotations import form
from tests.test_export_partial_form import assert_same_picture, both_views, exported

IMAGE = stream(b"\x00\x99\x00" * 100 + b"NEEDED").replace(
    b"<<", b"<</Type/XObject/Subtype/Image/Width 10/Height 10/ColorSpace/DeviceRGB/BitsPerComponent 8", 1
)
DRAW = b"q 60 0 0 60 100 200 cm /Need Do Q\n"
IMAGES = ALL[:-2] + b"/Need 120 0 R>>"
WITH_FORM = ALL[:-2] + b"/Need 120 0 R/Fm 121 0 R>>"
PAGE = b"/BBox[0 0 400 600]"
FONT = b"<</Type/Font/Subtype/Type1/BaseFont/Courier-Bold/Marker/NEEDED>>"
TEXT = b"BT /G 30 Tf 100 300 Td (HELLO) Tj ET\n"
RED_INK = b"<</FunctionType 2/Domain[0 1]/C0[1 1 1]/C1[1 0 0]/N 1>>"
SPOT = b"[/Separation/NEEDED/DeviceRGB " + RED_INK + b"]"
TILE = b"/Type/Pattern/PatternType 1/PaintType %d/TilingType 1/BBox[0 0 40 40]/XStep 50/YStep 50"
FILL = b"/Pattern cs /P scn 100 250 200 200 re f\n"
TINY = b"q 40 0 0 40 0 0 cm /Need Do Q"
WIDGET = b"<</Type/Annot/Subtype/Widget/F 4/Rect[40 60 200 80]/T(a)%s>>"


def tile(content, extra=b"", paint=1):
    return stream(content).replace(b"<<", b"<<" + TILE % paint + extra, 1)


def image(space, data=b"\x00\xff\xff\x00"):
    return stream(data).replace(
        b"<<",
        b"<</Type/XObject/Subtype/Image/Width 2/Height 2/BitsPerComponent 8/ColorSpace" + space,
        1,
    )


def broken(data, middle):
    packed = bytearray(zlib.compress(data + b"%" + bytes(range(33, 127)) * 40))
    if middle:
        packed[len(packed) // 2 : len(packed) // 2 + 8] = b"\xff" * 8
    else:
        packed = packed[: len(packed) // 2]
    return stream(bytes(packed)).replace(b"<<", b"<</Filter/FlateDecode", 1)


def glyphs(extra=b"", draw=b"/Need Do"):
    """Type 3 字体，字母 A 是那张图。"""
    glyph = stream(b"1000 0 d0 q 800 0 0 800 0 0 cm " + draw + b" Q")
    return [
        b"<</Type/Font/Subtype/Type3/FontBBox[0 0 1000 1000]/FontMatrix[.001 0 0 .001 0 0]/FirstChar 65/LastChar 65"
        b"/Widths[1000]/Encoding<</Differences[65/a]>>/CharProcs<</a 122 0 R>>" + extra + b">>",
        glyph,
    ]


# 写在内容流里的图，色彩空间是资源里的名字
SMALL = b"BI /W 2 /H 2 /BPC 8 /CS /Cs1 ID \x20\x90\x90\x20 EI"
OWN_SPACE = b"/Resources<</ColorSpace<</Cs1 %d 0 R>>>>"
LETTER = b"BT /T 100 Tf 100 300 Td (A) Tj ET\n"
NEEDED = {
    # 表单自己有资源，里面没有它用的名字：阅读器到页面上找
    "form-with-other-resources": {
        "resources": WITH_FORM,
        "content": b"/Fm Do\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Resources<</ProcSet[/PDF]/XObject<</Else 105 0 R>>>>")],
    },
    "form-with-the-name-of-another-kind": {
        "resources": WITH_FORM,
        "content": b"/Fm Do\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Resources<</Font<</Need<</Type/Font>>>>>>")],
    },
    "form-with-another-font": {
        "resources": ALL[:-2] + b"/Fm 121 0 R>>",
        "fonts": b"/G 120 0 R",
        "content": b"/Fm Do\n",
        "more": [FONT, form(TEXT, PAGE + b"/Resources<</Font<</ZZ<</Type/Font/Subtype/Type1>>>>>>")],
    },
    "form-in-a-form": {
        "resources": WITH_FORM,
        "content": b"/Fm Do\n",
        "more": [
            IMAGE,
            form(b"/In Do", PAGE + b"/Resources<</XObject<</In 122 0 R>>>>"),
            form(DRAW, PAGE + b"/Resources<<>>"),
        ],
    },
    "form-without-resources": {
        "resources": WITH_FORM,
        "content": b"/Fm Do\n",
        "more": [IMAGE, form(DRAW, PAGE)],
    },
    "form-without-resources-in-a-form": {
        "resources": WITH_FORM[:-2] + b"/Fn 122 0 R>>",
        "content": b"/Fn Do\n",
        "more": [IMAGE, form(DRAW, PAGE), form(b"/Fm Do", PAGE)],
    },
    # 先单独画、再在另一个表单里画：那一层登记的也算
    "form-drawn-again-in-a-form": {
        "resources": ALL[:-2] + b"/Fm 121 0 R/Out 122 0 R>>",
        "content": b"/Fm Do\n",
        "parts": b" 123 0 R 124 0 R",
        "more": [
            IMAGE,
            form(DRAW, PAGE + b"/Resources<<>>"),
            form(b"/Fm Do", PAGE + b"/Resources<</XObject<</Fm 121 0 R/Need 120 0 R>>>>"),
            stream(b"/Out Do"),
            stream(b"/Fm Do"),
        ],
    },
    "look-with-other-resources": {
        **LINK,
        "resources": ALL[:-2] + b"/Need 122 0 R>>",
        "more": [link(b"/AP<</N 121 0 R>>"), form(DRAW, PAGE + b"/Resources<<>>"), IMAGE],
    },
    "look-without-resources": {
        **LINK,
        "resources": ALL[:-2] + b"/Need 122 0 R>>",
        "more": [link(b"/AP<</N 121 0 R>>"), form(DRAW, PAGE), IMAGE],
    },
    "look-for-a-state": {
        **LINK,
        "resources": ALL[:-2] + b"/Need 122 0 R>>",
        "more": [link(b"/AS/On/AP<</N<</On 121 0 R/Off 105 0 R>>>>"), form(DRAW, PAGE), IMAGE],
    },
    "icon-of-a-button": {
        **LINK,
        "resources": ALL[:-2] + b"/Need 122 0 R>>",
        "more": [link(b"/MK<</I 121 0 R>>"), form(DRAW, PAGE), IMAGE],
    },
    "pattern-with-its-own-resources": {
        "resources": IMAGES + b"/Pattern<</P 121 0 R>>",
        "content": FILL,
        "more": [IMAGE, tile(TINY, b"/Resources<</XObject<</Need 120 0 R>>>>")],
    },
    "pattern-without-resources": {
        "resources": IMAGES + b"/Pattern<</P 121 0 R>>",
        "content": FILL,
        "more": [IMAGE, tile(TINY)],
    },
    "soft-mask": {
        "resources": IMAGES + b"/ExtGState<</M<</SMask<</S/Luminosity/G 121 0 R>>>>>>",
        "content": b"q /M gs 1 0 0 rg 0 200 400 200 re f Q\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Group<</S/Transparency/CS/DeviceRGB>>")],
    },
    "drawn-letters": {
        "resources": IMAGES,
        "fonts": b"/T 121 0 R",
        "content": LETTER,
        "more": [IMAGE, *glyphs()],
    },
    "drawn-letters-with-other-resources": {
        "resources": IMAGES,
        "fonts": b"/T 121 0 R",
        "content": LETTER,
        "more": [IMAGE, *glyphs(b"/Resources<<>>")],
    },
    "drawn-letters-in-a-state": {
        "resources": IMAGES + b"/ExtGState<</M<</Font[121 0 R 100]>>>>",
        "content": b"/M gs BT 100 300 Td (A) Tj ET\n",
        "more": [IMAGE, *glyphs()],
    },
    "escaped-name": {"resources": IMAGES, "content": DRAW.replace(b"/Need", b"/#4e#65ed"), "more": [IMAGE]},
    "name-with-spaces": {
        "resources": IMAGES.replace(b"/Need", b"/a#20b#28c#29"),
        "content": DRAW.replace(b"/Need", b"/a#20b#28c#29"),
        "more": [IMAGE],
    },
    "name-in-chinese": {
        "resources": IMAGES.replace(b"/Need", b"/#e5#9b#be"),
        "content": DRAW.replace(b"/Need", b"/#e5#9b#be"),
        "more": [IMAGE],
    },
    "form-with-a-name-in-chinese": {
        "resources": IMAGES[:-2] + b"/#e5#9b#be1 121 0 R>>",
        "content": b"/#e5#9b#be1 Do\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Resources<<>>")],
    },
    # 名字里直接写着 0x80 的表单总算用到，它里面用的也要看
    "form-with-a-name-that-is-cut": {
        "resources": IMAGES[:-2] + b"/A\x80 121 0 R>>",
        "content": b"/A Do\n",
        "more": [IMAGE, form(DRAW, PAGE + b"/Resources<<>>")],
    },
    "in-two-streams": {
        "resources": IMAGES,
        "parts": b" 121 0 R 122 0 R",
        "more": [IMAGE, stream(DRAW.split(b" Do")[0]), stream(b"Do Q")],
    },
    # 压缩的数据后半截没有了，前面的读得出来
    "stream-cut-short": {"resources": IMAGES, "parts": b" 121 0 R", "more": [IMAGE, broken(DRAW, False)]},
    "color-space-of-an-image": {
        "resources": IMAGES + b"/ColorSpace<</Cs1 121 0 R>>",
        "content": DRAW,
        "more": [image(b"/Cs1"), SPOT],
    },
    "color-space-inside-another": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R/Pc[/Pattern/Cs1]>>/Pattern<</P 121 0 R>>",
        "content": b"/Pc cs .9 /P scn 100 250 200 200 re f\n",
        "more": [SPOT, tile(b"0 0 20 20 re f", b"/Resources<<>>", paint=2)],
    },
    "color-space-of-a-gradient": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R>>/Shading<</S 121 0 R>>",
        "content": b"q 100 250 200 200 re W n /S sh Q\n",
        "more": [
            SPOT,
            b"<</ShadingType 2/ColorSpace/Cs1/Coords[100 0 300 0]"
            b"/Function<</FunctionType 2/Domain[0 1]/C0[0]/C1[1]/N 1>>>>",
        ],
    },
    "color-space-of-a-gradient-pattern": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R>>/Pattern<</P<</PatternType 2/Shading 121 0 R>>>>",
        "content": FILL,
        "more": [
            SPOT,
            b"<</ShadingType 2/ColorSpace/Cs1/Coords[100 0 300 0]"
            b"/Function<</FunctionType 2/Domain[0 1]/C0[0]/C1[1]/N 1>>>>",
        ],
    },
    "color-space-of-a-group": {
        "resources": ALL[:-2] + b"/Fm 121 0 R>>/ColorSpace<</Cs1 120 0 R>>",
        "content": b"/Fm Do\n",
        "more": [SPOT, form(b"1 0 0 rg 100 200 60 60 re f", PAGE + b"/Group<</S/Transparency/CS/Cs1>>")],
    },
    "color-space-of-the-page": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R>>",
        "page": b"/Group<</S/Transparency/CS/Cs1>>",
        "more": [SPOT],
    },
    "color-space-of-a-small-image-in-the-text": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R>>",
        "content": b"q 80 0 0 80 100 300 cm " + SMALL + b" Q\n",
        "more": [SPOT],
    },
    # 自己的资源里也有这个名字，pdfium 却到页面上找
    "color-space-of-a-small-image-in-a-look": {
        **LINK,
        "resources": ALL + b"/ColorSpace<</Cs1 122 0 R>>",
        "more": [
            link(b"/AP<</N 121 0 R>>"),
            form(b"q 80 0 0 80 0 0 cm " + SMALL + b" Q", b"/BBox[0 0 80 80]" + OWN_SPACE % 122),
            SPOT,
        ],
    },
    "color-space-of-a-small-image-in-a-letter": {
        "resources": ALL + b"/ColorSpace<</Cs1 120 0 R>>",
        "fonts": b"/T 121 0 R",
        "content": LETTER,
        "more": [SPOT, *glyphs(OWN_SPACE % 120, SMALL)],
    },
    "gradient": {
        "resources": ALL + b"/Shading<</S 120 0 R>>",
        "content": b"q 100 250 200 200 re W n /S sh Q\n",
        "more": [
            b"<</ShadingType 2/ColorSpace/DeviceRGB/Coords[100 0 300 0]/Marker/NEEDED"
            b"/Function<</FunctionType 2/Domain[0 1]/C0[1 0 0]/C1[0 0 1]/N 1>>>>",
        ],
    },
    # 没有外观的批注，填的字由阅读器来画，字体在 /DA 里
    "font-of-a-note": {
        **LINK,
        "resources": ALL,
        "fonts": b"/G 121 0 R",
        "more": [link(b"/DA(/G 20 Tf 0 g)/Contents(hello)").replace(b"/Link", b"/FreeText"), FONT],
    },
    "font-of-a-field": {
        **LINK,
        "resources": ALL,
        "fonts": b"/G 121 0 R",
        "more": [WIDGET % b"/FT/Tx/V(hello)/DA(/G 20 Tf 1 0 0 rg)", FONT],
        "root": b"/AcroForm<</Fields[120 0 R]>>",
    },
    "font-of-the-field-above": {
        **LINK,
        "resources": ALL,
        "fonts": b"/G 121 0 R",
        "more": [WIDGET % b"", FONT, b"<</FT/Tx/T(b)/V(hello)/DA(/G 20 Tf 1 0 0 rg)/Kids[120 0 R]>>"],
        "root": b"/AcroForm<</Fields[122 0 R]>>",
    },
    "font-of-the-whole-form": {
        **LINK,
        "resources": ALL,
        "fonts": b"/G 121 0 R",
        "more": [WIDGET % b"/FT/Tx/V(hello)", FONT],
        "root": b"/AcroForm<</Fields[120 0 R]/DA(/G 20 Tf 1 0 0 rg)>>",
    },
    "font-to-fill-in-with": {
        **LINK,
        "resources": ALL,
        "fonts": b"/Other 121 0 R",
        "more": [WIDGET % b"/FT/Tx/V(hello)/AP<</N 122 0 R>>", FONT, form(b"", b"/BBox[0 0 9 9]")],
        "root": b"/AcroForm<</Fields[120 0 R]/DR<</Font<</G 121 0 R>>>>>>",
    },
}
# 默认的色彩空间不用写名字就生效
DEFAULTS = {"RGB": (b"1 0 0 rg", 3), "Gray": (b".8 g", 1), "CMYK": (b"0 1 1 0 k", 4)}
for kind, (color, parts) in DEFAULTS.items():
    NEEDED[f"default-{kind.lower()}"] = {
        "resources": ALL + b"/ColorSpace<</Default%s 120 0 R>>" % kind.encode(),
        "content": color + b" 100 300 100 40 re f\n",
        "more": [
            b"[/DeviceN[%s]/DeviceGray 121 0 R]" % b"".join([b"/NEEDED", b"/B", b"/C", b"/D"][:parts]),
            stream(b"{%s}" % (b"pop " * (parts - 1))).replace(
                b"<<", b"<</FunctionType 4/Domain[%s]/Range[0 1]" % (b"0 1 " * parts), 1
            ),
        ],
    }


@pytest.mark.parametrize("name", NEEDED)
def test_what_a_chosen_page_uses_stays(tmp_path, name):
    body, screens = exported(tmp_path, document(**NEEDED[name]), "first", ways=WAYS)
    assert b"NEEDED" in insides(body), "这一页用的没有带上"
    assert set(secrets(body)) == {0}, "别的页的还在"
    assert_same_picture(both_views(body)[1], screens[0], name)


UNREADABLE = {
    "page": {"parts": b" 121 0 R", "more": [IMAGE, broken(DRAW, True)]},
    "unknown-filter": {
        **LINK,
        "resources": ALL[:-2] + b"/Need 122 0 R>>",
        "more": [link(b"/AP<</N 121 0 R>>"), form(DRAW, PAGE + b"/Filter/Unknown"), IMAGE],
    },
}


@pytest.mark.parametrize("name", UNREADABLE)
def test_everything_stays_when_the_content_cannot_be_read(tmp_path, name, caplog):
    """不知道用了哪些，就整份带上，日志里写明可能有没选的页的内容。"""
    caplog.set_level(logging.WARNING)
    body, screens = exported(tmp_path, document(**{"resources": IMAGES, **UNREADABLE[name]}), "first", ways=WAYS)
    assert b"NEEDED" in insides(body)
    assert_same_picture(both_views(body)[1], screens[0], name)
    assert "可能有没选的页" in caplog.text


def test_forms_that_share_everything_are_looked_at_once(tmp_path, monkeypatch):
    """几百个表单共用一份登记了全部的资源：每个表单只解开一次、用完就放，资源里的名字也只看一遍。

    ``pdfresources._Drawn`` 有两道防护：表单看过的不再看（``seen``），内容流解过的不再解（``read``）。去掉其中一道，
    另一道接着，只会慢一点，这个测试抓不住；两道都没有才会红。
    """
    from whiteboard import docs, pdfresources

    count = 400
    names = b"".join(b"/F%d %d 0 R" % (n, 121 + n) for n in range(count))
    more = [ALL[:-2] + names + b">>"]
    more[0] = b"<<" + more[0] + b">>"
    more += [form(b"%% %d" % n, PAGE + b"/Resources 120 0 R") for n in range(count)]
    draw = b" ".join(b"/F%d Do" % n for n in range(count)) + b"\n"
    data = document(resources=ALL[:-2] + names + b">>", content=draw, more=more)
    opened, looked = [], []
    decoded, plain = docs._decoded, pdfresources._plain
    monkeypatch.setattr(docs, "_decoded", lambda streams: opened.append(len(streams)) or decoded(streams))
    monkeypatch.setattr(pdfresources, "_plain", lambda name: looked.append(name) or plain(name))
    body, _ = exported(tmp_path, data, "first", ways=WAYS)
    assert set(secrets(body)) == {0}
    assert max(opened) == 1 and len(opened) < count + 20
    assert len(looked) < 10 * count


def test_a_deleted_look_leaves_the_content_readable(tmp_path):
    """内容流的名单里有指不到东西的：有的阅读器遇到它整页都不画，导出时不带。"""
    from tests.test_export_odd_pages import MEDIA, raw_pdf

    data = raw_pdf(MEDIA + b"/Contents[99 0 R 3 0 R]", common=b"/Resources<<>>")
    body, _ = exported(tmp_path, data, "whole", [(0, (60, 180, 340, 180))], ways={"whole": (None, None, [0])})
    page = pypdf.PdfReader(io.BytesIO(body)).pages[0]
    assert all(hasattr(item.get_object(), "get_data") for item in page["/Contents"])


def test_what_only_this_page_lists_stays(tmp_path):
    """没看出来哪里用到、别的页也没有登记的，不是别的页的，留下。"""
    fonts = b"/Font<<" + HELVETICA + b">>"
    images = [b"/XObject<</Im%d %d 0 R%s>>" % (n, 105 + n, b"/Need 120 0 R" if n == 0 else b"") for n in range(3)]
    data = document(resources=b" ", own=lambda n: b"/Resources<<" + fonts + images[n] + b">>", more=[IMAGE])
    body, _ = exported(tmp_path, data, "first", ways=WAYS)
    assert b"NEEDED" in insides(body) and set(secrets(body)) == {0}


def test_a_name_that_cannot_be_compared_stays(tmp_path):
    """名字里直接写着 0x80 时，pdfium 读到那里就停，两边写得不一样也对得上：拿不准，算用到。"""
    listed, drawn = b"/A\x80", b"/A"
    data = document(resources=IMAGES.replace(b"/Need", listed), content=DRAW.replace(b"/Need", drawn), more=[IMAGE])
    body, screens = exported(tmp_path, data, "first", ways=WAYS)
    assert b"NEEDED" in insides(body) and set(secrets(body)) == {0}
    assert_same_picture(both_views(body)[1], screens[0], "名字里有 0x80")
