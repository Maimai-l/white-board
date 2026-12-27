"""点一下打字，写到页面右边自动换行（docs/backlog/040-text-wrap-on-pages.md）。

用户 2026-12-24：「打字超出左右宽度的部分不会自动换行，而是延伸出去……pdf 里肯定得有」。

黑盒：像用户一样拿「文字」点一下、打字，看两块屏幕上的墨迹出没出页面、分成几行，再看导出的 PDF。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink, ink_box, is_red
from e2e.support import draw, new_board, open_mac, open_pages, wait_delivered, wait_strokes
from e2e.test_export_dialog import EXPORT, download
from e2e.test_export_matches_screen import import_image
from e2e.test_text import (
    EDITOR,
    SELECTION,
    STRIP,
    TEXT_MAC,
    box_on_screen,
    drag,
    drop,
    page_middle,
    text_pdf,
    texts,
    wait_text,
)
from e2e.test_text_on_screen import rows

Image = pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

CHINESE = "物体的加速度与所受合力成正比，与物体的质量成反比，加速度的方向与合力的方向相同。" * 2
ENGLISH = "The acceleration of an object depends on the net force acting upon it and on the mass of the object itself"
PAGE = 595  # 页面的宽（pt，也是白板的单位）
LINE = "Body line {} of a paragraph that fills the whole column from the left margin to the right"
BODY = text_pdf(11, body=LINE)  # 正文从 72 到大约 500，下半页是空的


def chars_of(pdf_bytes):
    """第一页上每个看得见的字：``(字, 左, 下, 右, 上)``，pt，y 朝上。"""
    pdf = pdfium.PdfDocument(pdf_bytes)
    page = pdf[0]
    text = page.get_textpage()
    found = []
    for i in range(text.count_chars()):
        char = text.get_text_range(i, 1)
        if char.strip():
            found.append((char, *text.get_charbox(i)))
    text.close()
    page.close()
    pdf.close()
    return found


BODY_RIGHT = max(right for _char, _left, _bottom, right, _top in chars_of(BODY))


def to_window(page, x, y):
    return page.evaluate("([x, y]) => __t.toWindow(x, y)", [x, y])


def look(page, zoom=1.6):
    """页面中间在窗口中间，左右两边露出一截页面外面：写出去的字看得到。"""
    page.evaluate("(zoom) => __t.zoomTo(zoom)", zoom)
    page_middle(page)


def open_pdf(page, data=BODY):
    drop(page, "讲义.pdf", "application/pdf", data)
    page.click(TEXT_MAC)
    look(page)
    page.wait_for_function("() => __t.bodySizesKnown()")


def click_board(page, x, y):
    """在白板坐标 ``(x, y)`` 点一下，等光标出来。"""
    page.mouse.click(*to_window(page, x, y))
    page.wait_for_selector(EDITOR, state="visible")


def paper(page, x0=0, x1=PAGE, y0=330, y1=560):
    """页面下半空白的那一块（窗口坐标），左右可以多取一些：写出页面的字也看得到。"""
    left, top = to_window(page, x0, y0)
    right, bottom = to_window(page, x1, y1)
    return (max(0, left), top, min(page.viewport_size["width"], right), bottom)


def around(page):
    return paper(page, -200, PAGE + 200)


def lines(page):
    return [row["text"] for row in page.evaluate("() => __t.textRows()")]


def right_of_ink(page, area=None):
    """字画到了白板的哪个 x。"""
    x0, y0, x1, y1 = ink_box(page, area or around(page))
    return page.evaluate("([x, y]) => __t.toBoard(x, y)", [x1, y0])[0]


@pytest.mark.webkit
def test_chinese_typed_on_a_pdf_page_wraps_at_the_body_text(browser, server):
    """打一长串：打字时、写完后、另一台设备上，都在正文右边缘换行；导出的 PDF 分行一样，字都在页面里。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    click_board(mac, 100, 380)
    mac.keyboard.type(CHINESE)
    assert right_of_ink(mac) <= BODY_RIGHT + 1, "打字时字超出了页面上的正文"
    typing = rows(mac, around(mac))
    assert typing >= 3
    assert mac.is_hidden("#ui .text-frame")  # 换了行也还是只有光标，没有框
    mac.keyboard.press("Escape")
    wait_text(other, CHINESE)
    mac.mouse.click(*to_window(mac, 300, 620))  # 取消选中
    mac.wait_for_selector(SELECTION, state="hidden")
    wait_delivered(mac)
    assert rows(mac, around(mac)) == typing
    assert BODY_RIGHT - 12 <= right_of_ink(mac) <= BODY_RIGHT + 1  # 和正文的右边缘对齐
    look(other)
    assert rows(other, around(other)) == typing and right_of_ink(other) <= BODY_RIGHT + 1
    cut = lines(mac)
    assert len(cut) == typing and lines(other) == cut
    assert not any(line[0] in "，。" for line in cut)  # 标点不在行首

    mac.bring_to_front()
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    _name, body = download(mac, "导出 PDF")
    written = [one for one in chars_of(body) if not one[0].isascii()]
    assert max(right for _char, _left, _bottom, right, _top in written) <= BODY_RIGHT + 1
    exported, top = [], None
    for char, _left, bottom, _right, upper in written:
        middle = (bottom + upper) / 2
        if top is None or top - middle > 8:  # 下一行：低了不止半个字
            exported.append("")
            top = middle
        exported[-1] += char
    assert exported == cut


def test_english_wraps_between_words_and_a_word_wider_than_the_page_is_cut(browser, server):
    mac = open_mac(browser, server.port)
    open_pdf(mac)
    click_board(mac, 100, 350)
    mac.keyboard.type(ENGLISH)
    assert right_of_ink(mac) <= BODY_RIGHT + 1
    mac.keyboard.press("Escape")
    cut = lines(mac)
    assert len(cut) == 2 and [line.strip() for line in cut] == [cut[0].strip(), ENGLISH[len(cut[0]) :]]
    assert cut[0].endswith(" ") or cut[1].startswith(" "), "从词的中间断开了"

    mac.mouse.click(*to_window(mac, 300, 620))
    click_board(mac, 100, 450)
    mac.keyboard.type("pneumono" * 14)
    area = paper(mac, -200, PAGE + 200, 430, 560)
    assert rows(mac, area) >= 2 and right_of_ink(mac, area) <= BODY_RIGHT + 1


def test_the_margin_and_the_edge_of_the_page_still_keep_the_text_inside(browser, server):
    """点在正文右边的页边空白处：写到页边。点在紧贴页边的地方：框往左挪，一行放得下两个字。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    for x, y, least in ((BODY_RIGHT + 12, 350, 8), (PAGE - 3, 460, 2)):
        click_board(mac, x, y)
        mac.keyboard.type("在页边空白的地方写几个字")
        area = paper(mac, 300, PAGE + 200, y - 15, y + 100)
        assert right_of_ink(mac, area) < PAGE - 2, "写到页面外面了"
        assert rows(mac, area) == 12 // least + (12 % least > 0)
        mac.keyboard.press("Escape")
        mac.mouse.click(*to_window(mac, 200, 620))
        mac.wait_for_selector(SELECTION, state="hidden")
    wait_strokes(other, 2)
    look(other)
    assert right_of_ink(other) < PAGE - 2


def test_a_short_title_does_not_set_the_width(browser, server):
    """页面上只有窄窄几行字（标题、题号）时不当正文，写到页边，不会几个字就换行。"""
    mac = open_mac(browser, server.port)
    open_pdf(mac, text_pdf(11))
    click_board(mac, 80, 400)
    mac.keyboard.type(CHINESE)
    assert PAGE - 25 <= right_of_ink(mac) < PAGE - 2


@pytest.mark.parametrize("kind", ["笔记", "图片"])
def test_notes_and_pictures_wrap_at_the_edge_of_the_paper(browser, server, tmp_path, kind):
    mac = open_mac(browser, server.port)
    if kind == "笔记":
        new_board(mac, "笔记")
        width, start, y = 1000, 850, 200
    else:
        path = tmp_path / "照片.png"
        Image.new("RGB", (900, 700), "white").save(path)
        import_image(mac, path)
        width, start, y = 900, 760, 300
    mac.click(TEXT_MAC)
    mac.evaluate("([x, y]) => __t.lookAt(x, y, 1)", [width - 300, y + 150])
    click_board(mac, start, y)
    mac.keyboard.type(CHINESE)
    area = (*to_window(mac, start - 50, y - 20), *to_window(mac, width + 100, y + 400))
    assert width - 40 <= right_of_ink(mac, area) < width - 2
    assert rows(mac, area) >= 5


def test_the_endless_board_still_wraps_only_at_return(browser, server):
    mac = open_mac(browser, server.port)
    mac.click(TEXT_MAC)
    mac.mouse.click(300, 300)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type(CHINESE)
    area = (200, 200, 1200, 600)
    assert rows(mac, area) == 1
    mac.keyboard.press("Escape")
    assert lines(mac) == [CHINESE]
    assert rows(mac, area) == 1 and ink_box(mac, area)[2] > 1190  # 一直写到窗口外面


def test_text_deleted_down_to_one_line_grows_with_the_words_again(browser, server):
    """删短到一行放得下，框变回和字一样宽，接着打字又跟着变宽；整个撤销一次就没了。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    click_board(mac, 100, 380)
    mac.keyboard.type(CHINESE)
    assert rows(mac, around(mac)) >= 3
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    wide = box_on_screen(mac)
    mac.keyboard.press("Enter")  # 再进去改：和刚打的时候一样
    mac.wait_for_selector(EDITOR, state="visible")
    for _ in range(len(CHINESE) - 6):
        mac.keyboard.press("Backspace")
    assert rows(mac, around(mac)) == 1
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    wait_text(other, CHINESE[:6])
    short = box_on_screen(mac)
    k = mac.evaluate("() => __t.scale()")
    assert short[2] - short[0] == pytest.approx((6 + 0.8) * 11 * k, abs=2 * k)
    assert short[3] - short[1] < (wide[3] - wide[1]) / 2
    mac.keyboard.press("Meta+z")  # 退回删之前
    wait_text(other, CHINESE)
    assert rows(mac, around(mac)) >= 3
    mac.keyboard.press("Meta+z")  # 打的那一整段是一步
    wait_strokes(other, 0)
    assert ink(mac, around(mac)) == 0


def test_pinyin_being_composed_wraps_without_disappearing(browser, server):
    """选字之前的拼音也在页面里换行，一直看得见；选完字和直接打的一样。"""
    mac = open_mac(browser, server.port)
    open_pdf(mac)
    click_board(mac, 100, 380)
    start = CHINESE[:33]  # 再打两三个字就到右边
    mac.keyboard.type(start)
    assert rows(mac, around(mac)) == 1
    before = ink(mac, around(mac))
    ime = mac.context.new_cdp_session(mac)
    typed = "yi ge hen chang de ju zi"
    for end in range(3, len(typed) + 1, 7):
        part = typed[:end]
        ime.send("Input.imeSetComposition", {"text": part, "selectionStart": end, "selectionEnd": end})
        now = ink(mac, around(mac))
        assert now > before, "打着的拼音不见了"
        before = now
    assert mac.inner_text(EDITOR) == start + part
    assert rows(mac, around(mac)) == 2
    assert right_of_ink(mac) <= BODY_RIGHT + 1
    ime.send("Input.insertText", {"text": "一个很长的句子"})
    assert rows(mac, around(mac)) == 2 and right_of_ink(mac) <= BODY_RIGHT + 1
    mac.keyboard.press("Escape")
    assert "".join(lines(mac)) == start + "一个很长的句子"


def test_moving_wrapped_text_keeps_its_lines_and_a_bigger_size_wraps_again(browser, server):
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    click_board(mac, 100, 380)
    mac.keyboard.type(CHINESE)
    mac.keyboard.press("Escape")
    wait_text(other, CHINESE)
    cut = lines(mac)
    x0, y0, x1, y1 = box_on_screen(mac)
    drag(mac, ((x0 + x1) / 2, (y0 + y1) / 2), ((x0 + x1) / 2 - 60, (y0 + y1) / 2 + 40))
    other.wait_for_function("() => __t.texts()[0].p[1] > 385")
    assert lines(mac) == cut and lines(other) == cut
    mac.keyboard.press("Meta+z")
    # 选中一行的字，换成大号：放不下了就换行
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 0)
    mac.keyboard.press("t")
    click_board(mac, 100, 380)
    mac.keyboard.type(CHINESE[:30])
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    assert rows(mac, around(mac)) == 1
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator("[role=menu] [role=menuitemradio]").nth(3).click()
    other.wait_for_function("() => __t.texts()[0].fs > 11")
    assert rows(mac, around(mac)) >= 2 and right_of_ink(mac) <= BODY_RIGHT + 2


def test_text_stored_past_the_edge_looks_the_same_until_it_is_edited(browser, server):
    """以前写出页面的字：打开、挪动都不变，进去改了字才换行。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    p = [100, 370, 0, 100 + (len(CHINESE) + 0.8) * 11, 392, 0]
    old = {"id": "old", "tool": "text", "color": "#1b1b1f", "w": 1, "p": p, "x": CHINESE, "fs": 11, "aw": 1}
    mac.evaluate("(old) => __t.addStrokes([old])", old)
    wait_text(other, CHINESE)
    mac.reload()
    mac.wait_for_function("() => __t.texts().length === 1")
    mac.click(TEXT_MAC)
    look(mac)
    assert rows(mac, around(mac)) == 1 and right_of_ink(mac) >= PAGE - 1  # 和以前一样写到页面外面
    at = to_window(mac, 200, 381)
    mac.mouse.dblclick(*at)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("Escape")  # 进去看看，没改
    mac.wait_for_selector(SELECTION, state="visible")
    wait_delivered(mac)
    assert rows(mac, around(mac)) == 1 and lines(mac) == [CHINESE]
    drag(mac, at, (at[0], at[1] + 20))
    wait_delivered(mac)
    assert rows(mac, around(mac)) == 1
    mac.keyboard.press("Enter")
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("完")
    assert rows(mac, around(mac)) >= 3 and right_of_ink(mac) <= BODY_RIGHT + 1
    mac.keyboard.press("Escape")
    wait_text(other, CHINESE + "完")
    assert len(lines(other)) >= 3


def test_a_tablet_wraps_too_and_shows_no_frame_while_typing(browser, server):
    """触摸设备上用笔点一下打字：一样换行，打字时没有框；随手写送进来的整句也一样。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    other.wait_for_function("() => __t.board().kind === 'doc'")
    other.bring_to_front()
    other.click(TEXT_MAC)
    look(other)
    other.wait_for_function("() => __t.bodySizesKnown()")
    draw(other, [to_window(other, 100, 380)])
    other.wait_for_selector(EDITOR, state="visible")
    other.keyboard.insert_text(CHINESE)
    assert right_of_ink(other) <= BODY_RIGHT + 1 and rows(other, around(other)) >= 3
    assert other.is_hidden("#ui .text-frame")
    wait_text(mac, CHINESE)
    assert right_of_ink(mac) <= BODY_RIGHT + 1


def test_text_being_typed_wraps_again_once_the_page_is_measured(browser, server):
    """正文写到哪里还没量回来就开始打字：先写到页边；量回来了，光标还在就换到正文的右边缘。"""
    mac = open_mac(browser, server.port)
    held = []
    mac.route("**/text-sizes", lambda route: held.append(route))
    drop(mac, "讲义.pdf", "application/pdf", BODY)
    mac.click(TEXT_MAC)
    look(mac)
    click_board(mac, 100, 380)
    mac.keyboard.type(CHINESE)
    assert right_of_ink(mac) > BODY_RIGHT + 30, "还没量回来，应该先写到页边"
    assert held, "没有去量这份文档"
    for route in held:
        route.continue_()
    mac.wait_for_function("() => __t.bodySizesKnown()")
    assert mac.is_visible(EDITOR)
    assert BODY_RIGHT - 12 <= right_of_ink(mac) <= BODY_RIGHT + 1


def test_bigger_text_at_the_edge_moves_left_until_two_characters_fit(browser, server):
    """贴着页边的字换成最大号：框往左挪，一行还放得下两个字，不会竖成一个字一行，也不写出页面。"""
    mac = open_mac(browser, server.port)
    open_pdf(mac)
    click_board(mac, PAGE - 3, 380)
    mac.keyboard.type("页边的字")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    left = box_on_screen(mac)[0]
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator("[role=menu] [role=menuitemradio]").nth(3).click()
    mac.wait_for_function("() => __t.texts()[0].fs > 14")
    assert lines(mac) == ["页边", "的字"]
    assert box_on_screen(mac)[0] < left - 5
    assert right_of_ink(mac, paper(mac, 400, PAGE + 200, 360, 480)) < PAGE - 2


WIDER_FONT = """() => {
  const style = document.createElement("style");
  style.textContent = '@font-face { font-family: "PingFang SC"; size-adjust: 100.5%; '
    + 'src: local("WenQuanYi Zen Hei"), local("Noto Sans CJK SC"), local("Liberation Sans"), local("Arial"); }';
  document.head.append(style);
  return document.fonts.load('100px "PingFang SC"', "页").then((faces) => faces.length);
}"""


def test_two_characters_fit_at_the_edge_when_the_font_is_a_little_wider_than_its_size(browser, server):
    """Mac 上的字比字号宽一点点：贴着页边的框还是放得下两个字，不会竖成一个字一行。"""
    mac = open_mac(browser, server.port)
    assert mac.evaluate(WIDER_FONT) == 1
    open_pdf(mac)
    click_board(mac, PAGE - 3, 380)
    mac.keyboard.type("页边的字")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="visible")
    assert lines(mac) == ["页边", "的字"]
    assert right_of_ink(mac, paper(mac, 400, PAGE + 200, 360, 480)) < PAGE - 2


@pytest.mark.webkit
@pytest.mark.parametrize("bold", [False, True])
@pytest.mark.parametrize("fs", [11, 16])
def test_small_text_breaks_in_the_same_place_while_it_is_edited(browser, server, fs, bold):
    """刚好写满两行的小字：点进去改的时候还是两行，一样宽。macOS 15 起的苹方字号小字距就松，曾经一进去就变成三行。"""
    mac = open_mac(browser, server.port)
    open_pdf(mac)
    row = 30
    p = [60, 370, 0, 60 + (row * 1.008 + 0.8) * fs, 370 + 3.4 * fs, 0]
    box = {"id": "full", "tool": "text", "color": "#1b1b1f", "w": 1, "p": p, "x": "国" * row * 2, "fs": fs, "br": [row]}
    if bold:
        box["b"] = [0, row * 2]
    mac.evaluate("(box) => __t.addStrokes([box])", box)
    mac.wait_for_function("() => __t.texts().length === 1")
    look(mac)
    drawn = right_of_ink(mac)
    assert rows(mac, around(mac)) == 2
    assert drawn == pytest.approx(60 + (row + 0.4) * fs, abs=0.2 * fs)
    mac.mouse.dblclick(*to_window(mac, 60 + 5 * fs, 370 + fs))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("国")  # 多一个字就放不下
    assert rows(mac, around(mac)) == 3
    mac.keyboard.press("Backspace")
    assert rows(mac, around(mac)) == 2
    assert right_of_ink(mac) == pytest.approx(drawn, abs=0.15 * fs)
    mac.keyboard.press("Escape")
    mac.wait_for_selector(EDITOR, state="hidden")
    assert lines(mac) == ["国" * row] * 2


def test_a_new_colour_does_not_wrap_text_stored_past_the_edge(browser, server):
    """以前写出页面的字只换个颜色：一个字都没改，不重新换行。"""
    mac, other = open_pages(browser, server.port)
    open_pdf(mac)
    p = [100, 370, 0, 100 + (len(CHINESE) + 0.8) * 11, 392, 0]
    old = {"id": "old", "tool": "text", "color": "#1b1b1f", "w": 1, "p": p, "x": CHINESE, "fs": 11, "aw": 1}
    mac.evaluate("(old) => __t.addStrokes([old])", old)
    wait_text(other, CHINESE)
    mac.mouse.click(*to_window(mac, 200, 381))
    mac.wait_for_selector(SELECTION, state="visible")
    mac.click(f'{STRIP} [aria-label="红色"]')
    other.wait_for_function("() => __t.texts()[0].color === '#ff3b30'")
    assert lines(mac) == [CHINESE] and lines(other) == [CHINESE]
    look(other)
    assert ink_box(other, around(other), is_red)[2] >= to_window(other, PAGE - 1, 0)[0]  # 还是写到页面外面


def test_a_page_turned_sideways_wraps_at_the_edge_you_see(browser, server):
    """PDF 里标了旋转 90° 的页：右边缘按屏幕上看到的方向算。"""
    turned = BODY.replace(b"/Contents 4 0 R ", b"/Rotate 90 /Contents 4 0 R ")
    mac = open_mac(browser, server.port)
    open_pdf(mac, turned)
    look(mac, 1.2)
    # 转过来以后宽 842、高 595：正文在右边竖着排，占不到半页宽，写到页边
    click_board(mac, 100, 300)
    mac.keyboard.type(CHINESE * 2)
    area = paper(mac, -200, 1042, 280, 560)
    assert right_of_ink(mac, area) < 842 - 2
