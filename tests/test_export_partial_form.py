"""填好的表单只导出几页，或者导入时只选了几页、插了空白页：表单域还在、看得见、能接着填（033 的 B12）。

都是黑盒：导入、写字、导出。看得见是拿 pdfium（Chrome 用的）画出来和屏幕比，能填是用 pdfium 点进去打字、存一份再读。
"""

import ctypes
import io

import pytest

from tests.test_export import Image, connect, draw, export, make_client, pdfium, pypdf, run
from tests.test_export_odd_pages import MEDIA, RED, area_of, import_pdf, page_boxes, raw_pdf, screen_page
from tests.test_export_over_annotations import BLOCK, both_views, form, ink

PAGES = 3
OVER = (60, 180, 340, 180)  # 横穿每页第一个表单域的一笔
FONT = b"/DR<</Font<</Helv<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>/DA(/Helv 12 Tf 0 g)"
DOT = b"0 0 0 rg 0 0 40 40 re f"


def filled_form(acroform=FONT, fields=b"", extra=(), first=b""):
    """三页的表单，每页四个域：

    * ``a0``……：值和外观都在自己身上；
    * ``name``：三页是同一个域，值、字体写在它们共同的上级里，外观要阅读器现画；
    * ``size``：单选，三页各一个选项，选的是第 2 页的；
    * ``who.first0``……：名字有两层，值在自己身上，外观现画。

    ``extra`` 是另外的对象（120 号起），``first`` 是第 1 页另外的批注，``fields`` 是另外的顶层表单域。
    """
    objects, pages = {}, []
    for page in range(PAGES):
        at = 100 + 10 * page
        widget = b"<</Type/Annot/Subtype/Widget/F 4/P %d 0 R" % (10 + page)
        objects[at] = (
            widget
            + b"/Rect[100 400 300 440]/FT/Tx/T(a%d)/V(VALUE%d)/DA(/Helv 20 Tf 0 g)/AP<</N 130 0 R>>>>" % (page, page)
        )
        objects[at + 1] = widget + b"/Rect[100 300 300 340]/Parent 131 0 R>>"
        on = b"/AS/%s" % (b"On1" if page == 1 else b"Off")
        look = b"/AP<</N<</On%d 134 0 R/Off 135 0 R>>>>" % page
        objects[at + 2] = widget + b"/Rect[100 200 140 240]/Parent 132 0 R" + on + look + b">>"
        objects[at + 3] = (
            widget
            + b"/Rect[100 100 300 140]/Parent 133 0 R/T(first%d)/FT/Tx/V(FIRST%d)/DA(/Helv 20 Tf 0 g)>>" % (page, page)
        )
        refs = b" ".join(b"%d 0 R" % (at + i) for i in range(4))
        pages.append(MEDIA + b"/Annots[" + refs + (first if page == 0 else b"") + b"]")
    kids = [b" ".join(b"%d 0 R" % (100 + 10 * page + i) for page in range(PAGES)) for i in range(4)]
    objects[130] = form()
    objects[131] = b"<</FT/Tx/T(name)/V(SHARED)/DA(/Helv 20 Tf 0 g)/Kids[" + kids[1] + b"]>>"
    objects[132] = b"<</FT/Btn/Ff 49152/T(size)/V/On1/Kids[" + kids[2] + b"]>>"
    objects[133] = b"<</T(who)/Kids[" + kids[3] + b"]>>"
    objects[134] = form(DOT, b"/BBox[0 0 40 40]/Resources<<>>")
    objects[135] = form(b"", b"/BBox[0 0 40 40]/Resources<<>>")
    for number, body in enumerate(extra, 140):
        objects[number] = body
    more = [objects.get(number, b"null") for number in range(100, max(objects) + 1)]
    root = b"/AcroForm<</Fields[" + kids[0] + b" 131 0 R 132 0 R 133 0 R" + fields + b"]" + acroform + b">>"
    return raw_pdf(*pages, root=root, content=BLOCK, more=more)


async def staged(client, data, pages, blanks=False):
    info = await (await client.post("/api/doc/stage?name=form.pdf", data=data)).json()
    made = await client.post(f"/api/doc/stage/{info['stage']}", json={"pages": pages, "blanks": blanks})
    assert made.status == 200, await made.text()
    return (await made.json())["board"]["id"]


# 怎么导入、要导出白板上的哪几页（None 是全部）、导出的每一页是原件的第几页（None 是空白页）
WAYS = {
    "whole": (None, None, [0, 1, 2]),
    "some": (None, [0, 2], [0, 2]),
    "one": (None, [1], [1]),
    "imported-some": (([1, 2], False), None, [1, 2]),
    "imported-out-of-many-then-one": (([0, 2], False), [1], [2]),
    "with-blanks": (([0, 1], True), None, [0, None, 1, None]),
}


def exported(tmp_path, data, way="whole", strokes=()):
    """导入、写字、导出。``strokes`` 是 ``(白板上第几页, 一笔的两头)``。返回 ``(导出的 PDF, 每一页在屏幕上的图)``。"""
    chosen, select, sources = WAYS[way]

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await (staged(client, data, *chosen) if chosen else import_pdf(client, data))
            ws, _ = await connect(client, board=board_id)
            boxes = await page_boxes(client, board_id)
            if strokes:
                await draw(ws, [ink(f"s{i}", boxes[page], ends) for i, (page, ends) in enumerate(strokes)])
            screens = [
                None if source is None else await screen_page(client, board_id, source, boxes[0][2])
                for source in sources
            ]
            response = await export(client, board_id, format="pdf", **({"select": select} if select else {}))
            assert response.status == 200, await response.text()
            body = await response.read()
            await ws.close()
        return body, screens

    return run(main())


def fields_of(data):
    """``{表单域的全名: 填的值}``，只有名字、没有值的不算。"""
    fields = pypdf.PdfReader(io.BytesIO(data)).get_fields() or {}
    return {name: str(field["/V"]) for name, field in fields.items() if "/V" in field}


def assert_same_picture(got, screen, what):
    """两张图一样。屏幕上的是 JPEG，字的边上会差一点，只看差得多的。"""
    from PIL import ImageChops

    assert got.size == screen.size, what
    worst = max(ImageChops.difference(got, screen).split(), key=lambda c: sum(c.histogram()[90:]))
    assert sum(worst.histogram()[90:]) < 20, (
        f"{what}：和屏幕上不一样，{worst.point(lambda v: 255 * (v >= 90)).getbbox()}"
    )


def type_into(data, index, x, y, text=None):
    """用 pdfium 点一页上的表单域，返回存出来的 PDF。``x``、``y`` 从页面左上角量。文本域全选、换成 ``text``。"""
    import pypdfium2.raw as raw

    pdf = pdfium.PdfDocument(data)
    try:
        pdf.init_forms()
        page = pdf[index]
        env, height = pdf.formenv, page.get_size()[1]
        kind = raw.FPDF_FORMFIELD_RADIOBUTTON if text is None else raw.FPDF_FORMFIELD_TEXTFIELD
        assert raw.FPDFPage_HasFormFieldAtPoint(env, page, x, height - y) == kind, "点不到"
        raw.FORM_OnLButtonDown(env, page, 0, x, height - y)
        raw.FORM_OnLButtonUp(env, page, 0, x, height - y)
        if text is not None:
            assert raw.FORM_SelectAllText(env, page)
            letters = ctypes.create_string_buffer(text.encode("utf-16-le") + b"\0\0")
            raw.FORM_ReplaceSelection(env, page, ctypes.cast(letters, raw.FPDF_WIDESTRING))
        raw.FORM_ForceToKillFocus(env)
        page.close()
        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()
    finally:
        pdf.close()


@pytest.mark.parametrize("way", WAYS)
def test_the_fields_look_the_same_as_on_the_screen(tmp_path, way):
    body, screens = exported(tmp_path, filled_form(), way)
    assert len(pypdf.PdfReader(io.BytesIO(body)).pages) == len(screens)
    for index, screen in enumerate(screens):
        if screen is None:
            continue
        # 屏幕上四个域都看得见，免得两边都是空的也算一样
        assert min(sum(max(screen.getpixel((x, y))) < 120 for x in range(100, 300)) for y in (280, 480)) > 10
        assert_same_picture(both_views(body, index)[1], screen, f"{way} 第 {index + 1} 页")


@pytest.mark.parametrize("way", WAYS)
def test_every_field_keeps_its_value_and_can_be_filled_in(tmp_path, way):
    body, _ = exported(tmp_path, filled_form(), way)
    sources = WAYS[way][2]
    want = {"name": "SHARED", "size": "/On1"}
    for source in sources:
        if source is not None:
            want |= {f"a{source}": f"VALUE{source}", f"who.first{source}": f"FIRST{source}"}
    assert fields_of(body) == want

    index = max(i for i, source in enumerate(sources) if source is not None)
    for y, name in ((180, f"a{sources[index]}"), (280, "name"), (480, f"who.first{sources[index]}")):
        assert fields_of(type_into(body, index, 200, y, "NEW")) == {**want, name: "NEW"}


def test_choosing_another_option_gives_the_same_value(tmp_path):
    """点选别的选项，存下来的值和在原件上点一样。一组选项在上级里的先后，和在页面上的先后可以不一样。"""
    option = b"<</Type/Annot/Subtype/Widget/F 4/Parent 143 0 R/AS/Off/AP<</N<</%d 134 0 R/Off 135 0 R>>>>/Rect[%d 20 %d 60]>>"
    extra = [option % (2 - i, 20 + 60 * i, 60 + 60 * i) for i in range(3)]
    extra.append(b"<</FT/Btn/Ff 49152/T(pick)/V/Off/Opt[(a)(b)(c)]/Kids[142 0 R 141 0 R 140 0 R]>>")
    data = filled_form(extra=extra, fields=b" 143 0 R", first=b" 140 0 R 141 0 R 142 0 R")

    def click(body, index, x, y, name):
        clicked = type_into(body, index, x, y)
        assert max(both_views(clicked, index)[1].getpixel((x, y))) < 80
        return fields_of(clicked)[name]

    some, _ = exported(tmp_path / "some", data, "some")
    one, _ = exported(tmp_path / "one", data, "one")
    for x in (40, 100, 160):
        assert click(some, 0, x, 560, "pick") == click(data, 0, x, 560, "pick")
    assert click(some, 1, 120, 380, "size") == click(data, 2, 120, 380, "size") == "/On2"
    assert click(one, 0, 120, 380, "size") == click(data, 1, 120, 380, "size") == "/On1"


@pytest.mark.parametrize("way", ["some", "one", "with-blanks"])
def test_ink_on_one_field_leaves_the_others(tmp_path, way):
    """笔迹压着一个域：它画进页面、值还在（B10）；同一页别的域照样看得见、能填。"""
    index = 0 if way != "one" else 1
    body, screens = exported(tmp_path, filled_form(), way, [(index, OVER)])
    got = both_views(body)[1]
    assert all(got.getpixel((x, 180)) == (255, 0, 0) for x in range(64, 337))
    source = WAYS[way][2][0]
    values = fields_of(body)
    assert values[f"a{source}"] == f"VALUE{source}"
    for image in (got, screens[0]):  # 压着的那个域不比，笔迹在上面
        image.paste((255, 255, 255), (50, 150, 350, 210))
    assert_same_picture(got, screens[0], way)
    assert fields_of(type_into(body, 0, 200, 280, "NEW")) == {**values, "name": "NEW"}


def test_a_page_without_fields_gets_no_form(tmp_path):
    """选的页上没有表单域：导出的文件里也没有表单。"""
    data = raw_pdf(
        MEDIA + b"/Annots[100 0 R]",
        MEDIA,
        MEDIA,
        content=BLOCK,
        root=b"/AcroForm<</Fields[100 0 R]>>",
        more=[b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 400 300 440]/FT/Tx/T(a)/V(x)/AP<</N 101 0 R>>>>", form()],
    )
    body, _ = exported(tmp_path, data, "one")
    assert "/AcroForm" not in pypdf.PdfReader(io.BytesIO(body)).trailer["/Root"]


def test_a_field_without_a_form_stays_invisible(tmp_path):
    """原件没有写表单，屏幕上不画表单域：导出几页时也不能画出来。"""
    data = filled_form()
    start = data.index(b"/AcroForm")
    data = data[:start] + b"/AcroNone" + data[start + 9 :]
    body, screens = exported(tmp_path, data, "one")
    assert_same_picture(both_views(body)[1], screens[0], "没有表单")


LOOSE = {
    # 上级列着它，它自己没写上级是谁
    "only-the-parent-knows": (
        b" 141 0 R",
        [
            b"<</Type/Annot/Subtype/Widget/F 4/Rect[20 20 60 60]/AS/Yes/AP<</N<</Yes 134 0 R/Off 135 0 R>>>>>>",
            b"<</FT/Btn/T(ok)/V/Yes/Kids[140 0 R]>>",
        ],
    ),
    # 表单里没有列
    "not-listed": (
        b"",
        [
            b"<</Type/Annot/Subtype/Widget/F 4/Rect[20 20 60 60]/FT/Btn/T(ok)/V/Yes/AS/Yes"
            b"/AP<</N<</Yes 134 0 R/Off 135 0 R>>>>>>"
        ],
    ),
}


@pytest.mark.parametrize("name", LOOSE)
def test_a_loosely_connected_field_looks_the_same(tmp_path, name):
    fields, extra = LOOSE[name]
    data = filled_form(FONT + b"/NeedAppearances true", fields=fields, extra=extra, first=b" 140 0 R")
    body, screens = exported(tmp_path, data, "some")
    assert max(screens[0].getpixel((40, 560))) < 80
    assert_same_picture(both_views(body)[1], screens[0], name)


def test_only_the_fields_of_the_chosen_pages_are_in_the_file(tmp_path):
    """别的页上填的内容不能悄悄留在导出的文件里；整份表单的计算次序、XFA 也不带：缺了页就对不上了。"""
    body, _ = exported(tmp_path, filled_form(FONT + b"/CO[100 0 R 110 0 R]/XFA(<xdp/>)/NeedAppearances true"), "one")
    reader = pypdf.PdfReader(io.BytesIO(body))
    everything = b"".join(repr(reader.get_object(n)).encode() for n in range(1, len(reader.xref[0]) + 1))
    assert b"VALUE1" in everything and b"VALUE0" not in everything and b"FIRST2" not in everything
    acroform = reader.trailer["/Root"]["/AcroForm"]
    assert acroform["/NeedAppearances"].value is True and "/Font" in acroform["/DR"]
    assert "/CO" not in acroform and "/XFA" not in acroform


BROKEN = {
    "parent-loop": (
        b" 140 0 R",
        [
            b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/Parent 141 0 R>>",
            b"<</T(x)/Parent 142 0 R>>",
            b"<</Parent 141 0 R>>",
        ],
    ),
    "own-parent": (b" 140 0 R", [b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/T(x)/Parent 140 0 R>>"]),
    "parent-missing": (b" 140 0 R", [b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/T(x)/Parent 999 0 R>>"]),
    "parent-a-number": (b" 140 0 R", [b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/T(x)/Parent 7>>"]),
    "not-a-reference": (b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/FT/Tx/T(x)/V(y)>>", []),
    "nothing-there": (b" 999 0 R null 7", []),
    "parents-very-deep": (
        b" 140 0 R",
        [b"<</Type/Annot/Subtype/Widget/Rect[0 0 9 9]/T(x)/Parent 141 0 R>>"]
        + [b"<</T(p)/Parent %d 0 R>>" % (142 + i) for i in range(150)],
    ),
}


@pytest.mark.parametrize("way", ["some", "with-blanks"])
@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_field_does_not_spoil_the_others(tmp_path, name, way):
    first, extra = BROKEN[name]
    body, screens = exported(tmp_path, filled_form(extra=extra, first=first), way)
    assert_same_picture(both_views(body)[1], screens[0], name)
    assert fields_of(body)["a0"] == "VALUE0"


def test_a_field_shared_by_two_pages_stays_on_both(tmp_path):
    """两页用同一个表单域对象。"""
    page = MEDIA + b"/Annots[100 0 R]"
    widget = b"<</Type/Annot/Subtype/Widget/F 4/Rect[100 400 300 440]/FT/Tx/T(a)/V(x)/AP<</N 101 0 R>>>>"
    data = raw_pdf(page, MEDIA, page, content=BLOCK, root=b"/AcroForm<</Fields[100 0 R]>>", more=[widget, form()])
    body, screens = exported(tmp_path, data, "some")
    for index, screen in enumerate(screens):
        assert_same_picture(both_views(body, index)[1], screen, f"第 {index + 1} 页")
    assert len(pypdf.PdfReader(io.BytesIO(body)).trailer["/Root"]["/AcroForm"]["/Fields"]) == 1
