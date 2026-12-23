"""只导出几页，文件里就只有这几页：没选的页上的字、图片、填的值、批注一样都不能留在里面（033 的 B14）。

用户只想发一页给别人时，别的页跟着发出去，页数里看不出来。所以这里不看画面，把导出的文件拆开找：每个对象、每段解开的数据。
"""

import io
import re
import zlib

import pytest

from tests.test_export import connect, draw, export, make_client, pypdf, run, until
from tests.test_export_odd_pages import MEDIA, RED, area_of, import_pdf, page_boxes, raw_pdf, stream
from tests.test_export_over_annotations import BLOCK, OVER, assert_on_top, form, ink
from tests.test_export_partial_form import assert_same_picture, both_views, exported

PAGES = 3


def secret(page, what="TEXT"):
    return b"SECRET-%s-%d" % (what.encode(), page)


def document(first=b"", root=b"", more=(), page=b"", resources=b"", own=lambda number: b"", content=b""):
    """三页。第 ``n`` 页的内容流里、图片里、批注里各有自己的记号 ``SECRET-…-n``，n 从 0 起。

    ``first`` 是第 1 页另外的批注，``page`` 是第 1 页字典里另外的，``own(n)`` 是每页另外的，``more`` 从 120 号起。
    第 n 页是 ``10+n``，内容流 ``100+n``，图片 ``105+n``（名字 ``/Im<n>``），批注 ``110+n``。
    """
    objects = {}
    for n in range(PAGES):
        text = b"0 g BT /F 20 Tf 40 %d Td (%s) Tj ET\nq 60 0 0 60 40 40 cm /Im%d Do Q\n" % (500 - 60 * n, secret(n), n)
        objects[100 + n] = stream(BLOCK + b"\n" + text + (content if n == 0 else b""))
        pixels = b"\xc0" * 300 + secret(n, "IMAGE")  # 多出来的数据不画
        objects[105 + n] = stream(pixels).replace(
            b"<<", b"<</Type/XObject/Subtype/Image/Width 10/Height 10/ColorSpace/DeviceRGB/BitsPerComponent 8", 1
        )
        objects[110 + n] = (
            b"<</Type/Annot/Subtype/Square/F 4/Rect[100 400 300 440]/P %d 0 R/AP<</N 115 0 R>>/Contents(%s)>>"
            % (10 + n, secret(n, "NOTE"))
        )
    objects[115] = form()
    for number, body in enumerate(more, 120):
        objects[number] = body
    font = b"/Font<</F<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>"
    pages = [
        MEDIA
        + b"/Contents %d 0 R/Annots[%d 0 R%s]" % (100 + n, 110 + n, first if n == 0 else b"")
        + (b"" if resources else b"/Resources<<%s/XObject<</Im%d %d 0 R>>>>" % (font, n, 105 + n))
        + (page if n == 0 else b"")
        + own(n)
        for n in range(PAGES)
    ]
    numbers = range(100, max(objects) + 1)
    tree = b"/Resources<<%s%s>>" % (font, resources) if resources else b""
    return raw_pdf(*pages, common=b"", tree=tree, root=root, more=[objects.get(number, b"null") for number in numbers])


def link(what):
    return b"<</Type/Annot/Subtype/Link/F 4/Border[0 0 0]/Rect[40 60 200 80]%s>>" % what


ALL = b"/XObject<</Im0 105 0 R/Im1 106 0 R/Im2 107 0 R>>"
LINK = {"first": b" 120 0 R"}
# 第 1 页怎么牵连到第 2、3 页
TIES = {
    "nothing": {},
    "link": {**LINK, "more": [link(b"/Dest[11 0 R/Fit]")]},
    "link-action": {**LINK, "more": [link(b"/A<</S/GoTo/D[11 0 R/XYZ 0 0 0]>>")]},
    "link-action-apart": {**LINK, "more": [link(b"/A 121 0 R"), b"<</S/GoTo/D 122 0 R>>", b"[11 0 R/Fit]"]},
    "link-direct": {"first": link(b"/Dest[11 0 R/Fit]")},
    "link-name": {
        **LINK,
        "more": [link(b"/Dest(two)"), b"<</Kids[122 0 R]>>", b"<</Limits[(two)(two)]/Names[(two)<</D[11 0 R/Fit]>>]>>"],
        "root": b"/Names<</Dests 121 0 R>>",
    },
    "link-old-name": {**LINK, "more": [link(b"/Dest/two")], "root": b"/Dests<</two[11 0 R/Fit]>>"},
    "action-after-action": {
        **LINK,
        "more": [
            link(b"/A<</S/URI/URI(https://example.com)/Next[<</S/GoTo/D[11 0 R/Fit]>>121 0 R]>>"),
            b"<</S/GoTo/D[12 0 R]>>",
        ],
    },
    "action-in-a-loop": {
        **LINK,
        "more": [link(b"/A 121 0 R"), b"<</S/GoTo/D[11 0 R/Fit]/Next 122 0 R>>", b"<</S/URI/URI(x)/Next 121 0 R>>"],
    },
    "button-events": {
        **LINK,
        "more": [link(b"/AA<</E<</S/GoTo/D[11 0 R/Fit]>>/X 121 0 R>>"), b"<</S/GoTo/D[12 0 R]>>"],
    },
    "page-events": {"page": b"/AA<</O<</S/GoTo/D[11 0 R/Fit]>>>>"},
    "structure": {
        **LINK,
        "root": b"/StructTreeRoot 121 0 R/MarkInfo<</Marked true>>",
        "more": [
            link(b"/StructParent 9/A<</S/GoTo/D[10 0 R/Fit]/SD[122 0 R/Fit]>>"),
            b"<</Type/StructTreeRoot/K[122 0 R 123 0 R]>>",
            b"<</Type/StructElem/S/P/P 121 0 R/Pg 10 0 R/K 0>>",
            b"<</Type/StructElem/S/P/P 121 0 R/Pg 11 0 R/K 0/ActualText(SECRET-SPOKEN-1)>>",
        ],
    },
    "link-into-the-structure": {
        **LINK,
        "more": [
            link(b"/Dest[121 0 R/Fit]"),
            b"<</Type/StructElem/S/P/P 122 0 R/Pg 11 0 R/K 0/ActualText(SECRET-SPOKEN-1)>>",
            b"<</Type/StructTreeRoot/K[121 0 R]>>",
        ],
        "root": b"/StructTreeRoot 122 0 R",
    },
    "note-of-another-page": {**LINK, "more": [link(b"/P 11 0 R")]},
    "answer-to-a-note": {**LINK, "more": [link(b"/IRT 111 0 R/RT/R")]},
    "hides-a-note": {**LINK, "more": [link(b"/A<</S/Hide/T[111 0 R 110 0 R]>>")]},
    "article": {
        "page": b"/B[120 0 R]",
        "more": [b"<</T 122 0 R/N 121 0 R/V 121 0 R/P 10 0 R/R[0 0 9 9]>>", b"<</N 120 0 R/V 120 0 R/P 11 0 R>>"]
        + [b"<</Type/Thread/F 120 0 R/I<</Title(SECRET-TITLE-1)>>>>"],
        "root": b"/Threads[122 0 R]",
    },
    "outline": {
        "root": b"/Outlines 120 0 R",
        "more": [
            b"<</Type/Outlines/First 121 0 R/Last 121 0 R>>",
            b"<</Title(SECRET-TITLE-1)/Parent 120 0 R/Dest[11 0 R]>>",
        ],
    },
    "attachment-of-the-file": {
        "root": b"/Names<</EmbeddedFiles<</Names[(a)120 0 R]>>>>/AF[120 0 R]",
        "more": [b"<</Type/Filespec/F(a)/EF<</F 121 0 R>>>>", stream(b"SECRET-FILE-1")],
    },
    "private-data": {
        "page": b"/PieceInfo<</App<</Private 120 0 R>>>>",
        "more": [b"<</Pages[11 0 R]/T(SECRET-APP-1)>>"],
    },
    "page-that-was-deleted": {
        **LINK,
        "more": [link(b"/P 121 0 R"), b"<</Type/Page/Contents 122 0 R/MediaBox[0 0 9 9]>>", stream(b"SECRET-GONE-1")],
    },
    "page-without-a-type": {
        **LINK,
        "more": [
            link(b"/Dest[121 0 R]/P 121 0 R"),
            b"<</Contents 122 0 R/MediaBox[0 0 9 9]>>",
            stream(b"SECRET-GONE-1"),
        ],
    },
    # 所有的页共用一份资源，登记着每一页的图片
    "shared-images": {"resources": ALL},
    "shared-images-apart": {"resources": b"/XObject 120 0 R", "more": [b"<</Im0 105 0 R/Im1 106 0 R/Im2 107 0 R>>"]},
    "shared-spoken-text": {
        "resources": ALL + b"/Properties<</P0<</ActualText(MINE)>>/P1<</ActualText(SECRET-SPOKEN-1)>>/P2 120 0 R>>",
        "more": [b"<</ActualText(SECRET-SPOKEN-2)>>"],
        "content": b"/Span /P0 BDC EMC\n",
    },
    # 图片画在表单里，表单也用那一份资源
    "shared-images-inside": {
        "resources": ALL[:-2] + b"/Fm 120 0 R>>",
        "content": b"q 1 0 0 1 200 0 cm /Fm Do Q\n",
        "more": [form(b"q 60 0 0 60 40 40 cm /Im0 Do Q", b"/BBox[0 0 400 600]/Resources<<" + ALL + b">>")],
    },
}


def insides(data):
    """文件里能找到的一切：原始的字节、每段解开的数据、每个对象写成的字。"""
    found = [data]
    for start in re.finditer(rb"stream\r?\n", data):
        try:
            found.append(zlib.decompressobj().decompress(data[start.end() :]))
        except zlib.error:
            continue  # 没压缩的，原始字节里就有
    reader = pypdf.PdfReader(io.BytesIO(data))
    numbers = {*reader.xref_objStm, *(number for table in reader.xref.values() for number in table)}
    for number in numbers - {0}:
        item = reader.get_object(number)
        found.append(repr(item).encode())
        if hasattr(item, "get_data"):
            found.append(item.get_data())
    return b"\n".join(found)


def secrets(data):
    """``{第几页: 找到的记号}``，页从 0 起。"""
    found = {}
    for what, page in re.findall(rb"SECRET-([A-Z]+)-(\d)", insides(data)):
        found.setdefault(int(page), set()).add(what.decode())
    return found


def count(data, kind):
    """文件里有几个这一类的对象，用不用得上都算。"""
    reader = pypdf.PdfReader(io.BytesIO(data))
    items = [reader.get_object(number) for number in reader.xref[0] if number]
    return sum(isinstance(item, dict) and kind(item) for item in items)


def is_page(item):
    return item.get("/Type") == "/Page" or "/MediaBox" in item


def assert_only(body, pages, what):
    """导出的文件里只有原件的这几页，``pages`` 里 None 是空白页。"""
    chosen = {page for page in pages if page is not None}
    found = secrets(body)
    assert set(found) == chosen, f"{what}：文件里还有 {found}"
    assert all({"TEXT", "IMAGE", "NOTE"} <= found[page] for page in chosen), what
    assert len(pypdf.PdfReader(io.BytesIO(body)).pages) == len(pages)
    assert count(body, is_page) == len(pages)
    assert count(body, lambda item: item.get("/Subtype") == "/Image") == len(chosen)


@pytest.mark.parametrize("name", TIES)
def test_the_pages_that_were_not_chosen_are_not_in_the_file(tmp_path, name):
    body, screens = exported(tmp_path, document(**TIES[name]), "first", ways=WAYS)
    assert_only(body, [0], name)
    assert_same_picture(both_views(body)[1], screens[0], name)


# 怎么导入、要导出白板上的哪几页、导出的每一页是原件的第几页
WAYS = {
    "first": (None, [0], [0]),
    "two-of-three": (None, [0, 2], [0, 2]),
    "imported-some": (([0, 2], False), None, [0, 2]),
    "imported-some-then-one": (([0, 1], False), [0], [0]),
    "with-blanks": (([0, 1], True), None, [0, None, 1, None]),
    "with-blanks-then-one": (([0, 1], True), [0, 1], [0, None]),
}


def everything():
    """一份什么牵连都有的。第 1 页有五个链接：到第 2 页、到第 3 页、按名字到第 3 页、网址、按第几页到第 2 页。"""
    links = [b"/Dest[11 0 R/Fit]", b"/A<</S/GoTo/D[12 0 R/XYZ 1 2 0]>>", b"/A<</S/GoTo/D(three)>>"]
    links += [b"/A<</S/URI/URI(https://example.com)>>", b"/Dest[1/Fit]"]
    return document(
        first=b"".join(b" %d 0 R" % number for number in range(120, 125)),
        more=[link(what) for what in links] + [b"<</Names[(three)[12 0 R/FitH 7]]>>"],
        root=b"/Names<</Dests 125 0 R>>/OpenAction[11 0 R/Fit]",
        resources=ALL,
    )


def targets(body):
    """第 1 页的每个链接：指到的第几页（从 0 起）和怎么显示，或者网址；没有目标的是 None。"""
    reader = pypdf.PdfReader(io.BytesIO(body))
    numbers = [page.indirect_reference.idnum for page in reader.pages]
    found = []
    for item in (item.get_object() for item in reader.pages[0]["/Annots"]):
        if item["/Subtype"] != "/Link":
            continue
        action = item.get("/A")
        action = action.get_object() if action is not None else {}
        place = item.get("/Dest") or action.get("/D")
        if place is not None:
            assert isinstance(place, list), place
            found.append((numbers.index(place[0].idnum), *place[1:]))
        else:
            found.append(action.get("/URI"))
    return found


@pytest.mark.parametrize(
    "way, expected",
    [
        ("first", [None, None, None, "url", None]),
        ("two-of-three", [None, (1, "/XYZ", 1, 2, 0), (1, "/FitH", 7), "url", None]),
        ("imported-some", [None, (1, "/XYZ", 1, 2, 0), (1, "/FitH", 7), "url", None]),
        ("imported-some-then-one", [None, None, None, "url", None]),
        ("with-blanks", [(2, "/Fit"), None, None, "url", (2, "/Fit")]),
        ("with-blanks-then-one", [None, None, None, "url", None]),
    ],
)
def test_links_go_to_the_chosen_pages_and_nowhere_else(tmp_path, way, expected):
    """指到选中的页的指对新的那一页，别的去掉目标、样子留着，网址不动。"""
    body, screens = exported(tmp_path, everything(), way, ways=WAYS)
    assert_only(body, WAYS[way][2], way)
    assert targets(body) == [("https://example.com" if want == "url" else want) for want in expected]
    for index, screen in enumerate(screens):
        if screen is not None:
            assert_same_picture(both_views(body, index)[1], screen, (way, index))


def test_a_copied_board_with_an_added_blank_page_leaves_out_the_rest(tmp_path):
    """导入以后插一页空白、复制整块白板，再从副本里导出几页，写过字的也一样。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, everything())
            added = await client.post(f"/api/board/{board_id}/pages", json={"action": "insert-after", "page": 0})
            assert added.status == 200, await added.text()
            ws, _ = await connect(client, board=board_id)
            await ws.send_json({"t": "duplicate", "board": board_id})
            boards = (await until(ws, "boards"))["boards"]
            copy = next(board["id"] for board in boards if board["name"].endswith("副本"))
            await ws.send_json({"t": "sel", "board": copy})
            assert (await until(ws, "switch"))["board"]["id"] == copy
            boxes = await page_boxes(client, copy)
            await draw(ws, [ink("over", boxes[0], OVER)])
            response = await export(client, copy, format="pdf", select=[0, 1, 3])
            assert response.status == 200, await response.text()
            body = await response.read()
            await ws.close()
            return body

    body = run(main())
    assert_only(body, [0, None, 2], "copy")
    assert targets(body) == [None, (2, "/XYZ", 1, 2, 0), (2, "/FitH", 7), "https://example.com", None]
    assert_on_top(both_views(body)[1], "copy")


def test_hidden_layers_stay_hidden_and_other_pages_layers_stay_out(tmp_path):
    """屏幕上藏着的图层，只导出那一页也还藏着。"""
    layer = b"<</Type/OCG/Name(%s)>>"
    layers = b"/OCProperties<</OCGs[120 0 R 121 0 R 122 0 R]/D<</OFF[121 0 R 122 0 R]/ON[120 0 R]"
    data = document(
        content=b"/OC /Hidden BDC 1 0 0 rg 40 300 100 60 re f EMC /OC /Seen BDC 0 1 0 rg 200 300 100 60 re f EMC\n",
        resources=ALL + b"/Properties<</Seen 120 0 R/Hidden 121 0 R/Other 122 0 R>>",
        more=[layer % b"seen", layer % b"hidden", layer % b"SECRET-LAYER-1"],
        root=layers + b"/Order[(SECRET-TITLE-1)[122 0 R 121 0 R 120 0 R]]>>>>",
    )
    body, screens = exported(tmp_path, data, "first", ways=WAYS)
    assert area_of(screens[0], "#00ff00") and not area_of(screens[0], RED)
    assert_only(body, [0], "layers")
    assert_same_picture(both_views(body)[1], screens[0], "layers")
