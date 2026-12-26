"""重连、回执、别人的改动凑在一起时的先后（测试审校 2026-12-24 改坏了没有测试发现的几处接线）。

都只差几毫秒，所以消息什么时候送到由测试定（wire.py），「这一帧还没画」也由测试定（``FREEZE``）。看的仍是用户
看得到的：两台设备上的东西一样，屏幕上画的也一样。
"""

from __future__ import annotations

import pytest

from e2e.screen import count, ink, shot
from e2e.support import (
    draw,
    enable_pk_picker,
    fire,
    go_offline,
    go_online,
    new_board,
    open_mac,
    pick_pixel_eraser,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_chrome import remote_ipad
from e2e.test_doc_pages import drop_pdf, page_point
from e2e.test_lost_ink import current, pick_board, wait_board
from e2e.test_offline_state import BITE, BITE_BOX, PLACES, STROKE, STROKE_BOX, choose_background
from e2e.test_text import EDITOR, TEXT_PK, wait_text
from e2e.wire import Wire

CHANGE_PAGES = """async ([action, page]) => {
  const done = await fetch(`/api/board/${__t.board().id}/pages`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action, page }) });
  if (!done.ok) throw new Error(`改页没有成功：${done.status}`);
}"""
ORDER = "() => __t.strokes().map((s) => s.id)"
BITES = "() => JSON.stringify(__t.strokes()[0].m)"

# 页面不再画下一帧，要到下一帧做的事都等着；THAW 之后接着画。机器忙、切到后台时就是这样
FREEZE = """() => {
  const real = window.requestAnimationFrame.bind(window);
  const late = [];
  window.requestAnimationFrame = (step) => late.push(step);
  window.thaw = () => { window.requestAnimationFrame = real; late.splice(0).forEach((step) => real(step)); };
}"""
THAW = "() => window.thaw()"
POLL = 20  # 页面不画帧时，等条件要按时间看


@pytest.fixture
def two(browser, server):
    """都打开着的两个窗口，一样大：同一个屏幕位置就是板上同一个地方。"""
    return open_mac(browser, server.port), open_mac(browser, server.port)


def rub(page, path):
    """橡皮按下、擦过去，还没抬起。"""
    fire(page, "down", *path[0], "mouse")
    for point in path[1:]:
        fire(page, "move", *point, "mouse")


def lift(page, path):
    page.evaluate(THAW)
    fire(page, "up", *path[-1], "mouse", pressure=0)


# ------------------------------------------------------------ 白板的名字、背景


def test_a_background_not_delivered_yet_is_not_undone_by_someone_elses(two):
    """这台换的背景还在路上，别人换的先到了：不能变成别人的又变回来。这台的后送到，最后就是它。"""
    here, there = two
    wire = Wire(here)
    wire.hold_up = lambda kind: kind == "op"
    choose_background(here, "横线")
    wire.wait_held("op")
    choose_background(there, "点阵")
    here.wait_for_function("() => __t.received() === 1")
    assert here.evaluate("() => __t.board().background") == "lines"
    wire.release()
    wait_delivered(here)
    there.wait_for_function("() => __t.board().background === 'lines'")
    assert here.evaluate("() => __t.board().background") == "lines"


# ------------------------------------------------------------ 上下层


def crossing(name, color, across):
    """在 (500, 300) 交叉的两笔里的一笔。"""
    points = [400, 300, 0.5, 600, 300, 0.5] if across else [500, 200, 0.5, 500, 400, 0.5]
    return {"id": name, "tool": "pen", "color": color, "w": 40, "p": points}


def test_ink_whose_receipt_was_lost_takes_its_place_above_what_came_first(two):
    """别人先写了红的，这台还没看到，又写了蓝的，压在上面；回执没到就断了。重连之后这台上也是蓝的在上面。"""
    here, there = two
    wire = Wire(here)
    wire.hold_down = lambda kind: kind != "pong"
    there.evaluate("(s) => __t.addStrokes([s])", crossing("first", "#ff0000", True))
    wait_delivered(there)
    here.evaluate("(s) => __t.addStrokes([s])", crossing("second", "#0000ff", False))
    wait_strokes(there, 2)
    wait_strokes(here, 1)
    wire.again()
    wait_delivered(here)
    wait_strokes(here, 2)
    assert here.evaluate(ORDER) == there.evaluate(ORDER) == ["first", "second"]
    spot = "() => __t.toWindow(500, 300)"
    for page in two:
        x, y = page.evaluate(spot)
        middle = shot(page, (x - 5, y - 5, x + 5, y + 5))
        assert count(middle, lambda r, g, b: b > 200 and r < 60) == 100, "蓝的没有压在红的上面"


# ------------------------------------------------------------ 文档板的页挪过


def open_document(here, there, blanks):
    """两台都打开一份一页的 PDF，后面加了 ``blanks`` 页空白。"""
    drop_pdf(there, "讲义.pdf", 1)
    for page in (here, there):
        page.wait_for_function("() => __t.pageCount() === 1", timeout=20_000)
    for _ in range(blanks):
        there.evaluate(CHANGE_PAGES, ["insert-after", 0])
    for page in (here, there):
        page.wait_for_function("(n) => __t.pageCount() === n", arg=1 + blanks)


def test_undo_is_cleared_when_pages_moved_but_the_board_looks_the_same(two):
    """这台删掉第 2 页上的一笔，断线；别处在前面插一页、又删掉最后一页。页数、大小和原来一模一样，但第 2 页已经是
    第 3 页了：撤销不能把那一笔放回第 2 页。"""
    here, there = two
    open_document(here, there, 2)
    x, y = page_point(here, 1)
    draw(here, [(x, y), (x + 60, y + 20)])
    here.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_delivered(here)
    go_offline(here)
    there.evaluate(CHANGE_PAGES, ["insert-after", 0])
    there.evaluate(CHANGE_PAGES, ["delete", 3])
    there.wait_for_function("() => __t.pageCount() === 3")
    go_online(here)
    wait_delivered(here)
    here.bring_to_front()
    here.keyboard.press("ControlOrMeta+z")
    wait_delivered(here)
    assert here.evaluate("() => __t.strokeCount()") == 0


def test_ink_written_while_the_board_is_fetched_again_stays_on_its_page(two):
    """这台正在重新要整块白板（出过错之后会这样），这一瞬间写在第 2 页；别处同时在前面插了一页。连上以后在
    第 3 页，就是原来那一页。"""
    here, there = two
    open_document(here, there, 1)
    wire = Wire(here)
    wire.hold_up = lambda kind: kind in ("hello", "open")
    here.evaluate("() => __t.askAgain()")
    wire.wait_held("hello")
    x, y = page_point(here, 1)
    draw(here, [(x, y), (x + 60, y + 20)])
    assert here.evaluate("() => __t.inkPages()") == [2]
    there.evaluate(CHANGE_PAGES, ["insert-after", 0])
    there.wait_for_function("() => __t.pageCount() === 3")
    wire.release()
    for page in two:
        page.wait_for_function("() => __t.pageCount() === 3 && __t.strokeCount() === 1")
    wait_delivered(here)
    assert here.evaluate("() => __t.inkPages()") == there.evaluate("() => __t.inkPages()") == [3]
    assert here.evaluate(PLACES) == there.evaluate(PLACES)


# ------------------------------------------------------------ 擦掉的，这一帧还没画


def on_the_way(wire, there, change):
    """``there`` 做一件事，那条操作在 ``here`` 这头攒着。返回它到之前收到了第几步。"""
    wire.hold_down = lambda kind: kind == "op"
    change()
    wait_delivered(there)
    wire.wait_held("op")
    return wire.page.evaluate("() => __t.received()")


@pytest.mark.parametrize("arriving", ["change", "board"])
def test_ink_erased_in_this_frame_does_not_come_back(two, arriving):
    """整笔橡皮刚擦掉，还没到下一帧，别人对这一笔的改动（或者重新要的整块白板）到了：擦掉的不能又冒出来。"""
    here, there = two
    wire = Wire(here)
    draw(here, STROKE)
    wait_strokes(there, 1)
    wait_delivered(here)
    here.click('button[aria-label="橡皮擦"]')
    assert here.evaluate("() => __t.eraserMode()") == "object"
    if arriving == "change":
        thicker = "() => __t.changeTexts(__t.strokes().map(({ id }) => ({ id, w: 9 })))"
        seen = on_the_way(wire, there, lambda: there.evaluate(thicker))
    here.bring_to_front()
    here.evaluate(FREEZE)
    rub(here, BITE)
    assert here.evaluate("() => __t.strokeCount()") == 0
    if arriving == "change":
        wire.release()
        here.wait_for_function("(seen) => __t.received() > seen", arg=seen, polling=POLL)
    else:
        wire.heard.clear()
        here.evaluate("() => __t.askAgain()")
        here.wait_for_function("() => __t.joined()", polling=POLL)
        assert "init" in [msg["t"] for msg in wire.heard]
    assert here.evaluate("() => __t.strokeCount()") == 0, "擦掉的又出来了"
    lift(here, BITE)
    wait_strokes(there, 0)
    wait_delivered(here)
    assert here.evaluate("() => __t.strokeCount()") == 0
    for page in two:
        assert ink(page, STROKE_BOX) == 0


def test_a_bite_taken_in_this_frame_stays_when_someone_else_bites_elsewhere(two):
    """像素橡皮刚擦掉一块，还没到下一帧，别人在这一笔的另一处擦的到了：这台擦掉的那块不能又冒出来。"""
    here, there = two
    wire = Wire(here)
    draw(here, STROKE)
    wait_strokes(there, 1)
    wait_delivered(here)
    pick_pixel_eraser(here)
    pick_pixel_eraser(there)
    elsewhere = [(x + 80, y) for x, y in BITE]
    seen = on_the_way(wire, there, lambda: draw(there, elsewhere, "mouse"))
    here.bring_to_front()
    here.evaluate(FREEZE)
    rub(here, BITE)
    wire.release()
    here.wait_for_function("(seen) => __t.received() > seen", arg=seen, polling=POLL)
    lift(here, BITE)
    wait_delivered(here)
    there.wait_for_function("(want) => JSON.stringify(__t.strokes()[0].m) === want", arg=here.evaluate(BITES))
    for page in two:
        assert ink(page, STROKE_BOX) > 0 and ink(page, BITE_BOX) == 0


def test_ink_erased_in_the_frame_the_page_goes_away_in_stays_erased(two):
    """橡皮还按着，擦掉的还没到下一帧，页面就被刷新了：再打开，擦掉的还是擦掉的，两台都是。"""
    here, there = two
    draw(here, STROKE)
    wait_strokes(there, 1)
    wait_delivered(here)
    here.click('button[aria-label="橡皮擦"]')
    here.evaluate(FREEZE)
    rub(here, BITE)
    assert here.evaluate("() => __t.strokeCount()") == 0
    here.reload()
    wait_online(here)
    wait_delivered(here)
    assert here.evaluate("() => __t.strokeCount()") == 0
    wait_strokes(there, 0)


# ------------------------------------------------------------ 发出去的先后、出错之后


def test_a_box_emptied_right_before_the_board_changes_stays_gone(browser, server):
    """iPad 断线时打了几个字，又全删掉，这时 Mac 换了白板。连上时先收到新的那块，字框才收尾：删掉要排在打字后面送，
    不然原来那块上又多出一个删过的字框。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    enable_pk_picker(ipad)
    go_offline(ipad)
    ipad.click(TEXT_PK)
    draw(ipad, [(300, 200), (420, 250), (560, 300)])
    ipad.wait_for_selector(EDITOR)
    ipad.keyboard.type("不要了")
    wait_text(ipad, "不要了")
    ipad.evaluate("() => __t.holdTyping()")  # 换白板时，删掉的还没到同步的时候
    ipad.keyboard.press("ControlOrMeta+a")
    ipad.keyboard.press("Backspace")
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    wait_delivered(ipad)
    pick_board(mac, old)
    mac.wait_for_function("() => __t.joined()")
    assert mac.evaluate("() => __t.texts()") == []


@pytest.mark.page_errors("测试里故意让这条消息处理不成")
def test_after_a_fault_only_one_reconnect_fetches_the_whole_board(two):
    """处理别人的一笔时出了错：下次连上取整块，补上漏掉的。补上之后再断，又只取差量，不是每次都重传。"""
    here, there = two
    wire = Wire(here)
    here.evaluate("() => __t.breakNext('op')")
    draw(there, STROKE)
    here.wait_for_function("() => __t.received() === 1")
    assert here.evaluate("() => __t.strokeCount()") == 0
    assert wire.again() == "init"
    wait_strokes(here, 1)
    assert wire.again() == "sync"
    assert wire.again() == "sync"
    assert here.evaluate(PLACES) == there.evaluate(PLACES)


def test_one_bite_the_mac_refuses_does_not_take_the_others_with_it(two):
    """一下擦过两笔，其中一笔的擦痕 Mac 不收：另一笔上擦掉的照样算数，两台都看得到。"""
    here, there = two
    wire = Wire(here)
    for y in (300, 340):
        draw(here, [(400, y), (500, y), (600, y)])
    wait_strokes(there, 2)
    wait_delivered(here)
    good, bad = here.evaluate(ORDER)

    def spoil(msg):
        """这一笔的擦痕在路上变得不合法。"""
        if msg["t"] == "op" and msg["op"]["op"] == "mask":
            masks = [{**one, "m": [[1]]} if one["id"] == bad else one for one in msg["op"]["masks"]]
            sent.append(len(masks))
            return {**msg, "op": {**msg["op"], "masks": masks}}
        return msg

    sent = []
    wire.edit_up = spoil
    pick_pixel_eraser(here)
    here.bring_to_front()
    here.evaluate(FREEZE)  # 两笔的擦痕在同一帧里，一起发
    rub(here, [(500, y) for y in range(280, 361, 8)])
    lift(here, [(500, 360)])
    there.wait_for_function("(id) => __t.maskChains(id) === 1", arg=good)
    wait_delivered(here)
    here.wait_for_function("(id) => __t.joined() && __t.maskChains(id) === 0", arg=bad)
    assert sent[0] == 2, "两笔的擦痕没有一起发，测的不是这件事"
    for page in two:
        assert page.evaluate("(ids) => ids.map((id) => __t.maskChains(id))", [good, bad]) == [1, 0]
        assert ink(page, (498, 290, 502, 310)) == 0 and ink(page, (498, 330, 502, 350)) > 0
