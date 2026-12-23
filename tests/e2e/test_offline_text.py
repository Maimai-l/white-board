"""离线改文字框（docs/backlog/033-silent-data-loss.md、032 的「文字框怎么合」）：谁打的字都不许没了。

两台设备：平板断线，Mac 连着。编辑锁挡不住断线的设备，连上之后由服务端把两边的改动合在这个框里
（docs/protocol.zh-CN.md「合并文字框」）。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink
from e2e.support import (
    go_offline,
    go_online,
    new_board,
    open_mac,
    open_pages,
    open_touch,
    stroke_count,
    wait_delivered,
    wait_strokes,
)
from e2e.test_lost_ink import current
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


def move_box(page):
    """选中第一个框，往右下拖。"""
    page.bring_to_front()
    page.keyboard.press("Escape")
    page.keyboard.press("t")
    x0, y0, _, _ = box_on_screen(page)
    page.mouse.click(x0 + 20, y0 + 14)
    drag(page, (x0 + 20, y0 + 14), (x0 + 80, y0 + 90))
    page.keyboard.press("Escape")


def corner(page):
    return page.evaluate(BOXES)[0]["box"][:2]


def undo(page):
    page.bring_to_front()
    page.keyboard.press("Escape")
    page.keyboard.press("ControlOrMeta+z")


def type_steps(page, words):
    """每停一下就存一步，等它进了待发队列再打下一段。"""
    start_editing(page)
    for word in words:
        page.keyboard.type(word)
        page.wait_for_function(
            "(w) => whiteboard.net.outbox.some((one) => (one.op.strokes || []).some((s) => (s.x || '').endsWith(w)))",
            arg=word,
        )


def pinyin(page, text):
    """拼音还没选字：编辑器里有，还没存成一步。"""
    editor = "document.querySelector('" + EDITOR + "')"
    page.evaluate(f"() => {editor}.dispatchEvent(new CompositionEvent('compositionstart'))")
    page.keyboard.type(text)


def choose(page):
    editor = "document.querySelector('" + EDITOR + "')"
    page.evaluate(f"() => {editor}.dispatchEvent(new CompositionEvent('compositionend'))")


def test_a_box_moved_offline_stays_when_it_was_deleted_meanwhile(browser, server):
    """挪的时候不知道别人删了：框留下（032「删除和修改撞上」）。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    move_box(tablet)
    tablet.wait_for_function("() => whiteboard.net.outbox.length > 0")
    delete_box(mac)
    reconnect(tablet)
    assert_same_boxes(mac, tablet, [START])


def test_a_box_edited_and_then_deleted_offline_keeps_what_the_other_side_wrote(browser, server):
    """平板断线时改了字又删掉，Mac 也改了：框留下，Mac 写的在。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    delete_box(tablet)
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_a_box_deleted_brought_back_and_edited_keeps_the_last_words_when_receipts_are_slow(browser, server):
    """删了框、撤销、再改字，回执这时才一条条到：平板自己显示的还是最后改的字，不是撤销出来的那份。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("""() => {
      const { ws } = whiteboard.net;
      const now = ws.onmessage;
      const slow = [];
      ws.onmessage = (event) => slow.push(event);
      window.receive = () => { ws.onmessage = now; slow.forEach((event) => now(event)); };
    }""")
    delete_box(tablet)
    undo(tablet)
    wait_text(tablet, START)
    rewrite(tablet, "最后改的")
    wait_text(mac, "最后改的")
    tablet.evaluate("() => receive()")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["最后改的"])


def test_a_box_written_and_deleted_offline_does_not_flash_back(browser, server):
    """离线新写的框当时就删了：连上之后回执还没到，它也不能又冒出来。"""
    _, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    write(tablet, "写了又删", (300, 400), (600, 460))
    tablet.keyboard.press("Backspace")
    wait_words(tablet, [START])
    tablet.evaluate("""() => {
      window.seen = [];
      whiteboard.on('synced', () => seen.push(whiteboard.state.strokes.map((s) => s.x)));
    }""")
    reconnect(tablet)
    assert tablet.evaluate("() => seen") == [[START]]


def test_a_box_deleted_offline_is_deleted_when_nobody_else_touched_it(browser, server):
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    delete_box(tablet)
    reconnect(tablet)
    wait_strokes(mac, 0)
    assert stroke_count(tablet) == 0


# ------------------------------------------------- 两边都改了


def test_words_written_on_both_sides_are_both_in_the_box(browser, server):
    """改的地方不重叠，都留在这个框里；平板上撤销一次，只退回平板写的。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶和鸡蛋"])
    x0, y0, x1, y1 = box_on_screen(mac)
    assert ink(mac, (x0, y0, x1, y1)) > 0, "Mac 的屏幕上没有画出来"

    undo(tablet)
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_words_written_at_the_same_place_stand_next_to_each_other(browser, server):
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买三盒牛奶")
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒三盒牛奶"])


def test_undoing_a_merged_rewrite_shows_only_what_the_other_side_wrote(browser, server):
    """两边都把原来的字整个换掉：平板撤销之后是 Mac 写的，原来的字不会冒出来；重做又回来。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "第一")
    rewrite(tablet, "第一第二")
    rewrite(mac, "别人写的")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["别人写的第一第二"])
    for want in ("别人写的第一", "别人写的"):
        undo(tablet)
        wait_delivered(tablet)
        assert_same_boxes(mac, tablet, [want])
    tablet.keyboard.press("ControlOrMeta+Shift+z")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["别人写的第一"])


def test_an_edit_undone_offline_leaves_nothing_behind(browser, server):
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    undo(tablet)
    wait_text(tablet, START)
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_wifi_that_drops_unnoticed_while_typing(browser, server, make_gate):
    """正在打字时网断了，页面过几秒才发现：期间打的几段字、Mac 接着写的字，都在这个框里，各一份。"""
    gate = make_gate(server.port)
    mac = open_mac(browser, server.port)
    tablet = open_touch(browser, gate.port)
    write(mac, START)
    wait_text(tablet, START)
    wait_delivered(mac)
    gate.freeze()
    type_steps(tablet, ["第一", "第二", "第三"])
    tablet.keyboard.press("Escape")
    tablet.wait_for_function("() => !whiteboard.net.joined", timeout=25_000)
    mac.wait_for_function("() => !document.querySelector('#ui .text-lock')", timeout=25_000)
    rewrite(mac, "别人写的")
    wait_delivered(mac)
    gate.restore()
    wait_delivered(tablet, 20_000)
    assert_same_boxes(mac, tablet, ["别人写的第一第二第三"])
    undo(tablet)
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["别人写的"])


def test_an_editor_left_open_takes_in_the_other_words(browser, server):
    """断线时编辑器一直开着、一路在打：连上之后 Mac 写的字进到编辑器里，光标还在原来那个字后面，接着打。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    type_steps(tablet, ["买牛奶", "和鸡蛋", "和面包"])
    for _ in range(3):
        tablet.keyboard.press("ArrowLeft")
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶和鸡蛋和面包"])
    tablet.wait_for_function(f"() => document.querySelector('{EDITOR}').textContent === '买两盒牛奶和鸡蛋和面包'")
    tablet.keyboard.type("、糖")
    tablet.keyboard.press("Escape")
    wait_text(mac, "买两盒牛奶和鸡蛋、糖和面包")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶和鸡蛋、糖和面包"])
    undo(tablet)
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])


def test_an_editor_opened_before_the_other_side_wrote_does_not_overwrite_it(browser, server):
    """断线时只开着编辑器、没打字：连上以后里面是 Mac 写的，接着打的字加在后面。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    tablet.keyboard.press("ArrowRight")
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    tablet.keyboard.type("和糖")
    tablet.keyboard.press("Escape")
    wait_text(mac, "买两盒牛奶和糖")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶和糖"])


@pytest.mark.parametrize("restart", [False, True])
def test_the_word_being_composed_is_left_alone(browser, server, make_server, restart):
    """正在选拼音时连上了：选完之前编辑器里一个字都不动，选完再合。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    tablet.keyboard.press("ArrowRight")
    pinyin(tablet, "hetang")
    rewrite(mac, "买两盒牛奶")
    if restart:
        wait_delivered(mac)
        server.stop()
        make_server(port=server.port)
        go_online(mac)
    reconnect(tablet)
    wait_text(tablet, "买两盒牛奶")
    assert tablet.evaluate(f"() => document.querySelector('{EDITOR}').textContent") == "买牛奶hetang"
    choose(tablet)
    wait_text(mac, "买两盒牛奶hetang")
    tablet.keyboard.press("Escape")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶hetang"])


def test_words_not_sent_yet_survive_the_box_being_deleted(browser, server):
    """编辑器里还有没发出去的字，框被 Mac 删了：编辑器不关，字打完照样在。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    start_editing(tablet)
    pinyin(tablet, "买牛奶和鸡蛋")
    delete_box(mac)
    reconnect(tablet)
    assert tablet.is_visible(EDITOR), "正在打字，编辑器没了"
    choose(tablet)
    wait_text(mac, "买牛奶和鸡蛋")
    tablet.keyboard.press("Escape")
    wait_delivered(tablet)
    assert_same_boxes(mac, tablet, ["买牛奶和鸡蛋"])


def test_moving_and_writing_at_the_same_time_keeps_both(browser, server):
    """平板断线时挪了框，Mac 改了字：字是 Mac 的，位置是平板的。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    before = corner(tablet)
    move_box(tablet)
    tablet.wait_for_function("() => whiteboard.net.outbox.length > 0")
    moved = corner(tablet)
    assert moved != before
    rewrite(mac, "买两盒牛奶")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买两盒牛奶"])
    assert corner(mac) == pytest.approx(moved, abs=0.2)


def test_words_written_offline_replace_the_old_ones_when_nobody_else_wrote(browser, server):
    """只有平板改了：就是平板写的。"""
    mac, tablet = both_with_a_box(browser, server)
    go_offline(tablet)
    rewrite(tablet, "买牛奶和鸡蛋")
    rewrite(tablet, "买牛奶和鸡蛋和糖")
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["买牛奶和鸡蛋和糖"])


# ------------------------------------------------- 回执没到


def test_lost_receipts_and_a_restart_do_not_repeat_the_words(browser, server, make_server):
    """字都送到了、回执没到，Mac 应用又重开过，不记得收过什么：重发之后还是一个框、字不重复。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("() => (whiteboard.net.ws.onmessage = () => {})")
    type_steps(tablet, ["第一", "第二", "第三"])
    tablet.keyboard.press("Escape")
    wait_text(mac, "第一第二第三")
    go_offline(tablet)
    server.stop()
    make_server(port=server.port)
    go_online(mac)
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["第一第二第三"])


def test_boards_changed_while_the_words_were_on_their_way(browser, server):
    """平板刚连上，补发的几步还在路上，Mac 就换了白板：1.3.1 之前的页面收到换板之后会再发一遍，每一步到两次。
    原来那块上还是一个框，字不重复。"""
    mac, tablet = both_with_a_box(browser, server)
    old = current(mac)
    go_offline(tablet)
    type_steps(tablet, ["第一", "第二", "第三"])
    tablet.keyboard.press("Escape")
    rewrite(mac, "别人写的")
    wait_delivered(mac)
    tablet.evaluate("""() => {
      const { send } = WebSocket.prototype;
      window.stuck = [];
      WebSocket.prototype.send = function (text) {
        const go = () => this.readyState === 1 && send.call(this, text);
        if (window.stuck && text.includes('"t":"op"')) window.stuck.push(go);
        else go();
      };
    }""")
    go_online(tablet)
    tablet.wait_for_function("() => stuck.length > 0")
    new = new_board(mac)
    tablet.wait_for_function("(id) => whiteboard.state.id === id", arg=new)
    tablet.evaluate("() => { const all = stuck; stuck = null; all.forEach((go) => go()); }")
    wait_delivered(tablet)
    mac.evaluate("(id) => whiteboard.net.send({ t: 'sel', board: id, id })", old)
    for page in (mac, tablet):
        page.wait_for_function("(id) => whiteboard.state.id === id", arg=old)
    assert_same_boxes(mac, tablet, ["别人写的第一第二第三"])


def test_an_old_connection_delivering_late_does_not_overwrite_newer_words(browser, server, make_gate):
    """网断了一下，平板换了新连接，字都送到了；Mac 接着改完，旧连接里攒着的几步这时才到。"""
    gate = make_gate(server.port)
    mac = open_mac(browser, server.port)
    tablet = open_touch(browser, gate.port)
    write(mac, START)
    wait_text(tablet, START)
    wait_delivered(mac)
    gate.strand()
    type_steps(tablet, ["第一", "第二"])
    tablet.keyboard.press("Escape")
    tablet.evaluate("() => dispatchEvent(new Event('online'))")  # 网好了，页面马上重连
    wait_text(mac, "第一第二")
    wait_delivered(tablet)
    mac.wait_for_function("() => !document.querySelector('#ui .text-lock')", timeout=25_000)
    rewrite(mac, "后来写的")
    wait_delivered(mac)
    wait_text(tablet, "后来写的")
    gate.deliver_stranded()
    assert_same_boxes(mac, tablet, ["后来写的"])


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


def test_a_box_kept_against_a_delete_comes_back_on_the_device_that_deleted_it(browser, server):
    """平板删了框，不知道 Mac 刚改过，所以框留下；这个结果没收到就断了线。连上之后平板上也要有这个框。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("() => (whiteboard.net.ws.onmessage = () => {})")
    rewrite(mac, "别人写的")
    wait_delivered(mac)
    delete_box(tablet)
    write(tablet, "删完接着写的", (300, 400), (600, 460))
    wait_words(mac, ["别人写的", "删完接着写的"])  # 排在后面的到了，删除就到过了
    go_offline(tablet)
    reconnect(tablet)
    assert_same_boxes(mac, tablet, ["别人写的", "删完接着写的"])


def test_a_box_kept_against_a_delete_is_there_when_the_page_opens_the_board_again(browser, server):
    """页面自己换白板的（嵌入的手写板）：离线时删了框就换到另一块，删除在那块上才送到，而框因为别人改过留着。
    再打开原来那块，本机缓存里没有这个框，要从服务端取整块。"""
    mac, other = open_mac(browser, server.port), open_mac(browser, server.port)
    write(mac, START)
    wait_text(other, START)
    wait_delivered(mac)
    old = current(mac)
    new = new_board(mac)
    mac.evaluate("(id) => whiteboard.net.send({ t: 'sel', board: id, id })", old)
    for page in (mac, other):
        page.wait_for_function("(id) => whiteboard.state.id === id", arg=old)
        wait_text(page, START)
    go_offline(other)
    delete_box(other)
    rewrite(mac, "别人写的")
    wait_delivered(mac)
    other.evaluate("(id) => { whiteboard.open(id); }", new)
    other.wait_for_function("(id) => whiteboard.net.boardId === id", arg=new)
    reconnect(other)
    other.evaluate("(id) => whiteboard.open(id)", old)
    wait_words(other, ["别人写的"])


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
