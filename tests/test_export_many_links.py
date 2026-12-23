"""互相指来指去很多层的 PDF：几百页、页页有链接的长文档，很深的书签，很长的回复。都导得出来，内容不少（033 的 B21）。

都是黑盒：导入、写字、导出整份或者一页，和屏幕比。
"""

import io
import zlib

import pytest

from tests.test_export import export, make_client, pypdf, run
from tests.test_export_left_out import insides
from tests.test_export_odd_pages import MEDIA, area_of, import_pdf, numbered, stream
from tests.test_export_over_annotations import BLOCK, OVER, assert_on_top, form
from tests.test_export_partial_form import assert_same_picture, both_views, exported
from whiteboard import pdfcopy, pdfpages

DEEP = 1500
NOTE = b"<</Type/Annot/Subtype/Square/F 4/Rect[100 400 300 440]/AP<</N 4 0 R>>>>"
FIELD = b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 300 300 340]/Parent 1601 0 R/AP<</N 4 0 R>>>>"


def nested(body, key):
    """从 100 号起，一个套一个的 ``DEEP`` 个对象；``body`` 里的 %s 是 ``key`` 指着下一个，最后一个没有。"""
    return [body % (key + b" %d 0 R" % (101 + i) if i < DEEP - 1 else b"") for i in range(DEEP)]


def ring(body):
    """从 100 号起，一个指着下一个的 ``DEEP`` 个对象，最后一个指回第一个。"""
    return [body % (100 + (i + 1) % DEEP) for i in range(DEEP)]


def two_pages(more, annots=b"", root=b"", page=b"", note=NOTE):
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R%s>>" % root,
        2: b"<</Type/Pages/Kids[10 0 R 11 0 R]/Count 2>>",
        3: stream(BLOCK),
        4: form(),
        5: note,
        10: b"<</Type/Page/Parent 2 0 R/Contents 3 0 R/Resources<<>>/Annots[5 0 R%s]%s%s>>" % (annots, MEDIA, page),
        11: b"<</Type/Page/Parent 2 0 R/Contents 3 0 R/Resources<<>>%s>>" % MEDIA,
    }
    return numbered({**objects, **dict(enumerate(more, 100))})


def book(pages=300, links=20):
    """一本页页有链接的书：每页 ``links`` 个，第一个到下一页，别的散在各处。第 n 页（从 0 起）是 ``1000+n``。"""
    kids = b" ".join(b"%d 0 R" % (1000 + page) for page in range(pages))
    objects = {
        1: b"<</Type/Catalog/Pages 2 0 R>>",
        2: b"<</Type/Pages/Kids[%s]/Count %d>>" % (kids, pages),
        3: stream(BLOCK),
        4: form(),
        5: NOTE,
    }
    for page in range(pages):
        numbers = range(2000 + links * page, 2000 + links * (page + 1))
        for i, number in enumerate(numbers):
            target = 1000 + (page + 1 + 37 * i * (i + page)) % pages
            box = (20 * i, 20 * i + 15)
            objects[number] = b"<</Type/Annot/Subtype/Link/F 4/Rect[20 %d 90 %d]/Border[0 0 0]/Dest[%d 0 R/Fit]>>" % (
                *box,
                target,
            )
        listed = b" ".join(b"%d 0 R" % number for number in numbers)
        objects[1000 + page] = b"<</Type/Page/Parent 2 0 R/Contents 3 0 R/Resources<<>>/Annots[5 0 R %s]%s>>" % (
            listed,
            MEDIA,
        )
    return numbered(objects)


def tree(depth, look=b"/AP<</N 4 0 R>>", acroform=b""):
    """两页，挂在 ``depth`` 层深的页面树上：一份一份接起来的 PDF 会这样。第 1 页有一个域，外观是 ``look``。"""
    objects = {
        1: b"<</Type/Catalog/Pages 100 0 R/AcroForm<</Fields[5 0 R]%s>>>>" % acroform,
        3: stream(BLOCK),
        4: form(),
        5: b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 400 300 440]/FT/Tx/T(a)/V(MMMMMMMM)%s>>" % look,
    }
    page = b"<</Type/Page/Parent %d 0 R/Contents 3 0 R/Resources<<>>/Annots[%s]>>"
    objects[10], objects[11] = page % (99 + depth, b"5 0 R"), page % (100, b"")
    for level in range(depth):
        kid = b"%d 0 R" % (101 + level) if level < depth - 1 else b"10 0 R"
        up = b"/Parent %d 0 R" % (99 + level) if level else MEDIA
        last = b" 11 0 R" if level == 0 else b""
        objects[100 + level] = b"<</Type/Pages/Count %d/Kids[%s%s]%s>>" % (1 + (level == 0), kid, last, up)
    return numbered(objects)


ROW = [
    b"<</Title(DEEP)%s%s>>"
    % (b"/Prev %d 0 R" % (99 + i) if i else b"", b"/Next %d 0 R" % (101 + i) if i < DEEP - 1 else b"")
    for i in range(DEEP)
]
CASES = {
    "book": book(),
    "bookmarks": two_pages(nested(b"<</Title(DEEP)/Dest[11 0 R/Fit]%s>>", b"/First"), root=b"/Outlines 100 0 R"),
    "bookmarks-in-a-row": two_pages(ROW, root=b"/Outlines<</First 100 0 R/Last %d 0 R>>" % (99 + DEEP)),
    "replies": two_pages(
        nested(b"<</Type/Annot/Subtype/Text/F 2/Rect[0 0 9 9]/Contents(DEEP)%s>>", b"/IRT"), annots=b" 100 0 R"
    ),
    "actions": two_pages(
        nested(b"<</S/URI/URI(DEEP)%s>>", b"/Next"), annots=b"<</Type/Annot/Subtype/Link/F 4/Rect[0 0 9 9]/A 100 0 R>>"
    ),
    "field-actions": two_pages(
        [
            *nested(b"<</S/JavaScript/JS(DEEP)%s>>", b"/Next"),
            FIELD,
            b"<</FT/Tx/T(a)/V(b)/Kids[1600 0 R]/AA<</K 100 0 R>>>>",
        ],
        annots=b" 1600 0 R",
        root=b"/AcroForm<</Fields[1601 0 R]>>",
    ),
    "tags": two_pages(
        nested(b"<</S/Div/ActualText(DEEP)/Pg 10 0 R%s>>", b"/K"),
        root=b"/StructTreeRoot<</K 100 0 R>>/MarkInfo<</Marked true>>",
    ),
    "article": two_pages(ring(b"<</R[0 0 9 9]/P 10 0 R/N %d 0 R>>"), page=b"/B[100 0 R]"),
    "ring": two_pages(ring(b"[(DEEP) %d 0 R]"), page=b"/Private 100 0 R"),
    "page-tree": tree(400),
}
WAYS = {
    "whole": (None, None, [0, 1]),
    "one": (None, [0], [0]),
    "with-blanks": (([0, 1], True), None, [0, None, 1, None]),
}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("name", CASES)
def test_a_document_that_is_linked_in_long_chains_is_exported(tmp_path, name, way):
    body, screens = exported(tmp_path, CASES[name], way, [(0, OVER)], ways=WAYS)
    views = both_views(body)
    assert_on_top(views[1], (name, way))
    if way != "one":
        other = 2 if way == "with-blanks" else 1
        assert_same_picture(both_views(body, other)[1], screens[other], (name, way))
    count = len(pypdf.PdfReader(io.BytesIO(body)).pages)
    if name == "book":
        assert count == {"whole": 300, "one": 1, "with-blanks": 4}[way]
    if way == "whole" and b"(DEEP)" in CASES[name]:
        assert body.count(b"(DEEP)") == DEEP, "整份导出，原件里的一样都不少"


@pytest.mark.parametrize("way", WAYS)
def test_a_number_that_was_used_again_is_the_new_object(tmp_path, way):
    """删掉的 100 号给了批注的外观（写成 100 1 R），页面上还留着指向旧的 100 0 的引用。"""
    data = two_pages([b"[(OLD)]"], page=b"/Private 100 0 R", note=NOTE.replace(b"/N 4 0 R", b"/N 100 1 R")) + b"\n"
    previous = int(data[data.rindex(b"startxref") + 9 :].split()[0])
    at = len(data)
    data += b"100 1 obj\n%s\nendobj\n" % form()
    table = b"xref\n100 1\n%010d 00001 n \ntrailer\n<</Size 101/Root 1 0 R/Prev %d>>\nstartxref\n%d\n%%%%EOF"
    data += table % (at, previous, len(data))
    body, _ = exported(tmp_path, data, way, [(0, OVER)], ways=WAYS)
    assert_on_top(both_views(body)[1], way)


@pytest.mark.parametrize("way, pages", [("whole", 300), ("some", 3)])
def test_every_link_of_a_long_document_still_goes_to_its_page(tmp_path, way, pages):
    ways = {"whole": (None, None, [0]), "some": (None, [0, 1, 2], [0])}
    body, _ = exported(tmp_path, CASES["book"], way, ways=ways)
    reader, original = pypdf.PdfReader(io.BytesIO(body)), pypdf.PdfReader(io.BytesIO(CASES["book"]))
    numbers = {page.indirect_reference.idnum: index for index, page in enumerate(reader.pages)}
    assert len(numbers) == pages
    for index, page in enumerate(reader.pages):
        links = [item.get_object() for item in page["/Annots"]]
        wanted = [item.get_object() for item in original.pages[index]["/Annots"]]
        assert len(links) == len(wanted) == 21
        for link, want in zip(links, wanted):
            if "/Dest" in want:
                target = want["/Dest"][0].idnum - 1000
                assert ("/Dest" in link) == (target < pages)
                assert target >= pages or numbers[link["/Dest"][0].idnum] == target


# ------------------------------------------------------------------ 整份导出


def full(encoded):
    """目录里、文档信息里该有的都有的一份 PDF。``encoded`` 是一段带 /DecodeParms 的数据。"""
    xmp = b"<x:xmpmeta xmlns:x='adobe:ns:meta/'>XMP-HERE</x:xmpmeta>"
    images = (
        b"<</Type/XObject/Subtype/Image/Width 4/Height 4/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/FlateDecode"
    )
    parms = b"/DecodeParms<</Predictor 15/Colors 3/Columns 4>>"
    data = numbered(
        {
            1: b"<</Type/Catalog/Pages 2 0 R/Lang 14 0 R/Metadata 8 0 R/Names<</EmbeddedFiles<</Names[(a.txt) 9 0 R]>>>>>>",
            2: b"<</Type/Pages/Kids[6 0 R]/Count 1>>",
            6: b"<</Type/Pages/Kids[3 0 R]/Count 1/Parent 2 0 R>>",
            3: b"<</Type/Page/Parent 6 0 R/Contents 4 0 R/Rotate 13 0 R/Resources<</XObject<</I 5 0 R>>>>%s>>" % MEDIA,
            4: stream(b"q 200 0 0 200 100 200 cm /I Do Q"),
            5: stream(encoded).replace(b"<<", images + parms, 1),
            7: b"<</Title 12 0 R/Author(WRITER)/Producer(P)>>",
            8: stream(xmp).replace(b"<<", b"<</Type/Metadata/Subtype/XML", 1),
            9: b"<</Type/Filespec/F(a.txt)/UF(a.txt)/EF<</F 10 0 R>>>>",
            10: stream(b"ATTACHED").replace(b"<<", b"<</Type/EmbeddedFile", 1),
            12: b"(HEADING)",
            13: b"90",
            14: b"(zh-CN)",
        }
    )
    return data.replace(b"/Root 1 0 R", b"/Root 1 0 R/Info 7 0 R/ID[<414243FF> <41424344>]")


def test_a_whole_export_has_everything_the_original_has(tmp_path):
    row = b"\x01" + b"\xff\0\0" + b"\0\0\0" * 3  # 预测方式 1：和左边的一样，不照参数还原就不是红的
    data = full(zlib.compress(row * 4))
    body, (screen,) = exported(tmp_path, data, "whole", ways={"whole": (None, None, [0])})
    assert area_of(screen, "#ff0000") is not None
    assert_same_picture(both_views(body)[1], screen, "图和旋转")
    reader = pypdf.PdfReader(io.BytesIO(body))
    assert (reader.metadata.title, reader.metadata.author) == ("HEADING", "WRITER")
    assert reader.trailer["/ID"][0].original_bytes == b"ABC\xff"
    root = reader.trailer["/Root"]
    assert root["/Lang"] == "zh-CN"
    assert b"XMP-HERE" in root["/Metadata"].get_data()
    assert reader.attachments == {"a.txt": [b"ATTACHED"]}
    page = reader.pages[0]
    assert page["/Rotate"] == 90 and page["/Parent"] == root["/Pages"]


# ------------------------------------------------------------------ 每一处拷贝都不递归、不多带

GREEN = "#00ff00"
LETTERS = b"/DR<</Font<</Helv<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>%s>>>>/NeedAppearances true"
DRAWN = b"/DA(/Helv 24 Tf 0 1 0 rg)"  # 没有外观，屏幕上看到的是 pdfium 画的


def assert_painted_under_the_ink(body, screen):
    """域画进了页面：不画表单域的阅读器里也在，位置和屏幕上一样。"""
    assert area_of(screen, GREEN) is not None
    painted = area_of(both_views(body)[0], GREEN)
    assert painted == pytest.approx(area_of(screen, GREEN), abs=2)


def test_a_field_deep_in_the_page_tree_is_painted_under_the_ink(tmp_path):
    data = tree(400, DRAWN, LETTERS % b"")
    body, screens = exported(tmp_path, data, "whole", [(0, OVER)], ways=WAYS)
    assert_painted_under_the_ink(body, screens[0])


@pytest.mark.parametrize("way", ["whole", "one"])
def test_a_field_with_long_chains_behind_its_look_is_painted_under_the_ink(tmp_path, way):
    """外观的资源里连着一千多层的东西。"""
    look = form(b"/Tx BMC EMC", b"/BBox[0 0 200 40]/Resources<</Properties<</Deep 100 0 R>>>>")
    widget = (
        b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 400 300 440]/FT/Tx/T(a)/V(MMMMMMMM)/AP<</N 99 0 R>>%s>>" % DRAWN
    )
    data = two_pages(ring(b"<</Mine %d 0 R>>"), root=b"/AcroForm<</Fields[5 0 R]" + LETTERS % b"" + b">>", note=widget)
    data = with_object(data, 99, look)
    body, screens = exported(tmp_path, data, way, [(0, OVER)], ways=WAYS)
    assert_painted_under_the_ink(body, screens[0])


def with_object(data, number, body):
    """追加保存一个对象。"""
    previous = int(data[data.rindex(b"startxref") + 9 :].split()[0])
    data += b"\n"
    at = len(data)
    data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"xref\n%d 1\n%010d 00000 n \ntrailer\n<</Size 9999/Root 1 0 R/Prev %d>>\nstartxref\n%d\n%%%%EOF"
    return data + table % (number, at, previous, len(data))


@pytest.mark.parametrize("place", ["form", "parent"])
def test_long_chains_in_a_form_come_along_with_one_page(tmp_path, place):
    """只导出一页时，表单和上级域里另外的内容照抄，连着多少层都行。"""
    mine = {"form": b"", "parent": b"", place: b"/Mine 100 0 R"}
    more = ring(b"[(DEEP) %d 0 R]") + [
        b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 300 300 340]/Parent 1601 0 R/AP<</N 4 0 R>>>>",
        b"<</FT/Tx/T(a)/V(b)/Kids[1600 0 R]%s>>" % mine["parent"],
    ]
    root = b"/AcroForm<</Fields[1601 0 R]%s>>" % mine["form"]
    body, screens = exported(tmp_path, two_pages(more, annots=b" 1600 0 R", root=root), "one", ways=WAYS)
    assert_same_picture(both_views(body)[1], screens[0], place)
    assert insides(body).count(b"(DEEP)") == len(more) - 2


def test_other_fields_named_in_a_parent_do_not_come_along(tmp_path):
    """上级域里另外的内容照抄，里面指着别的域的上级、下级时不跟过去。"""
    more = [
        b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 300 300 340]/Parent 101 0 R/AP<</N 4 0 R>>>>",
        b"<</FT/Tx/T(a)/V(b)/Kids[100 0 R]/Mine 102 0 R>>",
        b"<</Kept(KEPT)/Kids[103 0 R]/Parent 103 0 R/P 103 0 R>>",
        b"<</X(SECRET)>>",
    ]
    data = two_pages(more, annots=b" 100 0 R", root=b"/AcroForm<</Fields[101 0 R]>>")
    body, _ = exported(tmp_path, data, "one", ways=WAYS)
    assert b"KEPT" in insides(body) and b"SECRET" not in insides(body)


def test_a_number_or_text_with_its_own_number_is_copied():
    """单独占一个编号的数字、文字：拷贝以后，原件里的那个还是原件的。"""
    reader = pdfpages.open_reader(io.BytesIO(full(b"")))
    writer = pdfcopy.whole(reader)
    for number in (12, 13, 14):
        assert reader.get_object(number).indirect_reference.pdf is reader
    assert writer.metadata.title == "HEADING"


def test_private_data_does_not_come_along_with_one_page(tmp_path):
    """软件自己存在页面上、表单里的私有数据，可能有整份文档的内容。"""
    private = b"/PieceInfo<</App<</Private 100 0 R>>>>"
    more = [b"(SECRET)", form(BLOCK, b"/BBox[0 0 400 600]/Resources<<>>" + private)]
    page = b"/Mine<</X 101 0 R%s>>" % private + private
    data = two_pages(more, page=page)
    assert b"(SECRET)" in insides(exported(tmp_path, data, "one", ways={"one": (None, None, [0, 1])})[0])
    (tmp_path / "one").mkdir()
    body, _ = exported(tmp_path / "one", data, "one", ways=WAYS)
    assert b"SECRET" not in insides(body) and b"/Mine" in insides(body)


def test_an_old_pypdf_is_named_instead_of_the_file(tmp_path, monkeypatch):
    """从源码运行、更新以后没有重装依赖：说缺的是什么，不说用户的文件坏了。"""
    monkeypatch.delattr(pypdf, "apply_configuration")

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board = await import_pdf(client, two_pages([]))
            response = await export(client, board, format="pdf")
            return response.status, await response.text()

    status, text = run(main())
    assert status >= 400
    assert "pip install -r requirements.txt" in text and "损坏" not in text
