"""会悄悄丢掉的笔迹和字（docs/backlog/033-silent-data-loss.md 的 A1 到 A3，和离线改文字框）。

都是两台设备：一台 Mac，一台 iPad。iPad 照默认设置没有「管理白板」权限，只能跟着 Mac 换白板。
"""

from __future__ import annotations

import pytest

from e2e.screen import ink
from e2e.support import (
    LIBRARY,
    draw,
    enable_pk_picker,
    fire,
    go_offline,
    go_online,
    gone,
    new_board,
    open_gallery,
    open_mac,
    poll_page,
    stroke_count,
    wait_delivered,
    wait_strokes,
)
from e2e.test_chrome import remote_ipad
from e2e.test_lasso import mouse_path
from e2e.test_text import EDITOR, TEXT_PK, drag, wait_text

BOARD = "() => __t.board().id"
UNSENT = '.notice:not(.leaving):has-text("部分内容无法同步")'
# 三笔的位置，和它们在 iPad 屏幕上占的那一块。在屏幕正中：iPad 重新打开一块白板时把内容居中
LINES = [[(540, y), (590, y + 20), (640, y)] for y in (300, 400, 500)]
LINES_BOX = (530, 290, 650, 530)


def current(page):
    return page.evaluate(BOARD)


def wait_board(page, board, timeout=15_000):
    page.wait_for_function("(id) => __t.board().id === id", arg=board, timeout=timeout)


def pick_board(mac, board):
    """Mac 上从白板库打开一块白板。"""
    open_gallery(mac)
    mac.dblclick(f'{LIBRARY} .board-item[data-board="{board}"] .board-card')
    wait_board(mac, board)
    gone(mac, ".gallery")


def write_lines(page):
    before = stroke_count(page)
    for line in LINES:
        draw(page, line)
    wait_strokes(page, before + len(LINES))


# ----------------------------------------------------- 换了白板之后才送到的（A2）


def test_ink_written_offline_reaches_its_board_after_the_mac_moved_on(browser, server):
    """iPad 断线时写了三笔，期间 Mac 换了白板：连上之后三笔都在原来那块上，新的那块是空的。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0 and stroke_count(mac) == 0, "写在原来那块上的，不该出现在新的一块上"

    pick_board(mac, old)
    wait_strokes(mac, 3)
    wait_board(ipad, old)
    wait_strokes(ipad, 3)
    assert ink(ipad, LINES_BOX) > 0, "iPad 的屏幕上没有画出来"
    assert ipad.locator(UNSENT).count() == 0


def test_ink_on_its_way_while_the_mac_changes_boards_is_kept(browser, server, make_gate):
    """没断线，换白板那一刻有一笔还在路上：照样落在原来那块。"""
    gate = make_gate(server.port)
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, gate.port)
    old = current(mac)
    gate.freeze()
    draw(ipad, LINES[0])
    new = new_board(mac)
    gate.thaw()
    wait_board(ipad, new)
    wait_delivered(ipad)
    pick_board(mac, old)
    wait_strokes(mac, 1)


def test_ink_written_offline_survives_a_restart_of_the_mac_app(browser, server, make_server):
    """iPad 断线期间，Mac 上的应用重开过，又换了白板。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    server.stop()
    mac.wait_for_function("() => __t.offline()")
    make_server(port=server.port)
    mac.wait_for_function("() => __t.online()", timeout=15_000)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    wait_delivered(ipad)
    pick_board(mac, old)
    wait_strokes(mac, 3)


def test_ink_the_mac_took_but_had_not_saved_survives_a_power_cut(browser, server, make_server, monkeypatch):
    """iPad 写了三笔，Mac 上已经显示，还没存盘就断电：Mac 再开时 iPad 补上，两边都是三笔，存进了文件。"""
    server.hub.core.autosave = 3600
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    write_lines(ipad)
    wait_delivered(ipad)
    wait_strokes(mac, 3)
    with monkeypatch.context() as power_cut:
        power_cut.setattr(type(server.hub.core), "save_all", lambda self: None)
        server.stop()
    again = make_server(port=server.port)
    for page in (mac, ipad):
        page.wait_for_function("() => __t.online()", timeout=15_000)
        wait_board(page, old)
    wait_strokes(ipad, 3)
    wait_strokes(mac, 3)
    wait_delivered(ipad)
    again.save_now()
    assert len(again.hub.store.core.read_file(old)[1]) == 3
    assert ipad.locator(UNSENT).count() == 0


@pytest.mark.parametrize("why", ["old version", "a month ago"])
def test_ink_the_mac_refuses_is_kept_and_said_and_sent_later(browser, server, monkeypatch, why):
    """Mac 上是旧版本，还是不收换白板之前写的；或者那是一个多月前打开的：iPad 说出来，内容留着，回到那块
    白板时送到。"""
    from inksync import hub as inksync_hub

    from whiteboard.hub import WhiteboardPolicy

    if why == "old version":
        monkeypatch.setattr(WhiteboardPolicy, "can_deliver_late", lambda *_args: False)
    else:
        monkeypatch.setattr(inksync_hub, "EPOCH_TTL", -1)
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(UNSENT)
    assert ipad.locator(UNSENT).count() == 1, "三笔只说一次"
    # 刷新页面也不丢：待发队列停笔几秒后写进浏览器的缓存，等它写完
    saved = "async () => (await __t.savedHeld()) === 3"
    assert poll_page(ipad, saved, timeout=15_000)
    ipad.reload()
    wait_board(ipad, new)

    pick_board(mac, old)
    wait_strokes(mac, 3)
    wait_board(ipad, old)
    wait_strokes(ipad, 3)
    wait_delivered(ipad)


def test_ink_for_a_board_deleted_for_good_is_not_dropped_silently(browser, server):
    """断线时写的那块白板已经在 Mac 上彻底删除：说出来，不再重发。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    new = new_board(mac)
    mac.evaluate("(id) => __t.purgeBoard(id)", old)
    mac.wait_for_function("(id) => !__t.boards().some((one) => one.id === id)", arg=old)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(f'{UNSENT}:has-text("原来的白板已永久删除")')


# ----------------------------------------------------- 写到一半换了白板（A1）

HALF = [(300, 300), (360, 340), (420, 300)]
REST = [(480, 340), (540, 300), (600, 340)]


def begin(page, points=HALF):
    """落笔，写一半，笔还按着。"""
    fire(page, "down", *points[0])
    for x, y in points[1:]:
        fire(page, "move", x, y)


def lift(page, points=REST):
    """接着写完，抬笔。"""
    for x, y in points:
        fire(page, "move", x, y)
    fire(page, "up", *points[-1], pressure=0)


def told_to_switch(page, board):
    """等「换到 ``board``」这条消息到了这台设备（笔还按着，屏幕上可能还没换）。"""
    page.wait_for_function("(id) => __t.toldBoard() === id", arg=board)


def x_span(page):
    """白板上唯一那一笔横向有多宽（世界单位）。"""
    return page.evaluate(
        "() => { const x = __t.strokes()[0].p.filter((_, i) => i % 3 === 0); return Math.max(...x) - Math.min(...x); }"
    )


def test_a_stroke_in_progress_stays_on_its_board_when_the_mac_changes_boards(browser, server):
    """iPad 写到一半，Mac 新建了一块白板：写完的整笔在原来那块上，新的那块是空的。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    begin(ipad)
    new = new_board(mac)
    told_to_switch(ipad, new)
    lift(ipad)
    wait_board(ipad, new)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0 and stroke_count(mac) == 0, "写在原来那块上的，落到了新白板"
    assert not ink(ipad, (290, 280, 620, 360)), "新白板的屏幕上还画着原来那一笔"

    pick_board(mac, old)
    wait_strokes(mac, 1)
    assert x_span(mac) == pytest.approx(300, abs=5), "只剩前半截"


def test_a_stroke_the_system_interrupted_does_not_continue_on_the_next_board(browser, server):
    """写到一半换了白板，系统又把这一笔打断（来了通知）：笔还按着，后半截不能画到新的那块上。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    begin(ipad)
    new = new_board(mac)
    told_to_switch(ipad, new)
    fire(ipad, "cancel", *HALF[-1])
    wait_board(ipad, new)
    lift(ipad)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0, "后半截画到了新白板上"
    pick_board(mac, old)
    wait_strokes(mac, 1)


def test_ink_still_being_written_is_not_shown_live_on_the_next_board(browser, server):
    """写到一半换了白板，接着写的那一段不发实时笔迹：看着新白板的 Mac 上不会闪出来。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    mac.evaluate("() => __t.watchLive()")
    begin(ipad)
    mac.wait_for_function("() => __t.liveBoards().length > 1")
    new = new_board(mac)
    told_to_switch(ipad, new)
    for x, y in REST:
        fire(ipad, "move", x, y)
        ipad.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")
    lift(ipad, REST[-1:])
    wait_board(ipad, new)
    wait_delivered(ipad)
    pick_board(mac, old)
    wait_strokes(mac, 1)
    assert not mac.evaluate("() => __t.liveBoards()").count(new)


def test_an_unfinished_stroke_is_kept_when_the_pen_never_reports_lifting(browser, server):
    """抬笔的信号丢了：不能一直停在原来那块，已经写的也不能丢。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    begin(ipad)
    new = new_board(mac)
    told_to_switch(ipad, new)
    wait_board(ipad, new, timeout=10_000)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0
    pick_board(mac, old)
    wait_strokes(mac, 1)


def test_erasing_in_progress_stays_on_its_board(browser, server):
    """橡皮擦到一半换了白板：擦的是原来那块上的。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    write_lines(ipad)
    wait_strokes(mac, 3)
    enable_pk_picker(ipad)
    ipad.click('#pk-host button[aria-label="橡皮擦"]')
    (x, y), *_ = LINES[0]
    begin(ipad, [(x, y - 40), (x, y - 20)])
    new = new_board(mac)
    told_to_switch(ipad, new)
    lift(ipad, [(x, y), (x, y + 20)])
    wait_board(ipad, new)
    wait_delivered(ipad)
    pick_board(mac, old)
    wait_strokes(mac, 2)


def test_text_being_typed_stays_on_its_board(browser, server):
    """iPad 正在打字，Mac 换了白板：没来得及同步的字也在原来那块上。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    enable_pk_picker(ipad)
    ipad.click(TEXT_PK)
    for kind, x, y in (("down", 300, 200), ("move", 420, 250), ("move", 560, 300), ("up", 560, 300)):
        fire(ipad, kind, x, y)
    ipad.wait_for_selector(EDITOR)
    ipad.keyboard.type("第一句")
    wait_text(mac, "第一句")
    ipad.evaluate("() => __t.holdTyping()")  # 换白板时后半句还没到同步的时候
    ipad.keyboard.type("第二句")
    new = new_board(mac)
    wait_board(ipad, new)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0 and stroke_count(mac) == 0, "字落到了新白板"
    pick_board(mac, old)
    wait_text(mac, "第一句第二句")


# ----------------------------------------------------- 一步动了很多笔（A3）

# 第 k 批 1000 笔短线，每批 20 行、每行 50 笔
FILL = """(k) => __t.addStrokes([...Array(1000)].map((_, i) => {
  const x = (i % 50) * 20, y = (k * 20 + Math.floor(i / 50)) * 12;
  return { id: `u${k}-${i}`, tool: 'pen', color: '#000000', w: 3, p: [x, y, .5, x + 9, y + 5, .5] };
}))"""
# 每一笔的编号和起点，两台设备逐个比
PLACES = "() => __t.strokePlaces()"


def filled(browser, server, batches):
    """Mac 上有 ``batches`` 千笔、iPad 上也都到了；Mac 的画面缩到全看得见。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    for k in range(batches):
        mac.evaluate(FILL, k)
        wait_delivered(mac)
    wait_strokes(ipad, batches * 1000, 15_000)
    mac.evaluate("() => __t.fitAll()")
    return mac, ipad


def assert_same_everywhere(mac, ipad, count):
    """都送到之后，两台一样多、位置一样；刷新 iPad（重新从 Mac 取）也一样。"""
    wait_delivered(mac)
    assert stroke_count(mac) == count
    wait_strokes(ipad, count, 15_000)
    want = mac.evaluate(PLACES)
    ipad.wait_for_function(f"(want) => ({PLACES})() === want", arg=want, timeout=15_000)
    ipad.evaluate("() => __t.askAgain()")
    ipad.wait_for_function(f"(want) => __t.joined() && ({PLACES})() === want", arg=want, timeout=15_000)


def test_undoing_a_clear_of_three_thousand_strokes_brings_them_all_back(browser, server):
    mac, ipad = filled(browser, server, 3)
    mac.evaluate("() => __t.clearBoard()")
    wait_strokes(ipad, 0, 9000)
    mac.keyboard.press("ControlOrMeta+z")  # 按一次就全回来
    assert_same_everywhere(mac, ipad, 3000)
    mac.keyboard.press("ControlOrMeta+Shift+z")
    assert_same_everywhere(mac, ipad, 0)


def test_moving_copying_and_deleting_six_thousand_strokes_reaches_the_other_device(browser, server):
    """圈住 6000 笔，拖开、复制一份、删掉、撤销：每一步都是一步，另一台上一笔不少。"""
    mac, ipad = filled(browser, server, 6)
    corner = "([x, y]) => __t.toWindow(x, y)"
    mac.keyboard.press("v")
    around = [(-12, -12), (1005, -12), (1005, 1450), (-12, 1450), (-12, -12)]
    mouse_path(mac, [mac.evaluate(corner, point) for point in around])
    middle = mac.evaluate(corner, [405, 602])
    drag(mac, middle, (middle[0] + 60, middle[1]))
    assert mac.evaluate("() => __t.strokes().find((s) => s.id === 'u5-0').p[0]") > 10, "没有拖动"
    assert_same_everywhere(mac, ipad, 6000)
    mac.keyboard.press("ControlOrMeta+z")
    assert_same_everywhere(mac, ipad, 6000)
    assert mac.evaluate("() => __t.strokes().find((s) => s.id === 'u5-0').p[0]") == 0, "撤销没有一次全部回到原位"

    mac.keyboard.press("ControlOrMeta+d")
    assert_same_everywhere(mac, ipad, 12000)
    mac.keyboard.press("Backspace")  # 选中的是复制出来的那一份
    assert_same_everywhere(mac, ipad, 6000)
    mac.keyboard.press("ControlOrMeta+z")
    assert_same_everywhere(mac, ipad, 12000)


def test_undoing_a_big_clear_also_works_with_an_older_mac_app(browser, server, monkeypatch):
    """1.3 的服务端一条操作只取前 2000 笔：前端自己分批，照样全部回来。"""
    from inksync.hub import BoardRuntime

    apply = BoardRuntime.apply

    def older(self, raw, *args, **kwargs):
        if isinstance(raw, dict) and isinstance(raw.get("strokes"), list):
            raw = {**raw, "strokes": raw["strokes"][:2000]}
        return apply(self, raw, *args, **kwargs)

    monkeypatch.setattr(BoardRuntime, "apply", older)
    mac, ipad = filled(browser, server, 3)
    mac.evaluate("() => __t.clearBoard()")
    wait_strokes(ipad, 0, 9000)
    mac.keyboard.press("ControlOrMeta+z")
    assert_same_everywhere(mac, ipad, 3000)
