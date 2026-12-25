"""在答题横线上打字（docs/backlog/024-form-field-detection.md「答题横线」）。

用户的作业卷子一题下面是一排间隔相同的横线，行距比字号的 1.4 倍宽得多：以前从第二行起字就压在线上。

黑盒：导入一页有横线的 PDF，拿「文字」点一条线、打字、按回车，在截图和导出的文件上量每一行字的底边
离横线多远。横线是浅灰的，字是黑的，用 ``is_letter`` 分得开。只比大写字母。
"""

from __future__ import annotations

import io
import json

import pytest

from e2e.screen import is_letter, shot
from e2e.support import (
    ENGINE,
    LINE_END,
    LINE_START,
    draw,
    go_offline,
    go_online,
    open_mac,
    open_pages,
    open_touch,
    reload,
    wait_delivered,
    wait_page_ms,
)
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


def follow(page):
    """触摸设备跟着 Mac 打开了作业，换成文字工具。"""
    page.wait_for_function("() => __t.board().kind === 'doc'")
    page.bring_to_front()
    page.click(TEXT_MAC)
    look(page)
    page.wait_for_function("() => __t.bodySizesKnown() && __t.nearbyTextKnown()")


def paper_on_mac(browser, server):
    page = open_mac(browser, server.port)
    open_paper(page)
    return page


def paper_on_tablet(browser, server):
    mac, page = open_pages(browser, server.port)
    open_paper(mac)
    follow(page)
    return page


# Mac 上整排是一个输入框，触摸设备上每条线一个（text-lines.js）：用起来照一整段来，哪边都一样
BOTH = pytest.mark.parametrize("open_page", [paper_on_mac, paper_on_tablet], ids=["mac", "tablet"])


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
        dark = [i // 3 % width for i in row if is_letter(data[i], data[i + 1], data[i + 2])]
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
    # 翻过页以后右边的页码滑块亮一会儿才淡出，深灰的，会被数成一行字。
    # 刚开始淡入时不透明度也是 0，所以还要看它是不是已经收起来了
    page.wait_for_function(
        """() => document.querySelector('.scrubber').dataset.state === 'hidden'
          && getComputedStyle(document.querySelector('.scrubber-thumb')).opacity === '0'"""
    )
    x0, y0 = window(page, 0, top)
    x1, y1 = window(page, WIDE, bottom)
    area = (max(0, round(x0)), round(y0), round(x1), round(y1))
    scale = page.evaluate("() => __t.scale()")
    left, up = page.evaluate("([x, y]) => __t.toBoard(x, y)", [area[0], area[1]])
    show = "(on) => document.querySelectorAll('.text-format').forEach((bar) => { bar.style.opacity = on ? '' : 0; })"
    page.evaluate(show, False)  # 触摸设备上的格式条浮在字的上面，不是字
    image = shot(page, area)
    page.evaluate(show, True)
    return [(up + low / scale, left + a / scale, left + b / scale) for _, low, a, b in bands(image)]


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
    assert box["lh"] == pytest.approx(GAP, abs=0.05)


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


@BOTH
def test_a_long_answer_wraps_onto_the_next_rule(browser, server, open_page):
    """写到横线的右端换到下一条线；用完最后一条还接着写时，行距不变。"""
    mac = open_page(browser, server)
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


@BOTH
def test_moving_between_rules_while_typing(browser, server, open_page):
    """编辑中：点同一排的另一条线、按上下方向键，都是过去接着写；空着的线让位，下面的字不被推走。"""
    mac = open_page(browser, server)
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
    mac.keyboard.press(LINE_END)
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
    """触摸设备上用笔点一条线：随手写送进来的整句坐在线上，停笔后换行也是；编辑中点另一条线过去接着写。"""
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
    # 写着的那个输入框先不动，停笔以后放不下的词才挪到下一条线
    other.wait_for_function("() => document.querySelectorAll('.text-line')[1].textContent")
    assert_on_lines(written(other), ROWS[:2])
    assert other.is_hidden("#ui .text-frame")
    draw(other, [window(other, 300, ROWS[4] - 6)])
    other.keyboard.insert_text("NEXT")
    assert_on_lines(written(other), [*ROWS[:2], ROWS[4]])
    wait_text(mac, LONG[:86].strip() + "\n\n\nNEXT")
    assert_on_lines(written(mac), [*ROWS[:2], ROWS[4]])


@BOTH
def test_pinyin_being_composed_stays_on_its_rule(browser, server, open_page):
    """拼音组字时下面的行不动，选好字以后才挪。"""
    mac = open_page(browser, server)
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


def test_pinyin_on_another_line_before_the_words_move(browser, server):
    """触摸设备上一条线写满多出一个词，马上到下面另一条线选拼音：选好以后两边的字都在自己的线上。"""
    pad = paper_on_tablet(browser, server)
    click_line(pad, ROWS[6])
    pad.keyboard.type("LAST")
    click_line(pad, ROWS[0])
    pad.keyboard.insert_text(LONG[:86].strip())
    click_line(pad, ROWS[3])
    ime = pad.context.new_cdp_session(pad)
    ime.send("Input.imeSetComposition", {"text": "HEN", "selectionStart": 3, "selectionEnd": 3})
    pad.wait_for_timeout(1200)  # 选得慢：停笔的那一秒过去了，还在选
    ime.send("Input.insertText", {"text": "HEN"})
    close(pad)
    assert_on_lines(written(pad), [ROWS[0], ROWS[1], ROWS[3], ROWS[6]])
    assert [t["x"] for t in texts(pad)] == [LONG[:86].strip() + "\n\nHEN\n\n\nLAST"]


def test_writing_is_kept_when_the_page_goes_away_while_choosing_pinyin(browser, server):
    """触摸设备上一条线写满，马上到另一条线选拼音，还没选好页面就没了：写满的那些字一个不少。"""
    pad = paper_on_tablet(browser, server)
    click_line(pad, ROWS[0])
    pad.keyboard.insert_text(LONG[:86].strip())
    click_line(pad, ROWS[3])
    ime = pad.context.new_cdp_session(pad)
    ime.send("Input.imeSetComposition", {"text": "HEN", "selectionStart": 3, "selectionEnd": 3})
    wait_page_ms(pad, 1200)  # 停笔的那一秒过去了，还在选
    reload(pad)
    pad.wait_for_function("() => __t.texts().length === 1")
    assert texts(pad)[0]["x"].split("\n")[0] == LONG[:86].strip()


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


# ----------------------------------------------------------------- 改到一半，别处也在变


UNDO, REDO = "ControlOrMeta+z", "ControlOrMeta+Shift+z"


def insert_page_before(page):
    """右键第一页，在前面插入空白页。"""
    page.bring_to_front()
    page.mouse.click(*window(page, 560, 150), button="right")
    page.click('.menu-layer:not(.leaving) .menu-item:has-text("在前面插入空白页")')


def second_page(page):
    """插入一页以后，原来那一页往下挪了多少；视野跟过去。"""
    page.wait_for_function("() => __t.sheets().length === 2")
    down = page.evaluate("() => Math.max(...__t.sheets().map(({ y }) => y))")
    page.evaluate("(y) => __t.lookAt(297, y, 2)", down + 310)
    return down


@pytest.mark.parametrize("typed", ["", "typed", "composed"])
@pytest.mark.parametrize("row", [1, 6])
def test_a_page_inserted_while_the_caret_waits(browser, server, row, typed):
    """点了一条空线，在想写什么；别人在前面插入一页：答案跟着自己那一页走，新写的也在点的那条线上。"""
    mac, other = open_pages(browser, server.port)
    ops = []
    mac.on("websocket", lambda socket: socket.on("framesent", lambda frame: ops.append(json.loads(frame))))
    reload(mac)
    open_paper(mac)
    click_line(mac, ROWS[3])
    mac.keyboard.type("OLD")
    close(mac)
    wait_text(other, "OLD")
    wait_delivered(mac)
    click_line(mac, ROWS[row])
    if typed == "composed":
        ime = mac.context.new_cdp_session(mac)
        ime.send("Input.imeSetComposition", {"text": "NEW", "selectionStart": 3, "selectionEnd": 3})
    ops.clear()
    third = open_mac(browser, server.port)
    look(third)
    insert_page_before(third)
    down = second_page(mac)
    if typed == "typed":
        mac.keyboard.type("NEW")
    if typed == "composed":
        ime.send("Input.insertText", {"text": "NEW"})
    close(mac)
    wait_delivered(mac)
    second_page(other)
    want = sorted([ROWS[3], *([ROWS[row]] if typed else [])])
    for page in (mac, other):
        page.wait_for_function("(n) => __t.texts()[0].x.replace(/\\n/g, '').length === n", arg=6 if typed else 3)
        assert_on_lines(written(page, 195 + down, 480 + down), [y + down for y in want])
    if not typed:
        assert not [one for one in ops if one["t"] == "op"]  # 什么都没写，就什么都不发
        return
    mac.bring_to_front()
    mac.keyboard.press(UNDO)  # 退掉刚写的，原来的答案还在自己那一页
    wait_text(other, "OLD")
    assert_on_lines(written(mac, 195 + down, 480 + down), [ROWS[3] + down])


@pytest.mark.webkit
@pytest.mark.parametrize("how", ["方向键", "点一下"])
def test_undo_after_going_up_leaves_the_answer_alone(browser, server, how):
    """挪到上面的空线、什么都没写，再撤销：已有的答案一直在原来的线上，结束以后也是。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[4])
    mac.keyboard.type("OLD")
    if how == "点一下":
        mac.mouse.click(*window(mac, 300, ROWS[2] - 6))
    else:
        mac.keyboard.press("ArrowUp")
        mac.keyboard.press("ArrowUp")
    mac.keyboard.type("N")
    assert_on_lines(written(mac), [ROWS[2], ROWS[4]])
    mac.keyboard.press("Backspace")
    for _ in range(3):
        mac.keyboard.press(UNDO)
        for bottom, *_ in written(mac):  # 退到哪一步都没有字离开自己的线
            assert any(0 <= y - bottom <= 4 for y in (ROWS[2], ROWS[4])), bottom
    mac.keyboard.press(REDO)
    close(mac)
    wait_delivered(mac)
    look(other)
    for page in (mac, other):
        for bottom, *_ in written(page):
            assert any(0 <= y - bottom <= 4 for y in (ROWS[2], ROWS[4])), bottom


@pytest.mark.webkit
@BOTH
def test_undo_after_going_up_in_a_finished_answer(browser, server, open_page):
    mac = open_page(browser, server)
    click_line(mac, ROWS[4])
    mac.keyboard.type("OLD")
    close(mac)
    wait_page_ms(mac, 500)
    mac.mouse.dblclick(*window(mac, LEFT + 6, ROWS[4] - 5))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("ArrowUp")
    mac.keyboard.press("ArrowUp")
    for _ in range(3):
        mac.keyboard.press(UNDO)
        assert_on_lines(written(mac), [ROWS[4]])
    close(mac)
    assert_on_lines(written(mac), [ROWS[4]])


@pytest.mark.webkit
@BOTH
def test_one_undo_takes_back_one_return(browser, server, open_page):
    """回车让掉了下面的空行：撤销一次就回到按之前，重做一次又回来，下面的答案一直不动。"""
    mac = open_page(browser, server)
    click_line(mac, ROWS[4])
    mac.keyboard.type("LAST")
    mac.mouse.click(*window(mac, 300, ROWS[0] - 6))
    mac.keyboard.type("ONE TWO")
    for _ in range(3):
        mac.keyboard.press("ArrowLeft")
    mac.keyboard.press("Enter")
    assert_on_lines(written(mac), [ROWS[0], ROWS[1], ROWS[4]])
    mac.keyboard.press(UNDO)
    assert_on_lines(written(mac), [ROWS[0], ROWS[4]])
    mac.keyboard.press(REDO)
    assert_on_lines(written(mac), [ROWS[0], ROWS[1], ROWS[4]])
    mac.keyboard.press(UNDO)
    mac.keyboard.press(LINE_END)
    mac.keyboard.press("Enter")
    mac.keyboard.type("B")
    assert_on_lines(written(mac), [ROWS[0], ROWS[1], ROWS[4]])
    close(mac)
    assert [t["x"] for t in texts(mac)] == ["ONE TWO\nB\n\n\nLAST"]


@pytest.mark.webkit
def test_undo_after_a_line_filled_up(browser, server):
    """写满换行让掉的空行：撤销、重做到哪一步，下面的答案都在自己的线上，存下来、别的设备上也是。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[3])
    mac.keyboard.type("LAST")
    mac.mouse.click(*window(mac, 300, ROWS[0] - 6))
    mac.keyboard.type(LONG[:86].strip())
    full = [ROWS[0], ROWS[1], ROWS[3]]
    assert_on_lines(written(mac), full)
    steps = 0
    while len(written(mac)) > 1:
        assert steps < 8, "撤销退不掉写的字"
        mac.keyboard.press(UNDO)
        steps += 1
        assert 0 <= ROWS[3] - written(mac)[-1][0] <= 4, steps
    for _ in range(steps):
        mac.keyboard.press(REDO)
        assert 0 <= ROWS[3] - written(mac)[-1][0] <= 4
    assert_on_lines(written(mac), full)
    for _ in range(steps):
        mac.keyboard.press(UNDO)
    close(mac)
    wait_delivered(mac)
    wait_text(other, "LAST")
    look(other)
    for page in (mac, other):
        assert_on_lines(written(page), [ROWS[3]])


@pytest.mark.webkit
@BOTH
def test_each_kind_of_edit_is_one_undo(browser, server, open_page):
    """一步一步撤销：打的字、删的字、粗体各是一步；撤销以后又打了字，就没有可重做的了。"""
    mac = open_page(browser, server)
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    mac.keyboard.press("Backspace")
    mac.keyboard.press(f"Shift+{LINE_START}")
    mac.keyboard.press("ControlOrMeta+b")
    one, two, nothing = ["ONE", None], "ONE\nTW", ["", None]
    steps = [(None, [two, [4, 6]]), (UNDO, [two, None]), (UNDO, [two + "O", None]), (UNDO, one), (UNDO, one)]
    steps += [(UNDO, nothing), (UNDO, nothing), (REDO, one), (REDO, one)]  # 回车是单独一步；退到头就停
    for key, want in steps:
        if key:
            mac.keyboard.press(key)
        mac.wait_for_function(
            "(want) => __t.texts().some(({ x, b }) => JSON.stringify([x, b]) === want)",
            arg=json.dumps(want, separators=(",", ":")),
        )
    mac.keyboard.type("X")  # 重做到回车以后，光标在下一条线上
    mac.keyboard.press(UNDO)
    mac.keyboard.press(UNDO)  # 回车
    mac.keyboard.type("S")
    mac.keyboard.press(UNDO)  # 撤销以后打的字是新的一步
    mac.keyboard.press("Enter")
    mac.keyboard.type("X")
    mac.keyboard.press(REDO)
    close(mac)
    assert [t["x"] for t in texts(mac)] == ["ONE\nX"]


@pytest.mark.webkit
@BOTH
def test_undo_from_the_menu(browser, server, open_page):
    """不按 ⌘Z，从菜单、iPad 的手势来的撤销：浏览器只发 beforeinput，照样是一步。"""
    mac = open_page(browser, server)
    click_line(mac, ROWS[4])
    mac.keyboard.type("LAST")
    mac.mouse.click(*window(mac, 300, ROWS[0] - 6))
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    for kind, want in (("historyUndo", [0, 4]), ("historyUndo", [0, 4]), ("historyUndo", [4]), ("historyRedo", [0, 4])):
        mac.evaluate(
            """(inputType) => document.activeElement.dispatchEvent(
              new InputEvent('beforeinput', { inputType, bubbles: true, cancelable: true }))""",
            kind,
        )
        assert_on_lines(written(mac), [ROWS[i] for i in want])


def paste(page, text):
    page.evaluate(
        """(text) => {
      const data = new DataTransfer();
      data.setData('text/plain', text);
      document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }));
    }""",
        text,
    )


@pytest.mark.webkit
@pytest.mark.parametrize("ruled", [False, True])
@BOTH
def test_bold_goes_on_across_pasted_rows(browser, server, open_page, ruled):
    """接着打粗体时粘贴几行：每一行都是粗的，换行的地方也不断。"""
    mac = open_page(browser, server)
    click_line(mac, ROWS[1] if ruled else 470)
    mac.keyboard.press("ControlOrMeta+b")
    mac.keyboard.type("ONE")
    paste(mac, "TWO\nTHREE\n")
    mac.keyboard.type("FOUR")
    close(mac)
    (box,) = mac.evaluate("() => __t.texts()")
    assert (box["x"], bool(box["lh"])) == ("ONETWO\nTHREE\nFOUR", ruled)
    bold = [set(range(*box["b"][i : i + 2])) for i in range(0, len(box["b"]), 2)]
    rows = {at for at, char in enumerate(box["x"]) if char != "\n"}
    assert not rows - set().union(*bold), "有几行变细了"
    if ruled or ENGINE == "webkit":  # Chromium 在普通的框里断在换行符上，看不出来
        assert box["b"] == [0, 17]


@pytest.mark.webkit
@BOTH
def test_pasted_rows_take_the_empty_rules(browser, server, open_page):
    """粘贴几行：和回车、写满一样，先占下面的空线，下面的答案不动；撤销一次全退回去。"""
    mac = open_page(browser, server)
    click_line(mac, ROWS[5])
    mac.keyboard.type("LAST")
    mac.mouse.click(*window(mac, 300, ROWS[1] - 6))
    paste(mac, "ONE\nTWO\nTHREE")
    assert_on_lines(written(mac), [ROWS[1], ROWS[2], ROWS[3], ROWS[5]])
    mac.keyboard.press(UNDO)
    assert_on_lines(written(mac), [ROWS[5]])
    mac.keyboard.press(REDO)
    paste(mac, "\nFOUR\nFIVE")  # 空线不够了：占完再往下推
    assert_on_lines(written(mac), ROWS[1:7])


def test_a_box_deleted_elsewhere_stays_deleted(browser, server):
    """点了一条空线、还没打字，别的设备把这个框删了：不会又冒出来。打了字才留下。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[3])
    mac.keyboard.type("OLD")
    close(mac)
    wait_text(other, "OLD")
    wait_delivered(mac)
    go_offline(other)  # 断线时看不到这边正在编辑，才删得掉
    click_line(mac, ROWS[1])
    other.bring_to_front()
    other.click(TEXT_MAC)
    look(other)
    draw(other, [window(other, 70, ROWS[3] - 5)])
    other.wait_for_selector(SELECTION, state="visible")
    other.keyboard.press("Delete")
    other.wait_for_function("() => __t.texts().length === 0")
    go_online(other)
    wait_delivered(other)
    mac.wait_for_function("() => __t.texts().length === 0")
    mac.bring_to_front()
    if mac.is_visible(EDITOR):
        close(mac)
    wait_delivered(mac)
    wait_page_ms(mac, 400)
    for page in (mac, other):
        assert texts(page) == []


def test_a_row_someone_is_writing_on(browser, server):
    """别的设备正在写这一排：点它的空线只提示，不进去，也不另建一个框，正在写的那台不受打扰。

    两台都抢到同一个框时，编号小的那台留下（onPeers），所以两个方向都要试。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    other.wait_for_function("() => __t.board().kind === 'doc'")
    other.click(TEXT_MAC)
    look(other)
    other.wait_for_function("() => __t.nearbyTextKnown()")
    click_line(mac, ROWS[3])
    mac.keyboard.type("A")
    close(mac)
    wait_text(other, "A")

    def tap(page, y):
        if page is mac:
            page.mouse.click(*window(page, 300, y - 6))
        else:
            draw(page, [window(page, 300, y - 6)])

    want = "A"
    for writer, visitor, y in ((mac, other, ROWS[4]), (other, mac, ROWS[5])):
        writer.bring_to_front()
        tap(writer, y)
        writer.wait_for_selector(EDITOR, state="visible")
        writer.keyboard.type("B")
        want += "\nB"
        wait_text(visitor, want)
        visitor.wait_for_selector("#ui .text-lock:has-text('正在编辑')")
        visitor.bring_to_front()
        tap(visitor, ROWS[1])
        visitor.wait_for_selector("#ui :text('正在编辑这个文字框')")
        assert visitor.is_hidden(EDITOR)
        writer.bring_to_front()
        writer.keyboard.type("C")
        want += "C"
        wait_text(visitor, want)
        assert writer.is_visible(EDITOR) and len(texts(visitor)) == 1
        close(writer)
        visitor.wait_for_selector("#ui .text-lock", state="hidden")


# ----------------------------------------------------------------- 认得对不对


@pytest.mark.parametrize("left, right", [(-20, WIDE + 20), (0, WIDE)], ids=["伸到页外", "通到纸边"])
def test_rules_as_wide_as_the_paper(browser, server, left, right):
    """横线通到纸边、伸出纸外：字离纸边留一点，写满了在纸边之前换行，导出一个字不少。"""
    mac = open_mac(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {solid(ROWS, left, right)}"))
    click_line(mac, ROWS[1])
    mac.keyboard.type(LONG[:150].strip())
    rows = written(mac)
    assert_on_lines(rows, ROWS[1 : 1 + len(rows)])
    assert len(rows) >= 2
    assert min(start for _, start, _ in rows) >= 15 and max(end for *_, end in rows) <= WIDE - 15
    assert max(end for *_, end in rows) > WIDE - 80


def chart(labels=True, bars=True):
    """只有横向网格线的柱状图，没有竖轴。"""
    ys = [300 + 30 * i for i in range(6)]
    marks = " ".join(words(75, y + 3, str(100 - 20 * i), 8) for i, y in enumerate(ys)) if labels else ""
    tops = (410, 390, 370, 350, 330)
    fill = " ".join(f"0.8 0.85 1 rg {120 + 70 * i} {HIGH - 450} 30 {450 - top} re f" for i, top in enumerate(tops))
    return f"{marks} {solid(ys, 95, 480)} {fill if bars else ''}"


@pytest.mark.parametrize("labels, bars", [(True, False), (False, True)], ids=["有刻度", "有柱子"])
def test_a_chart_is_not_an_answer_sheet(browser, server, labels, bars):
    mac = open_mac(browser, server.port)
    open_paper(mac, page_pdf(f"{ASKED} {chart(labels, bars)}"))
    plain = middle_of(mac, 300, 230) - 230
    for x, y in ((300, 324), (380, 312)):
        assert middle_of(mac, x, y) - y == pytest.approx(plain, abs=0.6), (x, y)


def test_a_server_that_does_not_send_rules(browser, server):
    """服务端比网页旧，只给了字的位置：点一下照样出光标，和点空白处一样。"""
    mac = open_mac(browser, server.port)
    mac.route("**/api/doc/*/*/text", lambda route: route.fulfill(json={"lines": []}))
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    assert len(written(mac)) == 1


def test_much_bigger_and_back_again(browser, server):
    """字放大到比横线的间隔还大，再缩回来：行距、对齐都回到原来的样子。编辑中、选中时都一样。"""
    mac = open_mac(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[1])
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    for editing in (True, False):
        # 放大时菜单里的四档用完了再按 1.25 倍走，缩小时直接回到档上，所以少按一次
        for key in ["ControlOrMeta+="] * 4 + ["ControlOrMeta+-"] * 3:
            mac.keyboard.press(key)
            assert 0 <= ROWS[1] - written(mac)[0][0] <= 8  # 离线 0.15 个字，字最大四十多
        assert_on_lines(written(mac), ROWS[1:3])
        if editing:
            mac.keyboard.press("Escape")
            mac.wait_for_selector(EDITOR, state="hidden")
    mac.keyboard.press("Escape")
    assert texts(mac)[0]["fs"] == FS


def test_the_view_stays_put_when_the_rules_go_on_below(browser, server):
    """一排横线比屏幕还长：点上面的一条不会把白板推上去；写到屏幕底下才推。"""
    mac = open_mac(browser, server.port)
    long_page = [220 + GAP * i for i in range(20)]
    open_paper(mac, page_pdf(f"{ASKED} {solid(long_page)}"))
    at = window(mac, 0, 0)
    click_line(mac, long_page[1])
    mac.keyboard.type("ONE")
    assert window(mac, 0, 0) == at
    assert_on_lines(written(mac), [long_page[1]])
    for _ in range(12):
        mac.keyboard.press("Enter")
    mac.keyboard.type("LAST")
    assert window(mac, 0, 0)[1] < at[1]
    assert window(mac, 0, long_page[13])[1] < 800
    assert_on_lines(written(mac, long_page[12] + 2, long_page[13] + 3), [long_page[13]])


def finished_answer(page, row, text="OLD"):
    """第 ``row`` 条线上写好一个答案，再点两下进去改。"""
    click_line(page, ROWS[row])
    page.keyboard.type(text)
    close(page)
    wait_page_ms(page, 500)
    page.mouse.dblclick(*window(page, LEFT + 6, ROWS[row] - 5))
    page.wait_for_selector(EDITOR, state="visible")


SELECTIONS = {
    "全选": lambda page: page.keyboard.press("ControlOrMeta+a"),
    "键盘往上选": lambda page: [page.keyboard.press(key) for key in (LINE_END, *["Shift+ArrowUp"] * 3)],
    "键盘往下选": lambda page: [page.keyboard.press(key) for key in (LINE_START, *["Shift+ArrowDown"] * 3)],
    "鼠标从上往下拖": lambda page: drag_over(page, ROWS[1] - 8, ROWS[6] - 8),
}


def drag_over(page, top, bottom):
    page.mouse.move(*window(page, LEFT + 1, top))
    page.mouse.down()
    page.mouse.move(*window(page, LEFT + 60, (top + bottom) / 2), steps=4)
    page.mouse.move(*window(page, LEFT + 200, bottom), steps=4)
    page.mouse.up()


@pytest.mark.webkit
@pytest.mark.parametrize("how", ["打字", "删掉再打", "剪切再打", "粘贴"])
@pytest.mark.parametrize("choose", SELECTIONS.values(), ids=SELECTIONS)
@BOTH
def test_replacing_a_whole_answer(browser, server, open_page, choose, how):
    """选中整个答案（选到了上下的空线也一样）再换成别的：新的字还在原来那条线上，撤销以后原来的字也在。"""
    mac = open_page(browser, server)
    finished_answer(mac, 4)
    choose(mac)
    if how == "粘贴":
        paste(mac, "NEW")
    else:
        if how != "打字":
            mac.keyboard.press("Backspace" if how == "删掉再打" else "ControlOrMeta+x")
        mac.keyboard.type("NEW")
    assert_on_lines(written(mac), [ROWS[4]])
    for _ in range(3):
        mac.keyboard.press(UNDO)
    assert_on_lines(written(mac), [ROWS[4]])
    for _ in range(3):
        mac.keyboard.press(REDO)
    close(mac)
    assert_on_lines(written(mac), [ROWS[4]])
    assert [t["x"] for t in texts(mac)] == ["NEW"]


@pytest.mark.webkit
@pytest.mark.parametrize("on_lines", [True, False], ids=["横线", "普通的框"])
@BOTH
def test_dragging_selected_words_does_not_lose_them(browser, server, open_page, on_lines):
    """选中一个词拖到下一行放手：不能挪过去，可也不能没了。"""
    page = open_page(browser, server)
    x, y, gap = (LEFT, ROWS[1], GAP) if on_lines else (100, 480, 1.4 * FS)
    click_line(page, y, x=x + 5)
    page.keyboard.type("ONE TWO THREE")
    page.keyboard.press("Enter")
    page.keyboard.type("FOUR FIVE")
    start = window(page, x + 40, y - 6)
    page.mouse.dblclick(*start)
    page.wait_for_function("() => getSelection().toString().trim() === 'TWO'")
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*window(page, x + 50, y + gap - 6), steps=8)
    page.mouse.up()
    page.keyboard.press("Escape")
    page.wait_for_selector(EDITOR, state="hidden")
    assert [t["x"] for t in texts(page)] == ["ONE TWO THREE\nFOUR FIVE"]


@pytest.mark.webkit
@BOTH
def test_replacing_part_of_an_answer_and_the_empty_rules_above(browser, server, open_page):
    """选中从上面的空线到答案中间的一段，换成别的；再只选空线打字：别的字都不换线。"""
    mac = open_page(browser, server)
    finished_answer(mac, 4, "OLDER")
    mac.keyboard.press(LINE_START)
    for key in ["ArrowRight"] * 3 + ["Shift+ArrowUp"] * 2:
        mac.keyboard.press(key)
    mac.keyboard.type("N")
    assert_on_lines(written(mac), [ROWS[4]])
    mac.keyboard.press("ArrowUp")
    mac.keyboard.press("Shift+ArrowUp")
    mac.keyboard.press("Shift+ArrowUp")
    mac.keyboard.type("UP")
    close(mac)
    assert [t["x"].strip("\n") for t in texts(mac)] == ["UP\n\n\nNER"]
    assert 0 <= ROWS[4] - written(mac)[-1][0] <= 4


@BOTH
def test_replacing_a_whole_answer_with_pinyin(browser, server, open_page):
    """全选以后用输入法打字：组字的时候、选好以后都在原来那条线上。"""
    mac = open_page(browser, server)
    finished_answer(mac, 4)
    mac.keyboard.press("ControlOrMeta+a")
    ime = mac.context.new_cdp_session(mac)
    for typed in ("H", "HE", "HEN"):
        ime.send("Input.imeSetComposition", {"text": typed, "selectionStart": len(typed), "selectionEnd": len(typed)})
        assert abs(ROWS[4] - written(mac)[0][0]) <= 4
    ime.send("Input.insertText", {"text": "HEN"})
    assert_on_lines(written(mac), [ROWS[4]])
    mac.keyboard.press(UNDO)
    close(mac)
    assert_on_lines(written(mac), [ROWS[4]])
    assert [t["x"] for t in texts(mac)] == ["OLD"]


@BOTH
def test_pinyin_over_the_empty_rules_too(browser, server, open_page):
    """用鼠标连上下的空线一起选中，再用输入法打字。"""
    mac = open_page(browser, server)
    finished_answer(mac, 4)
    drag_over(mac, ROWS[1] - 8, ROWS[6] - 8)
    ime = mac.context.new_cdp_session(mac)
    ime.send("Input.imeSetComposition", {"text": "HEN", "selectionStart": 3, "selectionEnd": 3})
    assert abs(ROWS[4] - written(mac)[0][0]) <= 4
    ime.send("Input.insertText", {"text": "HEN"})
    close(mac)
    assert_on_lines(written(mac), [ROWS[4]])


@pytest.mark.parametrize("how", ["ControlOrMeta+c", "ControlOrMeta+x"])
@pytest.mark.parametrize("choose", [SELECTIONS["全选"], SELECTIONS["鼠标从上往下拖"]], ids=["全选", "鼠标从上往下拖"])
@BOTH
def test_copied_text_has_no_empty_rows_around_it(browser, server, open_page, choose, how):
    mac = open_page(browser, server)
    mac.context.grant_permissions(["clipboard-read", "clipboard-write"])
    finished_answer(mac, 4, "ONE\n\nTWO")
    choose(mac)
    mac.keyboard.press(how)
    assert mac.evaluate("() => navigator.clipboard.readText()") == "ONE\n\nTWO"


@pytest.mark.parametrize("before", ["粗体", "字号"])
def test_a_format_picked_before_the_rules_are_known(browser, server, before):
    """横线还没取回来就先按了 ⌘B、⌘+ 再打字：框照样坐到线上，选的粗体、字号也留着。"""
    held = []
    mac = open_mac(browser, server.port)
    mac.route("**/api/doc/*/*/text", lambda route: held.append(route))
    open_paper(mac, wait=False)
    click_line(mac, ROWS[1])
    mac.keyboard.press("ControlOrMeta+b" if before == "粗体" else "ControlOrMeta+=")
    for route in held:
        route.continue_()
    mac.wait_for_function("() => __t.nearbyTextKnown()")
    mac.keyboard.type("ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    assert_on_lines(written(mac), ROWS[1:3])
    close(mac)
    [box] = texts(mac)
    assert box["lh"] == GAP
    assert box["b"] == [0, 7] if before == "粗体" else box["fs"] > FS


@pytest.mark.parametrize("at", [0, 2, 4])
def test_the_caret_stays_between_the_same_letters_after_a_merge(browser, server, at):
    """编辑中合进来别的设备在前面、后面加的字：光标还在原来的两个字中间，接着打的字不插错地方。"""
    mac, tablet = open_pages(browser, server.port)
    open_paper(mac)
    click_line(mac, ROWS[3])
    mac.keyboard.type("ABCDE")
    close(mac)
    wait_text(tablet, "ABCDE")
    wait_delivered(mac)
    tablet.bring_to_front()
    tablet.click(TEXT_MAC)
    look(tablet)
    tablet.wait_for_function("() => __t.nearbyTextKnown()")
    draw(tablet, [window(tablet, 300, ROWS[4] - 6)])
    tablet.wait_for_selector(EDITOR, state="visible")
    tablet.keyboard.press("ArrowUp")
    tablet.keyboard.press(LINE_START)
    for _ in range(at):
        tablet.keyboard.press("ArrowRight")
    go_offline(tablet)
    tablet.keyboard.type("x")
    click_line(mac, ROWS[1])  # 在上面的线、答案的后面各加一点
    mac.keyboard.type("UP")
    for key in ("ArrowDown", "ArrowDown", LINE_END):
        mac.keyboard.press(key)
    mac.keyboard.type("Z")
    close(mac)
    wait_delivered(mac)
    tablet.bring_to_front()
    go_online(tablet)
    want = "ABCDE"[:at] + "x" + "ABCDE"[at:]
    wait_text(tablet, f"UP\n\n{want}Z")
    tablet.keyboard.type("y")
    wait_text(mac, f"UP\n\n{want.replace('x', 'xy')}Z")


@pytest.mark.webkit
def test_undo_still_works_after_the_box_was_moved_by_a_new_page(browser, server):
    """编辑中别人在前面插入一页：框跟着挪，字没变，编辑器里的字不重填，撤销照样能退。"""
    mac, other = open_pages(browser, server.port)
    open_paper(mac)
    mac.mouse.click(*window(mac, 300, 450))  # 横线下面的空白处：普通的文字框
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("ONE")
    wait_text(other, "ONE")
    mac.keyboard.press("Enter")
    mac.keyboard.type("TWO")
    wait_text(other, "ONE\nTWO")
    was = texts(mac)[0]["p"][1]
    insert_page_before(other)
    mac.wait_for_function("(was) => __t.texts()[0].p[1] > was + 100", arg=was)
    mac.bring_to_front()
    for _ in range(12):  # Chromium 一个字一步
        mac.keyboard.press(UNDO)
    mac.keyboard.type("Q")
    close(mac)
    assert [t["x"] for t in texts(mac)] == ["Q"]
