"""互相指来指去很多层的 PDF：几百页、页页有链接的长文档，很深的书签，很长的回复。都导得出来，内容不少（033 的 B21）。

都是黑盒：导入、写字、导出整份或者一页，和屏幕比。
"""

import io

import pytest

from tests.test_export import pypdf
from tests.test_export_odd_pages import MEDIA, numbered, stream
from tests.test_export_over_annotations import BLOCK, OVER, assert_on_top, form
from tests.test_export_partial_form import assert_same_picture, both_views, exported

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


def tree(depth):
    """两页，挂在 ``depth`` 层深的页面树上：一份一份接起来的 PDF 会这样。"""
    objects = {
        1: b"<</Type/Catalog/Pages 100 0 R/AcroForm<</Fields[5 0 R]>>>>",
        3: stream(BLOCK),
        4: form(),
        5: FIELD.replace(b"300 300 340", b"400 300 440").replace(b"/Parent 1601 0 R", b"/FT/Tx/T(a)/V(b)"),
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
