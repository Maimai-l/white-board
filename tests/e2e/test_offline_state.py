"""断线时、回执还没到时做的事，之后两台设备显示的一样（docs/backlog/033-silent-data-loss.md 的 A17、A20、A21、A23、B4、B5）。

两个窗口打开同一块板，一样大，所以同一个屏幕位置就是板上同一个地方。随机的步骤见
tests/fault/test_page_sessions.py，这里是用户报得出来的那几种。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink
from e2e.support import (
    draw,
    fire,
    go_offline,
    go_online,
    gone,
    new_board,
    open_gallery,
    open_mac,
    pick_pixel_eraser,
    poll_page,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import drop_pdf, page_point
from e2e.test_embed import CACHED_STROKES
from e2e.test_gallery import rename_from_menu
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


def test_a_name_changed_in_the_library_while_offline_shows_after_reconnecting(two):
    """断线期间，别处先换了背景，又在白板库里改名：连上以后这台显示新名字，不是换背景那时的旧名字。"""
    here, there = two
    go_offline(here)
    choose_background(there, "横线")
    wait_delivered(there)
    open_gallery(there)
    rename_from_menu(there, there.evaluate("() => __t.board().id"), "线性代数")
    there.wait_for_function("() => __t.boards()[0].name === '线性代数'")
    go_online(here)
    here.wait_for_function("() => __t.board().background === 'lines'")
    here.bring_to_front()
    here.wait_for_function("() => document.querySelector('#topbar .topbar-name').innerText === '线性代数'")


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


@pytest.mark.page_errors("测试里故意让这条消息处理不成")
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


@pytest.mark.page_errors("测试里故意让这条消息处理不成")
def test_what_a_fault_kept_off_the_screen_is_there_after_a_refresh(two):
    """别人写的一笔到了，界面这时出错，没有显示。这台接着写，存下来以后刷新：那一笔要看得到。"""
    here, there = two
    here.evaluate("() => __t.breakNext('op')")
    draw(there, LINE)
    here.wait_for_function("() => __t.received() === 1")
    draw(here, OTHER)
    wait_strokes(there, 2)
    wait_delivered(here)
    assert poll_page(
        here, f"async (board) => (await ({CACHED_STROKES})(board)) === 1", here.evaluate("() => __t.board().id")
    )
    here.reload()
    wait_online(here)
    wait_strokes(here, 2)
    wait_same(here, there)
    here.evaluate("() => __t.lookAt(0, 0, 1)")  # 刷新后视野贴着内容，摆回原处再看
    assert drawn(here, LINE_BOX) and drawn(here, OTHER_BOX)


@pytest.mark.page_errors("测试里故意让这条消息处理不成")
def test_what_a_fault_kept_off_the_screen_is_there_after_another_board(two):
    """同上，但不刷新：换到别的白板，断线时换回来，再连上，那一笔要看得到。"""
    here, there = two
    another = here.evaluate("() => __t.board().id")
    board = new_board(there)
    here.wait_for_function("(id) => __t.board().id === id", arg=board)
    wait_delivered(here)
    here.evaluate("() => __t.breakNext('op')")
    draw(there, LINE)
    here.wait_for_function("() => __t.received() === 1")
    here.evaluate("(id) => __t.openBoard(id)", another)
    here.wait_for_function("(id) => __t.board().id === id", arg=another)
    wait_online(here)
    go_offline(here)
    here.evaluate("(id) => __t.openBoard(id)", board)
    here.wait_for_function("(id) => __t.board().id === id", arg=board)
    go_online(here)
    wait_strokes(here, 1)
    assert here.evaluate(PLACES) == there.evaluate(PLACES)
    assert drawn(here, LINE_BOX)


def test_a_stroke_lost_while_the_pen_was_down_is_there_after_a_refresh(two):
    """正写着，Mac 换了白板，又在新的那块写了一笔：抬笔时才处理。处理出错的话，刷新后那一笔要看得到。"""
    here, there = two
    first = here.evaluate("() => __t.board().id")
    board = new_board(there)
    here.wait_for_function("(id) => __t.board().id === id", arg=board)
    there.evaluate("(id) => __t.chooseBoard(id)", first)
    for page in two:
        page.wait_for_function("(id) => __t.board().id === id", arg=first)
    here.bring_to_front()
    here.mouse.move(400, 500)
    here.mouse.down()
    here.mouse.move(450, 520, steps=4)
    here.evaluate("() => __t.breakHeld('op')")
    there.evaluate("(id) => __t.chooseBoard(id)", board)
    there.wait_for_function("(id) => __t.board().id === id", arg=board)
    here.wait_for_function("() => __t.messagesHeld() === 1")
    draw(there, LINE)
    here.wait_for_function("() => __t.messagesHeld() > 1")
    wait_delivered(there)
    here.bring_to_front()
    here.mouse.up()
    here.wait_for_function("(id) => __t.board().id === id", arg=board)
    draw(there, OTHER)
    wait_strokes(here, 1)
    assert poll_page(here, f"async (id) => await ({CACHED_STROKES})(id) === 1", board, timeout=15_000)
    here.reload()
    wait_online(here)
    wait_strokes(here, 2)
    assert here.evaluate(PLACES) == there.evaluate(PLACES)


# ------------------------------------------------------------ 回执来得慢

# 横着的一笔，和竖着擦过它中间的一道
STROKE = [(400 + 20 * i, 300) for i in range(12)]
STROKE_BOX = (390, 290, 630, 310)
BITE = [(500, 300 + y) for y in range(-24, 25, 6)]
BITE_BOX = (498, 290, 502, 310)
MASKS = "() => JSON.stringify(__t.maskSizes())"

# 擦过去，擦掉的还没有随这一帧发出去，写这一笔的回执就到了：都在一个任务里，中间不会有一帧
ERASE_THEN_RECEIPT = """(path) => {
  const mouse = { pointerType: "mouse" };
  __t.fire("pointerdown", ...path[0], mouse);
  for (const at of path.slice(1)) __t.fire("pointermove", ...at, mouse);
  __t.deliverHeld();
}"""


def write_unheard(here, there, points):
    """写一笔：另一台看到了，这台的回执到了但攒着。"""
    here.bring_to_front()
    here.evaluate("() => __t.holdReceipts()")
    draw(here, points)
    wait_strokes(there, 1)
    here.wait_for_function("() => __t.receiptsHeld() === 1")


def test_ink_bitten_just_before_its_receipt_stays_bitten(two):
    """像素橡皮：写完马上擦掉一块，回执这时到了，擦掉的那块不能又冒出来。"""
    here, there = two
    write_unheard(here, there, STROKE)
    pick_pixel_eraser(here)
    here.evaluate(ERASE_THEN_RECEIPT, BITE)
    fire(here, "up", *BITE[-1], "mouse", pressure=0)
    wait_delivered(here)
    there.wait_for_function("() => __t.maskSizes()[0] > 0")
    assert here.evaluate(MASKS) == there.evaluate(MASKS)
    for page in (here, there):
        assert drawn(page, STROKE_BOX) and not drawn(page, BITE_BOX)


def test_ink_erased_just_before_its_receipt_stays_erased(two):
    """整笔橡皮：写完马上擦掉，回执这时到了，这一笔不能又冒出来。"""
    here, there = two
    write_unheard(here, there, STROKE)
    here.click('button[aria-label="橡皮擦"]')
    assert here.evaluate("() => __t.eraserMode()") == "object"
    here.evaluate(ERASE_THEN_RECEIPT, BITE)
    fire(here, "up", *BITE[-1], "mouse", pressure=0)
    wait_delivered(here)
    wait_strokes(there, 0)
    wait_strokes(here, 0)
    for page in (here, there):
        assert not drawn(page, STROKE_BOX)


def test_ink_being_dragged_stays_under_the_mouse_when_its_receipt_arrives(two):
    """套索：写完马上拖走，拖到一半回执到了，这一笔不能跳回原处。"""
    here, there = two
    write_unheard(here, there, LINE)
    here.click(LASSO_MAC)
    draw(here, ring(480, 315, 130), pointer_type="mouse")
    here.wait_for_selector(OUTLINE, state="visible")
    here.mouse.move(480, 315)
    here.mouse.down()
    here.mouse.move(480, 615, steps=10)
    here.wait_for_function("(was) => __t.strokePlaces() !== was", arg=there.evaluate(PLACES))
    dragged = here.evaluate(PLACES)
    here.evaluate("() => __t.deliverHeld()")
    assert here.evaluate(PLACES) == dragged
    assert drawn(here, OTHER_BOX) and not drawn(here, LINE_BOX)
    here.mouse.up()
    wait_same(here, there)
    assert here.evaluate(PLACES) == dragged
