"""导出时，原件里指来指去的东西一样不少：引用写得不规范的，几处共用一个对象的（033 的 B14 复核后补）。

一个编号删掉以后可以给别的对象用，这时「世代」加一：``11 0 R`` 是旧的，``11 1 R`` 是新的。pdfium 不看引用里写的
世代，一个编号就是一个对象，取世代最大的那个。导出照它来。
"""

import io
import re

import pytest

from tests.test_export import pypdf
from tests.test_export_left_out import insides
from tests.test_export_odd_pages import MEDIA, numbered, stream
from tests.test_export_partial_form import assert_same_picture, both_views, exported
from whiteboard import pdfpages

WAYS = {
    "whole": (None, None, [0, 1]),
    "one": (None, [0], [0]),
    "with-blanks": (([0, 1], True), None, [0, None, 1, None]),
}
STAY = b"0 0 1 rg 60 300 40 40 re f\n"
TEXT = b"BT /F 40 Tf 60 100 Td (HELLO) Tj ET\n"
FONT = b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold>>"


def saved(*sections):
    """一段一段追加保存的 PDF，每一段是 ``{(编号, 世代): 内容}``，内容是 None 的删掉。1 号是目录。"""
    out, previous = b"%PDF-1.7\n", None
    for section in sections:
        table = b"xref\n0 1\n0000000000 65535 f \n"
        for (number, generation), body in section.items():
            table += b"%d 1\n%010d %05d %s \n" % (number, len(out) if body else 0, generation, b"n" if body else b"f")
            out += b"%d %d obj\n%s\nendobj\n" % (number, generation, body) if body else b""
        before = b"" if previous is None else b"/Prev %d" % previous
        previous = len(out)
        out += table + b"trailer\n<</Size 200/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF\n" % (before, previous)
    return out


LOOK = stream(b"0 0 1 rg 100 200 80 80 re f").replace(
    b"<<", b"<</Type/XObject/Subtype/Form/BBox[0 0 400 600]/Resources<<>>", 1
)
DRAWS = b"/Contents 7 0 R/Resources<</XObject<</N 11 1 R>>>>"


def two(first, second=b"", root=b"", **more):
    """两页，``first``、``second`` 是页面字典里另外的。``more`` 是别的对象，``g0``、``g1`` 是 11 号的 0 代、1 代。"""
    page = b"<</Type/Page/Parent 2 0 R" + MEDIA + b"%s>>"
    objects = {
        (1, 0): b"<</Type/Catalog/Pages 2 0 R%s>>" % root,
        (2, 0): b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
        (3, 0): page % first,
        (4, 0): page % second,
        (5, 0): stream(STAY),
        (6, 0): stream(TEXT),
        (7, 0): stream(b"/N Do"),
    }
    return {**objects, **{(11, int(name[1:])): body for name, body in more.items()}}


PLAIN = b"/Contents 5 0 R/Resources<<>>"
NOTE = PLAIN + b"/Annots[<</Type/Annot/Subtype/Text/F 2/Rect[0 0 9 9]/Contents 11 1 R>>]"
LINK = PLAIN + b"/Annots[<</Type/Annot/Subtype/Link/Border[0 0 0]/Rect[0 0 9 9]/A<</S/URI/URI 11 1 R>>>>]"
OLD = b"/Old[11 0 R]"  # 目录里留着的旧引用，整份导出时先走到它
FREED = {(11, 1): None}
RED_PAGE = stream(b"1 0 0 rg 0 0 400 600 re f\n" + STAY)
WRITTEN = b"/Contents 6 0 R/Resources<</Font<</F 11 %d R>>>>"
# 名字: (PDF, 导出的第 1 页要有的内容)
USED_AGAIN = {
    "text-of-a-note": (saved(two(NOTE, PLAIN, OLD, g1=b"(REPLY TEXT)")), b"REPLY TEXT"),
    "address-of-a-link": (saved(two(LINK, PLAIN, OLD, g1=b"(http://example.org/x)")), b"http://example.org/x"),
    "rotation": (saved(two(PLAIN + b"/Rotate 11 1 R", PLAIN + b"/Rotate 11 0 R", OLD, g1=b"90")), None),
    "size-of-a-unit": (saved(two(PLAIN + b"/UserUnit 11 1 R", PLAIN, OLD, g1=b"2")), None),
    "content": (saved(two(b"/Resources<<>>/Contents 11 1 R", PLAIN, OLD, g1=RED_PAGE)), None),
    # 页上一前一后两个引用
    "old-one-on-the-page": (saved(two(b"/Old 11 0 R" + NOTE, PLAIN, g1=b"(REPLY TEXT)")), b"REPLY TEXT"),
    "old-one-after-it": (saved(two(NOTE + b"/Old 11 0 R", PLAIN, g1=b"(REPLY TEXT)")), b"REPLY TEXT"),
    # 旧的那个还在文件里，有内容
    "both-there": (saved(two(NOTE, PLAIN, OLD, g0=b"(GONE)"), FREED, {(11, 1): b"(REPLY TEXT)"}), b"REPLY TEXT"),
    # 几代都没有标成删掉，用最大的
    "second-and-third": (saved(two(NOTE, PLAIN, OLD, g1=b"(GONE)", g2=b"(REPLY TEXT)")), b"REPLY TEXT"),
    "third-added-later": (saved(two(NOTE, PLAIN, OLD, g1=b"(GONE)"), {(11, 2): b"(REPLY TEXT)"}), b"REPLY TEXT"),
    # 世代写错的
    "wrong-on-the-first-page": (saved(two(WRITTEN % 3, WRITTEN % 0, g0=FONT)), None),
    "wrong-on-the-second-page": (saved(two(WRITTEN % 0, WRITTEN % 3, g0=FONT)), None),
    "old-font-on-the-page": (saved(two(WRITTEN % 0, WRITTEN % 1, g1=FONT)), None),
    "wrong-in-the-root": (saved(two(b"/Resources<<>>/Contents 11 0 R", PLAIN, b"/Old[11 3 R]", g0=RED_PAGE)), None),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", USED_AGAIN)
def test_a_number_is_one_object_whatever_the_reference_says(tmp_path, name, way):
    data, wanted = USED_AGAIN[name]
    body, screens = exported(tmp_path, data, way, ways=WAYS)
    for index, screen in enumerate(screens):
        if screen is not None:
            assert_same_picture(both_views(body, index)[1], screen, (name, way, index))
    if wanted:
        assert wanted in insides(body)
        (item,) = pypdf.PdfReader(io.BytesIO(body)).pages[0]["/Annots"]
        item = item.get_object()
        assert (item["/A"]["/URI"] if "/A" in item else item["/Contents"]) == wanted.decode()


def test_an_object_that_is_not_listed_is_still_found():
    """交叉引用里漏了的对象，照引用里写的去文件里找。"""
    data = saved(two(b"/Mine 11 1 R", PLAIN, g1=b"(LOST)"))
    lost = data.replace(b"\n11 1\n", b"\n99 1\n")
    assert lost != data
    assert pdfpages.open_reader(io.BytesIO(lost)).pages[0]["/Mine"] == "LOST"


@pytest.mark.parametrize("way", WAYS)
def test_a_table_with_shifted_columns_is_still_read(tmp_path, way):
    """表格的列没有对齐，pypdf 读出来的世代是乱的（其实是位置）：不能当真。"""
    data = saved(two(b"/Resources<<>>/Contents 5 0 R", PLAIN))
    shifted = re.sub(rb"\n\d 1\n(\d{10}) (00000 n)", rb"\n\1  \2", data.replace(b"xref\n0 1\n", b"xref\n0 8\n", 1))
    assert pypdf.PdfReader(io.BytesIO(shifted)).xref.keys() - {0, 65535}, "读得出乱的世代才算数"
    body, screens = exported(tmp_path, shifted, way, ways=WAYS)
    assert_same_picture(both_views(body)[1], screens[0], way)


# ------------------------------------------------------------------ 目录和页上用着同一个对象

IMAGE = stream(b"\x00\x00\xff").replace(
    b"<<", b"<</Type/XObject/Subtype/Image/Width 1/Height 1/BitsPerComponent 8/ColorSpace/DeviceRGB", 1
)
DRAW = b"q 80 0 0 80 100 300 cm /N Do Q"
LINKED = b"/Annots[<</Type/Annot/Subtype/Link/Border[0 0 0]/Rect[0 0 9 9]/%s>>]"


def three(catalog, first, shared, content=STAY):
    """三页，11 号对象 ``shared`` 目录里用着，第 1 页（``first``）也用着。去重复对象的软件会写成这样。"""
    page = b"<</Type/Page/Parent 2 0 R" + MEDIA + b"%s>>"
    return numbered(
        {
            1: b"<</Type/Catalog/Pages 2 0 R%s>>" % catalog,
            2: b"<</Type/Pages/Kids[3 0 R 4 0 R 6 0 R]/Count 3>>",
            3: page % (b"/Contents 5 0 R" + first),
            4: page % (LINKED % b"A 11 0 R" if b"/GoTo" in shared else b""),
            5: stream(content),
            6: page % b"",
            11: shared,
        }
    )


OPENS = b"/OpenAction 11 0 R"
SHARED = {
    "open-at-the-first-page": (three(OPENS, LINKED % b"A 11 0 R", b"<</S/GoTo/D[3 0 R/Fit]>>"), "/A"),
    "open-an-address": (three(OPENS, LINKED % b"A 11 0 R", b"<</S/URI/URI(http://example.org/x)>>"), "/A"),
    "open-at-a-place": (three(OPENS, LINKED % b"Dest 11 0 R", b"[3 0 R/Fit]"), "/Dest"),
    "attachment": (
        three(b"/AF[11 0 R]/Mine 11 0 R", LINKED.replace(b"Link", b"FileAttachment") % b"FS 11 0 R", b"<</F(a.txt)>>"),
        "/FS",
    ),
    "resources": (
        three(b"/Mine 11 0 R", b"/Resources 11 0 R", b"<</ExtGState<</G<</ca .3>>>>>>", b"/G gs " + STAY),
        None,
    ),
    "picture": (three(b"/Logo 11 0 R", b"/Resources<</XObject<</N 11 0 R>>>>", IMAGE, DRAW), None),
    # 目录里管整份文件的几项是空的，和页上空的资源是同一个
    "nothing": (three(b"/Dests 11 0 R/Names 11 0 R/PageLabels 11 0 R", b"/Resources 11 0 R", b"<<>>"), None),
}
PARTS = {
    "one": (None, [0], [0]),
    "with-blanks": (([0, 1, 2], True), None, [0, None, 1, None, 2, None]),
}


@pytest.mark.parametrize("way", PARTS)
@pytest.mark.parametrize("name", SHARED)
def test_what_the_page_shares_with_the_root_comes_along(tmp_path, name, way):
    data, key = SHARED[name]
    body, screens = exported(tmp_path, data, way, ways=PARTS)
    assert_same_picture(both_views(body)[1], screens[0], (name, way))
    page = pypdf.PdfReader(io.BytesIO(body)).pages[0]
    if key is not None:
        value = page["/Annots"][0].get_object()[key].get_object()
        place = value if isinstance(value, list) else value.get("/D")
        if place is None:
            assert value.get("/URI") == "http://example.org/x" or value.get("/F") == "a.txt"
        else:
            assert place[0].get_object() == page


WHOLE = (
    "Pages AcroForm Names Dests Outlines StructTreeRoot Threads PageLabels OCProperties DPartRoot Collection Metadata"
)


@pytest.mark.parametrize("key", WHOLE.split())
def test_what_describes_the_whole_file_stays_out(tmp_path, key):
    """页上也指着它（没有写类型，看不出是什么）：里面有别的页的内容，不带。"""
    secret = b"<</Fields[]/OCGs[]/D<<>>/Kids[3 0 R 4 0 R 6 0 R]/Count 3/X(SECRET)>>"
    if key == "Pages":
        data = three(b"", b"/Mine 2 0 R", b"null").replace(b"/Type/Pages/Kids", b"/X(SECRET)  /Kids")
    else:
        data = three(b"/%s 11 0 R" % key.encode(), b"/Mine 11 0 R", secret)
    assert data.count(b"SECRET") == 1
    body, _ = exported(tmp_path, data, "one", ways=PARTS)
    assert b"SECRET" not in insides(body)


# ------------------------------------------------------------------ 旧的编号列在别的页的名单里

SQUARE = b"<</Type/Annot/Subtype/Square/Rect[0 0 9 9]/Contents(GONE)>>"
STALE = {
    "notes": saved(two(DRAWS, b"/Annots[11 0 R]", g0=SQUARE), {(11, 0): None}, {(11, 1): LOOK}),
    "fields": saved(two(DRAWS, b"", b"/AcroForm<</Fields[11 0 R]>>", g0=b"<</FT/Tx/T(x)/Kids[]>>"), {(11, 1): LOOK}),
    "state": saved(
        two(b"/Contents 7 0 R/Resources<</ExtGState<</G 11 1 R>>>>", b"/Annots[11 0 R]", g0=SQUARE),
        {(11, 1): b"<</ca .3>>", (7, 0): stream(b"/G gs " + STAY)},
    ),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", STALE)
def test_an_old_reference_in_a_list_does_not_take_the_new_object_away(tmp_path, name, way):
    body, screens = exported(tmp_path, STALE[name], way, ways=WAYS)
    assert_same_picture(both_views(body)[1], screens[0], (name, way))
