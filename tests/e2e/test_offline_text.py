"""离线改文字框（docs/backlog/033-silent-data-loss.md、032 的「文字框怎么合」）：谁打的字都不许没了。

两台设备：平板断线，Mac 连着。编辑锁挡不住断线的设备，连上之后由服务端决定留哪份。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink
from e2e.support import go_offline, go_online, open_pages, stroke_count, wait_delivered, wait_strokes
from e2e.test_text import EDITOR, TEXT_MAC, box_on_screen, drag, texts, wait_text

START = "买牛奶"
BOXES = (
    "() => whiteboard.state.strokes.filter((s) => s.tool === 'text')"
    ".map((s) => { const b = whiteboard.strokeBBox(s); return { id: s.id, x: s.x, box: [b.x0, b.y0, b.x1, b.y1] }; })"
    ".sort((a, b) => a.id < b.id ? -1 : 1)"
)


def write(page, text, start=(300, 200), end=(600, 260)):
    """拖一个框打字，打完按 Esc，点空白处取消选中。"""
    page.bring_to_front()
    page.click(TEXT_MAC)
    drag(page, start, end)
    page.wait_for_selector(EDITOR, state="visible")
    page.keyboard.type(text)
    page.keyboard.press("Escape")


def both_with_a_box(browser, server):
    """两台都看得到同一个框，回执都到了。"""
    mac, tablet = open_pages(browser, server.port)
    write(mac, START)
    wait_text(tablet, START)
    wait_delivered(mac)
    return mac, tablet


def start_editing(page):
    """点两下第一个框，全选。"""
    page.bring_to_front()
    page.keyboard.press("Escape")
    page.keyboard.press("t")
    x0, y0, _, _ = box_on_screen(page)
    page.mouse.dblclick(x0 + 20, y0 + 14)
    page.wait_for_selector(EDITOR, state="visible")
    page.keyboard.press("ControlOrMeta+a")


def rewrite(page, text):
    """把第一个框里的字整个换成 ``text``。"""
    start_editing(page)
    page.keyboard.type(text)
    page.keyboard.press("Escape")
    page.wait_for_selector(EDITOR, state="hidden")
    wait_text(page, text)


def delete_box(page):
    """选中第一个框，删掉。"""
    start_editing(page)
    page.keyboard.press("Escape")
    page.keyboard.press("Backspace")
    wait_strokes(page, 0)


def reconnect(tablet):
    tablet.bring_to_front()
    go_online(tablet)
    wait_delivered(tablet)


def wait_words(page, want):
    page.wait_for_function(
        f"(want) => JSON.stringify(({BOXES})().map((one) => one.x).sort()) === JSON.stringify(want)",
        arg=sorted(want),
        timeout=8000,
    )


def assert_same_boxes(mac, tablet, words):
    """两台上都是这些字，编号、位置一样；平板重新从 Mac 取一次还是一样。"""
    for page in (mac, tablet):
        wait_words(page, words)
    assert mac.evaluate(BOXES) == tablet.evaluate(BOXES)
    tablet.evaluate("() => whiteboard.resync()")
    tablet.wait_for_function("() => whiteboard.net.joined")
    wait_words(tablet, words)
    assert mac.evaluate(BOXES) == tablet.evaluate(BOXES)


# ------------------------------------------------- 一边改字、一边删了框


def test_words_written_offline_survive_the_box_being_deleted(browser, server):
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    delete_box(mac)
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买牛奶和鸡蛋"])
    x0, y0, x1, y1 = box_on_screen(mac)
    assert ink(mac, (x0, y0, x1, y1)) > 0, "Mac 的屏幕上没有画出来"


def test_the_editor_stays_open_when_the_box_was_deleted_meanwhile(browser, server):
    """断线时还开着编辑器：连上之后接着打的字也在。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    tablet.keyboard.type("买牛奶和")
    wait_text(tablet, "买牛奶和")
    delete_box(mac)
    reconnect(tablet)
    wait_text(mac, "买牛奶和")
    assert tablet.is_visible(EDITOR), "正在打字，编辑器没了"
    tablet.keyboard.type("鸡蛋")
    tablet.keyboard.press("Escape")
    wait_text(mac, "买牛奶和鸡蛋")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买牛奶和鸡蛋"])


def test_a_box_only_moved_offline_does_not_come_back(browser, server):
    """断线时只挪了框、没有打字：别人删了就是删了。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    tablet.bring_to_front()
    tablet.keyboard.press("t")
    x0, y0, _, _ = box_on_screen(tablet)
    tablet.mouse.click(x0 + 20, y0 + 14)
    drag(tablet, (x0 + 20, y0 + 14), (x0 + 80, y0 + 90))
    tablet.wait_for_function("() => whiteboard.net.outbox.length > 0")
    delete_box(mac)
    reconnect(tablet)
    wait_strokes(tablet, 0)
    assert stroke_count(mac) == 0


# ------------------------------------------------- 两边都改了字


def test_words_written_on_both_sides_are_both_kept(browser, server):
    """平板断线时改的，连上时不能盖掉 Mac 后写的：Mac 的留在原处，平板的变成下面一个新的框。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    rewrite(mac, "买两盒牛奶")
    where = {one["x"]: one for one in mac.evaluate(BOXES)}["买两盒牛奶"]
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶", "买牛奶和鸡蛋"])
    found = {one["x"]: one for one in mac.evaluate(BOXES)}
    assert found["买两盒牛奶"] == where, "Mac 刚写的那个框动了"
    new = found["买牛奶和鸡蛋"]["box"]
    assert new[1] >= where["box"][3], "两个框叠在一起"
    assert new[1] < where["box"][3] + 60 and new[0] == pytest.approx(where["box"][0], abs=1), "新框不在旁边"

    # 平板上撤销一次：多出来的那个框没了，Mac 写的不动
    tablet.bring_to_front()
    tablet.keyboard.press("Escape")
    tablet.keyboard.press("ControlOrMeta+z")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_an_editor_left_open_goes_on_in_the_new_box(browser, server):
    """断线时编辑器一直开着、一路在打：连上之后接着打的字进新框，不会盖掉 Mac 写的。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    for word in ("买牛奶", "和鸡蛋", "和面包"):  # 每停一下就存一步，断线期间攒了好几步
        tablet.keyboard.type(word)
        tablet.wait_for_function(
            "(w) => whiteboard.net.outbox.some((one) => (one.op.strokes || []).some((s) => (s.x || '').endsWith(w)))",
            arg=word,
        )
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶", "买牛奶和鸡蛋和面包"])
    tablet.wait_for_selector(EDITOR, state="visible")
    tablet.keyboard.type("和糖")
    tablet.keyboard.press("Escape")
    wait_text(mac, "买牛奶和鸡蛋和面包和糖")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶", "买牛奶和鸡蛋和面包和糖"])


def test_an_editor_opened_before_the_other_side_wrote_does_not_overwrite_it(browser, server):
    """断线时只开着编辑器、没打字：连上以后显示 Mac 写的，再打的字不会把它盖掉。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    tablet.wait_for_selector(EDITOR, state="hidden")
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


@pytest.mark.parametrize("restart", [False, True])
def test_words_still_in_the_editor_go_to_a_new_box(browser, server, make_server, restart):
    """断线时打了字、还没存成一步（正在选拼音）就连上了：Mac 写的和这台打的都在。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    tablet.evaluate("() => { whiteboard.text.composing = true; }")
    tablet.keyboard.type("买牛奶和鸡蛋")
    rewrite(mac, "买两盒牛奶")
    if restart:
        wait_delivered(mac)
        server.stop()
        make_server(port=server.port)
        go_online(mac)
    reconnect(tablet)
    tablet.keyboard.press("Escape")
    wait_words(mac, ["买两盒牛奶", "买牛奶和鸡蛋"])
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶", "买牛奶和鸡蛋"])


def test_moving_a_box_offline_does_not_bring_back_the_old_words(browser, server):
    """平板断线时只挪了框，Mac 改了字：Mac 的字留着，不多出一个旧字的框。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    tablet.bring_to_front()
    tablet.keyboard.press("t")
    x0, y0, _, _ = box_on_screen(tablet)
    tablet.mouse.click(x0 + 20, y0 + 14)
    drag(tablet, (x0 + 20, y0 + 14), (x0 + 80, y0 + 90))
    tablet.wait_for_function("() => whiteboard.net.outbox.length > 0")
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_words_written_offline_replace_the_old_ones_when_nobody_else_wrote(browser, server):
    """只有平板改了：还是一个框，是平板写的。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    rewrite(tablet, "买牛奶和鸡蛋和糖")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买牛奶和鸡蛋和糖"])


# ------------------------------------------------- 回执没到


def test_a_deleted_box_does_not_come_back_when_its_receipt_was_lost(browser, server):
    """平板新建的框送到了、回执没到就断线，期间 Mac 删了它：平板重连时重发，框不能再回来。"""
    mac, tablet = open_pages(browser, server.port)
    tablet.evaluate("() => (whiteboard.net.ws.onmessage = () => {})")  # 从这里起回执收不到
    write(tablet, START)
    wait_text(mac, START)
    mac.wait_for_function("() => !document.querySelector('#ui .text-lock')")
    delete_box(mac)
    go_offline(tablet)
    assert tablet.evaluate("() => whiteboard.net.outbox.length") > 0
    reconnect(tablet)
    wait_strokes(tablet, 0)
    assert stroke_count(mac) == 0, "删掉的框又回来了"


def test_a_board_cleared_once_is_not_cleared_again_by_a_resend(browser, server):
    """清空送到了、回执没到就断线：重发不能把 Mac 期间新写的也清掉。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("() => (whiteboard.net.ws.onmessage = () => {})")
    tablet.evaluate("() => whiteboard.actions().onClear()")
    wait_strokes(mac, 0)
    write(mac, "清空之后写的")
    wait_delivered(mac)
    go_offline(tablet)
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["清空之后写的"])
    assert [one["x"] for one in texts(mac)] == ["清空之后写的"]
