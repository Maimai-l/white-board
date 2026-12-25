"""写在原件批注、表单域上面的笔迹，导出后仍然在上面（033 的 B10）；已经填好的表单，屏幕上看得见（B11）。

都是黑盒：导入、写字、导出，看渲染出来的图。阅读器有的画表单域、有的不画，两种都要对。
"""

import io

import pytest

from tests.pdf_here import pdf_here
from tests.test_export import Image, connect, draw, export, line, make_client, pdf_images, pdfium, pypdf, run
from tests.test_export_odd_pages import GREEN, MEDIA, RED, area_of, import_pdf, page_boxes, raw_pdf, screen_page, stream
from whiteboard import annots, docs

PAINT = b".8 1 .8 rg 0 0 200 40 re f"
RECT = b"/Rect[100 400 300 440]"  # 页面上是 (100, 160) 到 (300, 200)
OVER = (60, 180, 340, 180)  # 横穿批注的一笔
MISS = (60, 260, 340, 260)
BLOCK = b"0 0 1 rg 300 40 60 40 re f"


def form(content=PAINT, extra=b"/BBox[0 0 200 40]/Resources<<>>"):
    return stream(content).replace(b"<<", b"<</Type/XObject/Subtype/Form" + extra, 1)


def annot(kind, extra=b"", rect=RECT, look=b"/AP<</N 101 0 R>>", flags=b"/F 4"):
    return b"<</Type/Annot/Subtype/" + kind + rect + look + flags + extra + b">>"


def annotated(item, *more, page=MEDIA, content=BLOCK, form_fields=None, acroform=b""):
    """一页，上面一个批注（100 号对象），101 号起是 ``more``。

    ``form_fields`` 是 AcroForm 的 /Fields 里的内容，``acroform`` 是 AcroForm 里别的项。
    """
    data = raw_pdf(page + b"/Annots[100 0 R]", content=content, more=[item, *more])
    if form_fields is not None:
        root = b"<</Type/Catalog/Pages 2 0 R>>"
        assert data.count(root) == 1
        # 直接加在文件里会让后面对象的位置错开：放在 trailer 后面再写一份目录（增量更新）
        start = len(data) + 1
        catalog = b"1 0 obj\n<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[%s]%s>>>>\nendobj\n" % (
            form_fields,
            acroform,
        )
        previous = int(data.rsplit(b"startxref\n", 1)[1].split()[0])
        table = b"xref\n1 1\n%010d 00000 n \ntrailer\n<</Size 200/Root 1 0 R/Prev %d>>\nstartxref\n%d\n%%%%EOF" % (
            start,
            previous,
            start + len(catalog),
        )
        data = data + b"\n" + catalog + table
    return data


def field(extra=b"/FT/Tx/T(name)/V(Field value)", **kwargs):
    return annot(b"Widget", extra, **kwargs)


def both_views(data, index=0):
    """导出的一页在两种阅读器里的样子：不画表单域的，和画的。"""
    images = []
    for forms in (False, True):
        pdf = pdfium.PdfDocument(data)
        try:
            if forms:
                pdf.init_forms()
            page = pdf[index]
            images.append(page.render(scale=1).to_pil().convert("RGB").copy())
            page.close()
        finally:
            pdf.close()
    return images


def ink(name, box, ends, **kwargs):
    x, y = box[:2]
    return line(name, x + ends[0], y + ends[1], x + ends[2], y + ends[3], width=8, **{"color": RED, **kwargs})


def annots_of(data, index=0):
    return [item.get_object() for item in pypdf.PdfReader(io.BytesIO(data)).pages[index].get("/Annots", [])]


def roundtrip(tmp_path, data, *ends):
    """导入、每组 ``ends`` 写一笔、导出。返回 ``(屏幕上的页面图, 导出的 PNG, 导出的 PDF)``。"""

    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            box = (await page_boxes(client, board_id))[0]
            if ends:
                await draw(ws, [ink(f"s{i}", box, end) for i, end in enumerate(ends)])
            screen = await screen_page(client, board_id, 0, box[2])
            bodies = []
            for body in ({"format": "png", "dpi": 72, "select": [0]}, {"format": "pdf"}):
                response = await export(client, board_id, **body)
                assert response.status == 200, await response.text()
                bodies.append(await response.read())
            await ws.close()
        return screen, Image.open(io.BytesIO(bodies[0])).convert("RGB"), bodies[1]

    return run(main())


def covered(image, y):
    """页面中间这一高度上是批注的底色（浅绿）。页面图是 JPEG，颜色会差一点。"""
    return all(abs(a - b) <= 4 for a, b in zip(image.getpixel((200, y)), (204, 255, 204)))


def assert_on_top(image, what):
    """横穿批注的那一笔从头到尾都看得见，批注的底色也还在。"""
    assert area_of(image, RED, None) is not None, what
    row = [image.getpixel((x, 180)) for x in range(64, 337)]
    assert all(r > 200 and g < 60 and b < 60 for r, g, b in row), f"{what}：笔迹被盖住了"
    assert covered(image, 170), f"{what}：批注的底色没了"


KINDS = ["FreeText", "Square", "Circle", "Line", "Polygon", "Highlight", "Stamp", "Ink", "Caret"]


@pytest.mark.parametrize("kind", KINDS)
def test_ink_over_an_annotation_stays_on_top(tmp_path, kind):
    screen, png, pdf = roundtrip(tmp_path, annotated(annot(kind.encode()), form()), OVER)
    assert covered(screen, 180)
    for image, what in zip((png, *both_views(pdf)), ("PNG", "PDF", "画表单域的阅读器")):
        assert_on_top(image, what)
    (item,) = annots_of(pdf)  # 原来的批注还在文件里
    assert item["/Subtype"] == "/" + kind


FIELDS = {
    "text": annotated(field(), form(), form_fields=b"100 0 R"),
    # 勾选框：外观按状态分，当前状态写在 /AS
    "checkbox": annotated(
        field(b"/FT/Btn/T(ok)/V/Yes/AS/Yes", look=b"/AP<</N<</Yes 101 0 R/Off 102 0 R>>>>"),
        form(),
        form(b"1 0 0 rg 0 0 200 40 re f"),
        form_fields=b"100 0 R",
    ),
    "rotated-page": annotated(field(), form(), page=MEDIA + b"/Rotate 180", form_fields=b"100 0 R"),
    # 外观自己带矩阵、框不从 0 开始、比 /Rect 小：要拉到盖满 /Rect
    "own-matrix": annotated(
        field(),
        form(b".8 1 .8 rg 10 10 20 50 re f", b"/BBox[10 10 30 60]/Matrix[0 1 -1 0 7 9]/Resources<<>>"),
        form_fields=b"100 0 R",
    ),
    "rect-reversed": annotated(field(rect=b"/Rect[300 440 100 400]"), form(), form_fields=b"100 0 R"),
    # 原件的内容没有收拾干净，整个包起来的那种页（B7）
    "messy-page": annotated(
        field(), form(), content=BLOCK + b" .5 0 0 .5 0 0 cm Q 1 g 0 0 9 9 re f", form_fields=b"100 0 R"
    ),
    "no-resources": annotated(field(), form(PAINT, b"/BBox[0 0 200 40]"), form_fields=b"100 0 R"),
}


@pytest.mark.parametrize("name", FIELDS)
def test_ink_over_a_form_field_stays_on_top(tmp_path, name):
    """屏幕、PNG 上看得见已经填好的内容；笔迹在它上面；导出以后填的数据还在。"""
    data = FIELDS[name]
    turned = name == "rotated-page"
    over = (60, 420, 340, 420) if turned else OVER
    screen, png, pdf = roundtrip(tmp_path, data, over)
    images = [screen, png, *both_views(pdf)]
    if turned:
        images = [image.rotate(180) for image in images]
    assert covered(images[0], 180), "屏幕上看不见填好的内容"
    for image, what in zip(images[1:], ("PNG", "PDF", "画表单域的阅读器")):
        assert_on_top(image, what)
    fields = pypdf.PdfReader(io.BytesIO(pdf)).get_fields()
    assert [str(f["/V"]) for f in fields.values()] == ["/Yes" if name == "checkbox" else "Field value"]
    if name == "checkbox":
        assert set(annots_of(pdf)[0]["/AP"]["/N"]) == {"/Yes", "/Off"}


TYPED = b"/FT/Tx/T(name)/V(HHHHHH)/DA(/Helv 30 Tf 0 g)"
CHOSEN = b"/FT/Ch/Ff 131072/Opt[(HHHHHH)(II)]/T(name)/V(HHHHHH)/DA(/Helv 30 Tf 0 g)"
STALE = b"/AP<</N 101 0 R>>"
# 程序填的表单常常只写值：外观是空的或者没有，靠阅读器按值现画
UNDRAWN = {
    "stale-text": (field(TYPED, look=STALE), b"/NeedAppearances true"),
    "stale-choice": (field(CHOSEN, look=STALE), b"/NeedAppearances true"),
    "no-appearance": (field(TYPED, look=b""), b""),
}


def letters(image):
    """表单域里有多少黑色的像素（填的字）。"""
    return sum(max(image.getpixel((x, y))) < 80 for x in range(100, 300) for y in range(160, 200))


@pytest.mark.parametrize("name", UNDRAWN)
def test_a_value_the_reader_has_to_draw_is_not_lost(tmp_path, name):
    """文件里的外观过时了、没有外观的表单域：画进页面的是屏幕上看到的样子，不能画成空的。"""
    item, acroform = UNDRAWN[name]
    data = annotated(item, form(b"/Tx BMC EMC"), form_fields=b"100 0 R", acroform=acroform)
    screen, png, pdf = roundtrip(tmp_path, data, OVER)
    assert letters(screen) > 300
    for image, what in zip((png, *both_views(pdf)), ("PNG", "PDF", "画表单域的阅读器")):
        row = [image.getpixel((x, 180)) for x in range(64, 337)]
        assert all(r > 200 and g < 60 and b < 60 for r, g, b in row), f"{what}：笔迹被盖住了"
        assert letters(image) > 150, f"{what}：填的字没了"
    (kept,) = pypdf.PdfReader(io.BytesIO(pdf)).get_fields().values()
    assert kept["/V"] == "HHHHHH"


def test_a_value_that_cannot_be_drawn_stays_a_field(tmp_path, monkeypatch, caplog):
    """按值画不出外观：表单域留在原样（阅读器自己会画），不能拿过时的外观顶替。"""

    def fail(self, *args, **kwargs):
        raise pdfium.PdfiumError("no")

    monkeypatch.setattr(pdfium.PdfDocument, "save", fail)
    pdf_here(monkeypatch)
    item, acroform = UNDRAWN["stale-text"]
    data = annotated(item, form(b"/Tx BMC EMC"), form_fields=b"100 0 R", acroform=acroform)
    _, _, pdf = roundtrip(tmp_path, data, OVER)
    (kept,) = annots_of(pdf)
    assert kept["/F"] == 4 and kept["/AP"]["/N"].get_data() == b"/Tx BMC EMC"
    assert letters(both_views(pdf)[1]) > 300
    assert "annots.drawn_by_pdfium" in caplog.text


def test_a_filled_form_shows_in_the_thumbnail_and_the_import_dialog(tmp_path):
    async def main():
        async with make_client(tmp_path) as (client, _app):
            board_id = await import_pdf(client, FIELDS["text"])
            thumb = await (await client.get(f"/api/doc/{board_id}/0?w=200")).read()
            staged = await (await client.post("/api/doc/stage?name=form.pdf", data=FIELDS["text"])).json()
            dialog = await (await client.get(f"/api/doc/stage/{staged['stage']}/0?w=200")).read()
        return thumb, dialog

    for body in run(main()):
        r, g, b = Image.open(io.BytesIO(body)).convert("RGB").getpixel((100, 90))
        assert g > 245 and r < 215 and b < 215


def test_only_what_the_ink_touches_is_changed(tmp_path):
    """没碰到的批注、表单域，和链接、便笺、附件一样，一个字节都不变。斜着经过的一笔，包围盒里有、笔画没碰到的不算。"""
    items = [
        annot(b"Square", rect=b"/Rect[40 500 80 540]"),  # 斜线碰到
        form(),
        annot(b"Square", rect=b"/Rect[300 500 340 540]"),  # 在斜线的包围盒里，但是没碰到
        field(rect=b"/Rect[40 200 80 240]"),  # 同上
        annot(b"Link", b"/A<</S/URI/URI(https://example.com)>>", rect=b"/Rect[40 480 90 560]", look=b""),
        annot(b"Text", b"/Contents(note)", rect=b"/Rect[50 490 70 510]"),
        annot(b"FileAttachment", rect=b"/Rect[50 490 70 510]"),
        annot(b"Stamp", rect=b"/Rect[40 500 80 540]", flags=b"/F 2"),  # 本来就隐藏的，不能画出来
        annot(b"Stamp", rect=b"/Rect[40 500 80 540]", flags=b"/F 32"),
    ]
    refs = b" ".join(b"%d 0 R" % n for n in (100, 102, 103, 104, 105, 106, 107, 108))
    data = raw_pdf(MEDIA + b"/Annots[" + refs + b"]", content=BLOCK, more=items)
    _, _, pdf = roundtrip(tmp_path, data, (40, 60, 360, 420))
    before, after = annots_of(data), annots_of(pdf)
    assert len(after) == len(before) == 8
    # 引用的编号会变，比内容
    plain = [{k: str(v) for k, v in item.items() if k != "/AP"} for item in before + after]
    assert plain[1:8] == plain[9:16]
    assert plain[0] != plain[8]
    assert after[1]["/AP"]["/N"].get_data() == PAINT == after[2]["/AP"]["/N"].get_data()


def test_a_note_on_an_annotation_can_still_be_opened(tmp_path):
    """附了话的批注不隐藏（隐藏了话就看不到），没附话的隐藏。"""
    for extra, hidden in ((b"/Contents(see page 3)", False), (b"/Contents( )", True), (b"", True)):
        data = annotated(annot(b"Square", extra + b"/Popup 102 0 R"), form(), annot(b"Popup", look=b"", flags=b""))
        _, _, pdf = roundtrip(tmp_path / str(len(extra)), data, OVER)
        (item,) = annots_of(pdf)
        assert bool(item["/F"] & 2) is hidden
        for image in both_views(pdf):
            assert_on_top(image, extra)


BROKEN = {
    "no-appearance": annot(b"Square", look=b""),
    "appearance-null": annot(b"Square", look=b"/AP null"),
    "appearance-missing": annot(b"Square", look=b"/AP<</N 99 0 R>>"),
    "appearance-a-number": annot(b"Square", look=b"/AP<</N 7>>"),
    "appearance-no-states": annot(b"Widget", b"/FT/Btn/T(a)", look=b"/AP<</N<<>>>>"),
    "state-missing": annot(b"Widget", b"/FT/Btn/T(a)/AS/Gone", look=b"/AP<</N<</Yes 101 0 R>>>>"),
    "no-rect": annot(b"Square", rect=b""),
    "rect-three-numbers": annot(b"Square", rect=b"/Rect[1 2 3]"),
    "rect-names": annot(b"Square", rect=b"/Rect[/a /b /c /d]"),
    "rect-empty": annot(b"Square", rect=b"/Rect[200 420 200 420]"),
    "rect-enormous": annot(b"Square", rect=b"/Rect[-1e30 -1e30 1e30 1e30]"),
    "rect-half-outside": annot(b"Square", rect=b"/Rect[-5000 400 300 440]"),
    "flags-a-name": annot(b"Square", flags=b"/F/Print"),
    "no-kind": b"<</Type/Annot" + RECT + b"/AP<</N 101 0 R>>>>",
    "a-number": b"7",
    "a-null": b"null",
    "an-array": b"[1 2]",
    "missing-popup": annot(b"Square", b"/Popup 99 0 R/IRT 99 0 R"),
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_broken_annotation_does_not_stop_the_export(tmp_path, name):
    """写坏的批注：照样导得出来，没被它盖住的笔迹都在。"""
    _, _, pdf = roundtrip(tmp_path, annotated(BROKEN[name], form()), OVER, MISS)
    for image in both_views(pdf):
        assert all(image.getpixel((x, 260))[1] < 60 for x in range(64, 337))
        assert image.getpixel((330, 540)) == (0, 0, 255)


@pytest.mark.parametrize(
    "entry", [b"/Annots null", b"/Annots 99 0 R", b"/Annots 7", b"/Annots[]", b"/Annots[99 0 R null]"]
)
def test_a_broken_list_of_annotations_does_not_stop_the_export(tmp_path, entry):
    _, _, pdf = roundtrip(tmp_path, raw_pdf(MEDIA + entry, content=BLOCK), OVER)
    assert area_of(pdf_images(pdf)[0], RED) is not None


@pytest.mark.parametrize("acroform", [b"99 0 R", b"100 0 R 100 0 R null 99 0 R", b"7", b"[100 0 R]"])
def test_a_broken_form_still_opens(tmp_path, acroform):
    """表单的字段表写坏了：页面照样打得开、导得出来。"""
    screen, png, pdf = roundtrip(tmp_path, annotated(field(), form(), form_fields=acroform), MISS)
    assert screen.getpixel((330, 540))[2] > 240
    assert area_of(png, RED) is not None and area_of(pdf_images(pdf)[0], RED) is not None


def test_an_annotation_shared_by_two_pages_changes_on_one(tmp_path):
    """两页用同一个批注对象，只在第 1 页的上面写了字：第 2 页的批注照旧。"""
    page = MEDIA + b"/Annots[100 0 R]"
    _, _, pdf = roundtrip(tmp_path, raw_pdf(page, page, content=BLOCK, more=[annot(b"Stamp"), form()]), OVER)
    for image in both_views(pdf):
        assert_on_top(image, "第 1 页")
    for image in both_views(pdf, 1):
        assert covered(image, 180)
    assert annots_of(pdf, 1)[0]["/F"] == 4


def test_a_form_that_cannot_be_read_is_drawn_without_its_fields(tmp_path, monkeypatch, caplog):
    """pdfium 建不起表单环境：退回不画表单域，记一行日志。"""

    def fail(self, config=None):
        raise pdfium.PdfiumError("Initializing form env failed")

    monkeypatch.setattr(pdfium.PdfDocument, "init_forms", fail)
    pdf_here(monkeypatch)
    path = tmp_path / "form.pdf"
    path.write_bytes(FIELDS["text"])
    body, _ = docs.render_page(path, 0, 400)
    assert Image.open(io.BytesIO(body)).convert("RGB").getpixel((330, 540))[2] > 240
    assert "form.pdf 的表单读不了" in caplog.text


def test_ink_erased_from_an_annotation_no_longer_touches_it(tmp_path):
    """压在批注上的那一段被擦掉了，剩下的没碰到批注：批注不变。对照：不擦就变。"""
    data = annotated(annot(b"Stamp"), form())

    async def main(erased):
        async with make_client(tmp_path / str(erased)) as (client, _app):
            board_id = await import_pdf(client, data)
            ws, _ = await connect(client, board=board_id)
            box = (await page_boxes(client, board_id))[0]
            x, y = box[:2]
            stroke = ink("s", box, OVER, color=GREEN)
            if erased:
                stroke["m"] = [[15, x + 80, y + 180, x + 320, y + 180]]  # 半径，然后是橡皮经过的点
            await draw(ws, [stroke])
            response = await export(client, board_id, format="pdf")
            body = await response.read()
            await ws.close()
        return body

    kept, gone = (run(main(erased)) for erased in (True, False))
    assert [annots_of(body)[0]["/F"] for body in (kept, gone)] == [4, 6]
    assert area_of(pdf_images(kept)[0], GREEN) is not None


def colors_of(pdf, *points):
    """这些点（页面坐标，从左上角算）在两种阅读器里的颜色。"""
    return [[image.getpixel(point) for point in points] for image in both_views(pdf)]


def test_annotations_drawn_by_an_earlier_export_keep_their_look(tmp_path):
    """导出过的文件再导入、写到另一个批注上、再导出：上次画进页面的批注不变样。

    上次画的外观用名字登记在页面上，这次的不能用同一个名字。名字里是对象编号，这里把每个编号都占上。
    """
    blue = form(b"0 0 1 rg 0 0 8 8 re f", b"/BBox[0 0 8 8]/Resources<<>>")
    names = b"".join(b"/WBan%d 102 0 R" % number for number in range(1, 400))
    page = MEDIA + b"/Annots[100 0 R]/Contents 3 0 R/Resources<</XObject<<" + names + b">>>>"
    used = b" ".join(b"q 1 0 0 1 %d %d cm /WBan%d Do Q" % (n % 40 * 10, 60 + n // 40 * 10, n) for n in range(1, 400))
    data = raw_pdf(page, common=b"", content=used, more=[annot(b"Stamp"), form(), blue])
    _, _, pdf = roundtrip(tmp_path, data, OVER)
    spots = [(n % 40 * 10 + 4, 600 - 64 - n // 40 * 10) for n in range(1, 400)]
    assert colors_of(pdf, *spots) == [[(0, 0, 255)] * 399] * 2
    for image in both_views(pdf):
        assert_on_top(image, "这次碰到的批注")


YELLOW, LIME, CYAN = (255, 255, 0), (0, 255, 0), (0, 255, 255)


def paint(color):
    return form(b"%d %d %d rg 0 0 200 40 re f" % tuple(value // 255 for value in color))


# 叠着的几个批注，按 /Annots 里的先后（后面的画在上面）；笔迹只碰到最右边那个
STACKS = {
    "two": [("Square", b"/Rect[60 400 200 440]", LIME), ("Stamp", b"/Rect[160 400 340 440]", YELLOW)],
    # 一层压一层：最下面的和笔迹碰到的那个不挨着
    "three": [
        ("Square", b"/Rect[60 400 140 440]", CYAN),
        ("Square", b"/Rect[120 400 220 440]", LIME),
        ("Stamp", b"/Rect[200 400 340 440]", YELLOW),
    ],
    # 表单域画在别的批注上面，不管写在前面还是后面
    "field": [("Widget", b"/Rect[160 400 340 440]", YELLOW), ("Square", b"/Rect[60 400 200 440]", LIME)],
    "two-fields": [("Widget", b"/Rect[60 400 200 440]", LIME), ("Widget", b"/Rect[160 400 340 440]", YELLOW)],
}


@pytest.mark.parametrize("name", STACKS)
def test_annotations_keep_their_order(tmp_path, name):
    """笔迹碰到的批注画进页面以后，原来在它下面的不能反过来盖住它。"""
    stack = STACKS[name]
    more = [
        annot(kind.encode(), b"/FT/Tx/T(f%d)/V(x)" % i, rect=rect, look=b"/AP<</N %d 0 R>>" % (110 + i))
        for i, (kind, rect, _color) in enumerate(stack)
    ]
    more += [b"null"] * (10 - len(more)) + [paint(color) for _kind, _rect, color in stack]
    refs = b" ".join(b"%d 0 R" % (100 + i) for i in range(len(stack)))
    data = raw_pdf(
        MEDIA + b"/Annots[" + refs + b"]", content=BLOCK, more=more, root=b"/AcroForm<</Fields[" + refs + b"]>>"
    )
    screen, png, pdf = roundtrip(tmp_path, data, (260, 180, 320, 180))
    spots = [(x, 170) for x in range(64, 340, 4)]  # 从左到右穿过每一层
    want = [png.getpixel(spot) for spot in spots]
    assert YELLOW in want and LIME in want
    assert all(abs(a - b) < 60 for one, spot in zip(want, spots) for a, b in zip(one, screen.getpixel(spot)))
    assert colors_of(pdf, *spots) == [want, want]
    assert area_of(both_views(pdf)[1], RED) is not None


def test_fields_that_only_share_an_edge_can_still_be_filled_in(tmp_path):
    """表格里相邻的表单域压着一条边：只有写到的那个不能再填。"""
    more = [
        field(b"/FT/Tx/T(f%d)/V(x)" % i, rect=b"/Rect[100 %d 300 %f]" % (400 - 20 * i, 420.8 - 20 * i))
        for i in range(5)
    ]
    more[1:1] = [form()]  # field() 的外观是 101 号
    refs = b" ".join(b"%d 0 R" % n for n in (100, 102, 103, 104, 105))
    data = raw_pdf(
        MEDIA + b"/Annots[" + refs + b"]", content=BLOCK, more=more, root=b"/AcroForm<</Fields[" + refs + b"]>>"
    )
    _, _, pdf = roundtrip(tmp_path, data, (120, 230, 280, 230))
    assert [item["/F"] for item in annots_of(pdf)] == [4, 4, 6, 4, 4]


def test_a_page_full_of_annotations_does_not_take_minutes(tmp_path):
    """几千个互相不挨着的批注，每个都写到了：找叠在下面的不能两两去比。"""
    rows = [
        (b"/Rect[%d %d %d %d]" % (4 * (i % 100), y, 4 * (i % 100) + 3, y + 5))
        for i in range(4000)
        for y in [6 * (i // 100)]
    ]
    data = raw_pdf(
        MEDIA + b"/Annots[" + b" ".join(b"%d 0 R" % (101 + i) for i in range(4000)) + b"]",
        more=[form(), *(annot(b"Stamp", rect=rect, look=b"/AP<</N 100 0 R>>") for rect in rows)],
    )
    source = tmp_path / "many.pdf"
    source.write_bytes(data)
    calls = []
    real = annots._stacked
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(annots, "_stacked", lambda a, b: calls.append(1) or real(a, b))
        strokes = [ink(f"s{y}", (0, 0, 400, 600), (2, 600 - y, 398, 600 - y)) for y in range(2, 240, 6)]
        docs.export_pdf(source, strokes, tmp_path / "out.pdf")
        some = [ink("s", (0, 0, 400, 600), (2, 598, 200, 598))]
        docs.export_pdf(source, some, tmp_path / "out.pdf")
    assert len(calls) < 40_000  # 两两比是八百万次


YES_NO = b"/AP<</N<</Yes 101 0 R/Off 102 0 R>>>>"
FORM = {"form_fields": b"100 0 R"}
# 屏幕上不画的表单域
UNSEEN = {
    "invisible": (field(flags=b"/F 1"), FORM),
    "invisible-printed": (field(flags=b"/F 5"), FORM),
    "unknown-type-invisible": (field(b"/FT/Foo/T(a)/V(x)", flags=b"/F 5"), FORM),
    "no-form": (field(), {}),
    "no-type": (field(b"/T(name)/V(x)"), FORM),
    "checked-no-state": (field(b"/FT/Btn/T(a)/V/Yes", look=YES_NO), FORM),
    "unchecked-no-state": (field(b"/FT/Btn/T(a)/V/Off", look=YES_NO), FORM),
    "radio-no-state": (field(b"/FT/Btn/Ff 32768/T(a)/V/Yes", look=YES_NO), FORM),
    "state-without-look": (field(b"/FT/Btn/T(a)/V/Yes/AS/Gone", look=YES_NO), FORM),
    "checkbox-one-look": (field(b"/FT/Btn/T(a)/V/Yes/AS/Yes"), FORM),
}


@pytest.mark.parametrize("name", UNSEEN)
def test_a_field_that_the_screen_does_not_show_is_not_drawn(tmp_path, name):
    """屏幕上看不见的表单域，写了字导出也不能冒出来；填的值还在文件里。"""
    item, kwargs = UNSEEN[name]
    data = annotated(item, form(), form(b"1 .8 .8 rg 0 0 200 40 re f"), **kwargs)
    screen, png, pdf = roundtrip(tmp_path, data, OVER)
    assert min(screen.getpixel((200, 170))) > 250, "这种屏幕上是画的，测试写错了"
    for image in (png, *both_views(pdf)):
        assert image.getpixel((200, 170)) == (255, 255, 255)
        assert all(image.getpixel((x, 180))[1] < 60 for x in range(64, 337))
    (after,) = annots_of(pdf)
    assert str(after["/V"]) == str(annots_of(data)[0]["/V"])
    assert after["/F"] & 2  # 有的阅读器不管这些规则，照样会画，盖住笔迹


SEEN = {
    "checkbox": field(b"/FT/Btn/T(a)/V/Off/AS/Yes", look=YES_NO),  # 看 /AS，不看 /V
    "push-button": field(b"/FT/Btn/Ff 65536/T(a)"),
    "type-from-parent": field(b"/T(a)/Parent 103 0 R"),
    "not-listed": field(b"/FT/Sig/T(a)"),
    "invisible-signature": field(b"/FT/Sig/T(a)", flags=b"/F 5"),  # 这个标志管不到签名
    "unknown-type": field(b"/FT/Foo/T(a)"),
}


@pytest.mark.parametrize("name", SEEN)
def test_a_field_that_the_screen_shows_is_drawn(tmp_path, name):
    others = [form(), form(b"1 .8 .8 rg 0 0 200 40 re f"), b"<</FT/Ch/T(p)/Kids[100 0 R]>>"]
    fields = {"type-from-parent": b"103 0 R", "not-listed": b""}.get(name, b"100 0 R")
    screen, png, pdf = roundtrip(tmp_path, annotated(SEEN[name], *others, form_fields=fields), OVER)
    assert covered(screen, 170)
    for image in (png, *both_views(pdf)):
        assert_on_top(image, name)
