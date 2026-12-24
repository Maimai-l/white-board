"""断线时做的事，连上以后两台设备显示的一样（docs/backlog/033-silent-data-loss.md 的 A17、A20、A21、A23、B4、B5）。

两个窗口打开同一块板，一样大，所以同一个屏幕位置就是板上同一个地方。随机的步骤见
tests/fault/test_page_sessions.py，这里是用户报得出来的那几种。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink
from e2e.support import draw, go_offline, go_online, gone, open_mac, wait_delivered, wait_strokes
from e2e.test_doc_pages import drop_pdf, page_point
from e2e.test_lasso import LASSO_MAC, OUTLINE, mouse_drag, ring

LINE = [(400, 300), (440, 330), (480, 300), (520, 330), (560, 300)]
LINE_BOX = (390, 290, 570, 340)
OTHER = [(400, 600), (480, 620), (560, 600)]
OTHER_BOX = (390, 590, 570, 630)
PLACES = "() => __t.strokePlaces()"


@pytest.fixture
def two(browser, server):
    """都打开着的两个窗口：``here`` 会断线，``there`` 一直连着。"""
    return open_mac(browser, server.port), open_mac(browser, server.port)


def choose_background(page, name):
    page.bring_to_front()
    page.click('#topright button[aria-label="白板设置"]')
    page.click(f'.panel-settings .bg-opt[title="{name}"]')
    page.keyboard.press("Escape")
    gone(page, ".panel")


def wait_same(here, there):
    """两边都送到了，每一笔都在同一个地方。"""
    wait_delivered(here)
    wait_delivered(there)
    there.wait_for_function("(want) => __t.strokePlaces() === want", arg=here.evaluate(PLACES))


def drawn(page, box):
    """屏幕上这一块有没有墨迹。"""
    page.bring_to_front()
    return ink(page, box) > 0


def test_the_background_changed_offline_does_not_stop_the_board_from_syncing(two):
    """A21：断线时换了背景，连上以后别人写的还看得到，换的背景别人也看得到。"""
    here, there = two
    go_offline(here)
    choose_background(here, "横线")
    draw(there, LINE)
    go_online(here)
    wait_delivered(here)
    wait_strokes(here, 1)
    there.wait_for_function("() => __t.board().background === 'lines'")
    draw(there, OTHER)
    wait_strokes(here, 2)
    assert drawn(here, OTHER_BOX)
    draw(here, [(700, 300), (760, 330)])
    wait_strokes(there, 3)
    assert here.evaluate("() => __t.board()") == there.evaluate("() => __t.board()")


def test_ink_erased_undone_and_moved_offline_stays_where_it_was_put(two):
    """A20：断线时删掉一笔、撤销、再用套索挪走，连上以后这台看到的还是挪到的地方。"""
    here, there = two
    draw(here, LINE)
    wait_strokes(there, 1)
    wait_delivered(here)
    go_offline(here)
    here.bring_to_front()
    here.click(LASSO_MAC)
    draw(here, ring(480, 315, 130), pointer_type="mouse")
    here.wait_for_selector(OUTLINE, state="visible")
    here.keyboard.press("Backspace")
    wait_strokes(here, 0)
    here.keyboard.press("ControlOrMeta+z")
    wait_strokes(here, 1)
    draw(here, ring(480, 315, 130), pointer_type="mouse")
    here.wait_for_selector(OUTLINE, state="visible")
    mouse_drag(here, (480, 315), (480, 615))
    here.keyboard.press("Escape")
    moved = here.evaluate(PLACES)
    go_online(here)
    wait_same(here, there)
    assert here.evaluate(PLACES) == moved
    for page in (here, there):
        assert drawn(page, OTHER_BOX) and not drawn(page, LINE_BOX)


def test_ink_written_offline_stays_on_its_page_when_a_page_is_added_before_it(two):
    """A23：断线时写在第 2 页，另一台在它前面插了一页空白：连上以后在第 3 页，就是原来那一页。"""
    here, there = two
    drop_pdf(there, "讲义.pdf", 2)
    there.click(".import-dialog .lib-btn.primary")
    for page in two:
        page.wait_for_function("() => __t.pageCount() === 2", timeout=20_000)
    go_offline(here)
    x, y = page_point(here, 1)
    draw(here, [(x, y), (x + 40, y + 20)])
    assert here.evaluate("() => __t.inkPages()") == [2]
    there.bring_to_front()
    there.mouse.click(*page_point(there, 0), button="right")
    there.click('.menu-layer:not(.leaving) .menu-item:has-text("在后面插入空白页")')
    there.wait_for_function("() => __t.pageCount() === 3")
    go_online(here)
    for page in two:
        page.wait_for_function("() => __t.pageCount() === 3 && __t.strokeCount() === 1")
        assert page.evaluate("() => __t.inkPages()") == [3]
    wait_same(here, there)


def test_one_stroke_the_mac_refuses_does_not_take_the_others_with_it(two):
    """A17、B5：一步里有一笔的坐标大得离谱。那一笔不收，从这台上去掉；其余的照样送到，两台都还能写。"""
    here, there = two
    pen = {"tool": "pen", "color": "#000000", "w": 3}
    good = {**pen, "id": "good", "p": [10, 10, 0.5, 90, 40, 0.5]}
    here.evaluate("(list) => __t.addStrokes(list)", [good, {**pen, "id": "bad", "p": [1e19, 1e19, 0.5, 1e19, 0, 0.5]}])
    wait_strokes(there, 1)
    wait_strokes(here, 1)
    assert here.evaluate(PLACES) == there.evaluate(PLACES) == "good@10,10"
    for page, other in ((here, there), (there, here)):
        before = page.evaluate("() => __t.strokeCount()")
        draw(page, LINE)
        wait_strokes(other, before + 1)


def test_a_fault_while_showing_the_board_does_not_hold_back_what_was_written(two):
    """B4：连上时界面出了错，断线时写的照样送出去。"""
    here, there = two
    go_offline(here)
    draw(here, LINE)
    here.evaluate("() => { __t.breakNext('sync'); __t.breakNext('init'); }")
    go_online(here)
    wait_strokes(there, 1)
    wait_delivered(here)
    draw(here, OTHER)
    wait_strokes(there, 2)
