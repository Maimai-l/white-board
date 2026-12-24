"""在答题横线上打字（docs/backlog/024-form-field-detection.md「答题横线」）。

用户的作业卷子一题下面是一排间隔相同的横线，行距比字号的 1.4 倍宽得多：以前从第二行起字就压在线上。

黑盒：导入一页有横线的 PDF，拿「文字」点一条线、打字、按回车，在截图和导出的文件上量每一行字的底边
离横线多远。横线是灰的，字是黑的，量的时候分得开。
"""

from __future__ import annotations

import io

import pytest

from e2e.screen import is_dark, shot
from e2e.support import draw, go_offline, go_online, open_mac, open_pages, wait_delivered, wait_page_ms
from e2e.test_export_dialog import EXPORT, download
from e2e.test_text import EDITOR, SELECTION, TEXT_MAC, drop, texts, wait_text
from lined_pdf import (
    FS,
    GAP,
    HIGH,
    LEFT,
    LINED,
    RIGHT,
    ROWS,
    WIDE,
    ASKED,
    dotted,
    full_stops,
    page_pdf,
    solid,
    underscores,
    words,
)

Image = pytest.importorskip("PIL.Image")
pdfium = pytest.importorskip("pypdfium2")

LINES = {"虚点线": dotted, "实线": solid, "下划线符号": underscores, "句点": full_stops}


def open_paper(page, data=LINED, wait=True, zoom=2.0):
    drop(page, "作业.pdf", "application/pdf", data)
    page.click(TEXT_MAC)
    look(page, zoom)
    page.wait_for_function("() => __t.bodySizesKnown()")
    if wait:
        page.wait_for_function("() => __t.nearbyTextKnown()")


def look(page, zoom=2.0):
    page.evaluate("(zoom) => __t.lookAt(297, 310, zoom)", zoom)


def window(page, x, y):
    return page.evaluate("([x, y]) => __t.toWindow(x, y)", [x, y])


def click_line(page, y, x=300, above=6):
    """在横线 ``y`` 上面一点点（白板坐标），等光标出来。"""
    page.mouse.click(*window(page, x, y - above))
    page.wait_for_selector(EDITOR, state="visible")


def close(page):
    """结束编辑，也不选中。"""
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_selector(EDITOR, state="hidden")
    page.wait_for_selector(SELECTION, state="hidden")


def bands(image):
    """图上从上到下一行一行的墨迹：``[(上, 下, 最左, 最右), ...]``，像素。"""
    width, height = image.size
    data = image.tobytes()
    found, last = [], None
    for y in range(height):
        row = range(y * width * 3, (y + 1) * width * 3, 3)
        dark = [i // 3 % width for i in row if is_dark(data[i], data[i + 1], data[i + 2])]
        if not dark:
            last = None
        elif last is None:
            last = [y, y + 1, dark[0], dark[-1] + 1]
            found.append(last)
        else:
            last[1:] = [y + 1, min(last[2], dark[0]), max(last[3], dark[-1] + 1)]
    return found


def written(page, top=195, bottom=480):
    """屏幕上题目下面的每一行字：``(底边的 y, 左边的 x, 右边的 x)``，白板坐标。"""
    x0, y0 = window(page, 20, top)
    x1, y1 = window(page, 590, bottom)
    area = (max(0, round(x0)), round(y0), round(x1), round(y1))
    scale = page.evaluate("() => __t.scale()")
    left, up = page.evaluate("([x, y]) => __t.toBoard(x, y)", [area[0], area[1]])
    return [(up + low / scale, left + a / scale, left + b / scale) for _, low, a, b in bands(shot(page, area))]


def assert_on_lines(rows, ys):
    """每一行大写字母的底边都在自己那条线上面一点点，不压线（一个字高 11）。"""
    assert len(rows) == len(ys), rows
    for (bottom, *_), y in zip(rows, ys):
        assert 0 <= y - bottom <= 4, (rows, ys)


@pytest.mark.webkit
@pytest.mark.parametrize("draw_lines", LINES.values(), ids=LINES)
def test_each_line_typed_sits_on_the_next_rule(browser, server, draw_lines):
    """点第二条线打字，两次回车：三行字坐在第二、三、四条线上，从线的左端写起；另一台设备上一样。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {draw_lines(ROWS)}"))
    click_line(mac, ROWS[1])
    for word in ("FIRST", "SECOND", "THIRD"):
        if word != "FIRST":
            mac.keyboard.press("Enter")
        mac.keyboard.type(word)
    typing = written(mac)
    assert_on_lines(typing, ROWS[1:4])
    assert all(left == pytest.approx(LEFT, abs=3) for _, left, _ in typing)
    close(mac)
    assert written(mac) == [pytest.approx(row, abs=0.6) for row in typing]  # 写完字不跳
    wait_text(other, "FIRST\nSECOND\nTHIRD")
    look(other)
    assert_on_lines(written(other), ROWS[1:4])
    [box] = texts(other)
    assert box["fs"] == FS  # 字号照旧和题目一样


def exported_lines(body):
    """导出的 PDF 第一页上，题目下面每一行字的底边（离纸的上边多远）。"""
    pdf = pdfium.PdfDocument(body)
    text = pdf[0].get_textpage()
    found = []
    for i in range(text.count_chars()):
        char = text.get_text_range(i, 1)
        low = HIGH - text.get_charbox(i)[1]
        if char.strip() and char != "_" and low > 195 and (not found or low - found[-1] > 5):
            found.append(low)
    text.close()
    pdf.close()
    return found


def test_exports_put_the_words_on_the_rules_too(browser, server):
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[0])
    mac.keyboard.type("FIRST")
    mac.keyboard.press("Enter")
    mac.keyboard.press("Enter")
    mac.keyboard.type("THIRD")
    close(mac)
    want = [ROWS[0], ROWS[2]]
    wait_delivered(mac)
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    _name, body = download(mac, "导出 PDF")
    lows = exported_lines(body)
    assert len(lows) == 2 and all(0 <= y - low <= 4 for low, y in zip(lows, want)), lows

    mac.keyboard.press("Escape")
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    mac.click('.export-seg button:has-text("PNG")')
    _name, body = download(mac, "导出 PNG")
    image = Image.open(io.BytesIO(body)).convert("RGB")
    scale = image.width / WIDE
    part = image.crop((0, round(195 * scale), image.width, round(480 * scale)))
    assert_on_lines([(195 + low / scale,) for _, low, _, _ in bands(part)], want)


LONG = "THE ACCELERATION OF AN OBJECT DEPENDS ON THE NET FORCE ACTING UPON IT AND ON ITS MASS " * 3


def test_a_long_answer_wraps_onto_the_next_rule(browser, server):
    """写到横线的右端换到下一条线；用完最后一条还接着写时，行距不变。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[5])
    mac.keyboard.type(LONG.strip())
    rows = written(mac)
    assert len(rows) >= 4
    assert_on_lines(rows, [ROWS[5] + GAP * i for i in range(len(rows))])
    assert max(right for *_, right in rows) <= RIGHT + 1
    assert max(right for *_, right in rows) > RIGHT - 60


def test_an_empty_rule_continues_the_same_answer(browser, server):
    """同一排里点另一条空着的线：接着原来的框写，不另建一个。上面的、下面的都行；撤销一次退一次编辑。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[2])
    mac.keyboard.type("THIRD")
    close(mac)
    click_line(mac, ROWS[4])
    mac.keyboard.type("FIFTH")
    close(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("SECOND")
    close(mac)
    wait_text(other, "SECOND\nTHIRD\n\nFIFTH")
    assert_on_lines(written(mac), [ROWS[1], ROWS[2], ROWS[4]])
    click_line(mac, ROWS[6])  # 点了又没写：什么都没变
    close(mac)
    wait_delivered(mac)
    assert [t["x"] for t in texts(mac)] == ["SECOND\nTHIRD\n\nFIFTH"]

    for want, ys in (("THIRD\n\nFIFTH", [ROWS[2], ROWS[4]]), ("THIRD", [ROWS[2]])):
        mac.keyboard.press("ControlOrMeta+z")
        wait_text(other, want)
        assert_on_lines(written(mac), ys)
    mac.keyboard.press("ControlOrMeta+z")
    mac.wait_for_function("() => __t.texts().length === 0")


def test_moving_between_rules_while_typing(browser, server):
    """编辑中：点同一排的另一条线、按上下方向键，都是过去接着写；空着的线让位，下面的字不被推走。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("A")
    mac.mouse.click(*window(mac, 300, ROWS[4] - 6))
    mac.keyboard.type("D")
    mac.keyboard.press("ArrowDown")
    mac.keyboard.type("E")
    assert_on_lines(written(mac), [ROWS[1], ROWS[4], ROWS[5]])
    for _ in range(4):
        mac.keyboard.press("ArrowUp")
    mac.keyboard.press("ArrowUp")  # 第一行上面还有一条线
    mac.keyboard.type("Z")
    assert_on_lines(written(mac), [ROWS[0], ROWS[1], ROWS[4], ROWS[5]])
    mac.keyboard.press("ArrowDown")
    mac.keyboard.press("End")
    mac.keyboard.press("Enter")  # 下面是空行：过去就行，D 和 E 不动
    mac.keyboard.type("B")
    assert_on_lines(written(mac), [ROWS[0], ROWS[1], ROWS[2], ROWS[4], ROWS[5]])
    mac.keyboard.type(" " + LONG[:86].strip())  # 写满了换到下一条：也是吃掉那个空行
    assert_on_lines(written(mac), ROWS[:6])
    close(mac)
    assert_on_lines(written(mac), ROWS[:6])


def test_a_single_rule_lines_up_only_the_first_row(browser, server):
    """单独一条线、间隔不匀的几条线：第一行坐在线上，第二行照字号的行距；从点的地方写起。"""
    uneven = [220, 262, 290, 345]
    mac = open_mac(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {solid(uneven)} {solid([430], 100, 400)}"))
    for y, x in ((262, 200), (430, 220)):
        click_line(mac, y, x, above=14)
        mac.keyboard.type("ONE")
        mac.keyboard.press("Enter")
        mac.keyboard.type("TWO")
        first, second = written(mac)[-2:]
        assert_on_lines([first], [y])
        assert first[1] == pytest.approx(x, abs=3)
        assert second[0] - first[0] == pytest.approx(1.4 * FS, abs=1)
        close(mac)


def middle_of(page, x, y):
    """在 ``(x, y)`` 点一下打一个 H，返回 H 的中间在白板上的 y。"""
    page.mouse.click(*window(page, x, y))
    page.wait_for_selector(EDITOR, state="visible")
    page.keyboard.type("H")
    left, up = window(page, x - 6, y - 20)
    right, low = window(page, x + 20, y + 20)
    area = (round(left), round(up), round(right), round(low))
    [(top, bottom, *_)] = bands(shot(page, area))
    close(page)
    return page.evaluate("([x, y]) => __t.toBoard(x, y)", [left, area[1] + (top + bottom) / 2])[1]


def test_tables_and_underlines_are_left_alone(browser, server):
    """表格的格子里、下划线的字旁边、空白的地方：和以前一样，字的中间对着点的地方。"""
    grid = [230 + GAP * i for i in range(6)]
    table = f"{solid(grid)} " + " ".join(f"{x} {HIGH - grid[0]} m {x} {HIGH - grid[-1]} l S" for x in (60, 290, 520))
    underlined = f"{words(60, 420, 'Heading')} {solid([423], 60, 500)}"
    mac = open_mac(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {table} {underlined}"))
    plain = middle_of(mac, 300, 200) - 200
    for x, y in ((120, grid[2] - 5), (400, grid[4] - 8), (300, 418), (300, 455)):
        assert middle_of(mac, x, y) - y == pytest.approx(plain, abs=0.6), (x, y)


def test_a_page_turned_sideways(browser, server):
    """页面转了 90°：按看到的横线算。"""
    mac = open_mac(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {dotted(ROWS)}", rotate=90))
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    assert_on_lines(written(mac), ROWS[1:3])


def test_another_size_keeps_the_rows_on_the_rules(browser, server):
    """写完换大一号：行距不变，第一行的底边还在线上。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    mac.keyboard.press("ControlOrMeta+=")
    assert_on_lines(written(mac), ROWS[1:3])
    mac.keyboard.press("Escape")
    mac.keyboard.press("ControlOrMeta+=")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    assert texts(mac)[0]["fs"] > 1.6 * FS
    assert_on_lines(written(mac), ROWS[1:3])


def test_moved_and_scaled_answers_keep_their_spacing(browser, server):
    """拖到别处：行距不变，也不重新对齐。拖角放大：行距和字一起放大。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    close(mac)
    before = written(mac)
    x, y = window(mac, 100, ROWS[1] - 4)
    mac.mouse.move(x, y)
    mac.mouse.down()
    mac.mouse.move(x + 6, y + 80, steps=6)
    mac.mouse.up()
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    after = written(mac)
    assert [b[0] - a[0] for a, b in zip(before, after)] == [pytest.approx(40, abs=0.6)] * 2
    wait_delivered(mac)

    wait_page_ms(mac, 500)  # 超过算点两下的间隔：下面这一下只是选中
    mac.mouse.click(x + 6, y + 80)
    mac.wait_for_selector(SELECTION, state="visible")
    box = mac.locator(SELECTION).bounding_box()
    corner = (box["x"] + box["width"], box["y"] + box["height"])
    mac.mouse.move(*corner)
    mac.mouse.down()
    mac.mouse.move(corner[0] - box["width"] / 2, corner[1] - box["height"] / 2, steps=6)
    mac.mouse.up()
    mac.keyboard.press("Escape")
    mac.wait_for_selector(SELECTION, state="hidden")
    small = written(mac)
    assert small[1][0] - small[0][0] == pytest.approx(GAP / 2, abs=0.6)
    wait_delivered(mac)
    look(other)
    assert written(other) == [pytest.approx(row, abs=0.6) for row in small]


def test_a_click_before_the_rules_are_known(browser, server):
    """刚打开就点（横线还没取回来）：光标先出来，取回来以后挪到线上。"""
    mac = open_mac(browser, server.port)
    held = []
    mac.route("**/api/doc/*/*/text", lambda route: held.append(route))
    open_paper(mac, wait=False)
    click_line(mac, ROWS[1])
    for route in held:
        route.continue_()
    mac.wait_for_function("() => __t.nearbyTextKnown()")
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    assert_on_lines(written(mac), ROWS[1:3])


def test_a_tablet_writes_on_the_rules(browser, server):
    """触摸设备上用笔点一条线：随手写送进来的整句坐在线上，换行也是；编辑中点另一条线过去接着写。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    other.wait_for_function("() => __t.board().kind === 'doc'")
    other.bring_to_front()
    other.click(TEXT_MAC)
    look(other)
    other.wait_for_function("() => __t.nearbyTextKnown()")
    draw(other, [window(other, 300, ROWS[0] - 6)])
    other.wait_for_selector(EDITOR, state="visible")
    other.keyboard.insert_text(LONG[:86].strip())
    assert_on_lines(written(other), ROWS[:2])
    assert other.is_hidden("#ui .text-frame")
    draw(other, [window(other, 300, ROWS[4] - 6)])
    other.keyboard.insert_text("NEXT")
    assert_on_lines(written(other), [*ROWS[:2], ROWS[4]])
    wait_text(mac, LONG[:86].strip() + "\n\n\nNEXT")
    assert_on_lines(written(mac), [*ROWS[:2], ROWS[4]])


def test_pinyin_being_composed_stays_on_its_rule(browser, server):
    """拼音组字时下面的行不动，选好字以后才挪。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[0])
    mac.keyboard.type("A")
    mac.mouse.click(*window(mac, 300, ROWS[2] - 6))
    mac.keyboard.type("C")
    mac.keyboard.press("ArrowUp")
    ime = mac.context.new_cdp_session(mac)
    for typed in ("H", "HE", "HEN"):
        ime.send("Input.imeSetComposition", {"text": typed, "selectionStart": len(typed), "selectionEnd": len(typed)})
        shown = written(mac)  # 中间是正在组的字母和它的下划线
        assert_on_lines([shown[0], shown[-1]], [ROWS[0], ROWS[2]])
    ime.send("Input.insertText", {"text": "HEN"})
    close(mac)
    assert_on_lines(written(mac), ROWS[:3])
    assert [t["x"] for t in texts(mac)] == ["A\nHEN\nC"]


def test_written_on_two_devices_while_one_is_offline(browser, server):
    """一台断线时两边都在同一排上写：连上以后两边的字都在，行距还是横线的。"""
    mac, tablet = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("SECOND")
    close(mac)
    wait_text(tablet, "SECOND")
    wait_delivered(mac)
    tablet.bring_to_front()
    tablet.click(TEXT_MAC)
    look(tablet)
    tablet.wait_for_function("() => __t.nearbyTextKnown()")
    go_offline(tablet)
    click_line(tablet, ROWS[0])
    tablet.keyboard.type("FIRST")
    close(tablet)
    mac.bring_to_front()
    click_line(mac, ROWS[2])
    mac.keyboard.type("THIRD")
    close(mac)
    wait_delivered(mac)
    tablet.bring_to_front()
    go_online(tablet)
    wait_delivered(tablet)
    for page in (mac, tablet):
        wait_text(page, "FIRST\nSECOND\nTHIRD")
        assert_on_lines(written(page), ROWS[:3])
