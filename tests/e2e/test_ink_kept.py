"""没有马上收下的内容怎么处理（docs/backlog/033-silent-data-loss.md 1.3.1 的独立审查）：留着再试的不能丢，
不该写进去的不能写进去，后来删掉的不能回来。"""

from __future__ import annotations

import asyncio
import time

import pytest

from e2e.support import (
    go_offline,
    go_online,
    new_board,
    open_mac,
    open_touch,
    poll_page,
    prepare,
    stroke_count,
    wait_delivered,
    wait_strokes,
)
from e2e.test_chrome import remote_ipad
from e2e.test_embed import draw_embedded, install_demo_app, open_demo, space_strokes
from e2e.test_lost_ink import UNSENT, current, pick_board, wait_board, write_lines
from inksync import models
from whiteboard.server import SPACES_KEY

LINE = [(100, 300), (160, 340), (230, 300)]


@pytest.fixture
def demo(server):
    install_demo_app(server)
    return server


def in_server(server, coro):
    return asyncio.run_coroutine_threadsafe(coro, server._loop).result(10)


def demo_hub(server):
    return server.app[SPACES_KEY].get("demo")


def wait_saved(server, board, count):
    """服务端存下的那道题上有 ``count`` 笔。"""
    for _ in range(100):
        if len(space_strokes(server, "demo", board)) >= count:
            break
        time.sleep(0.05)
    assert len(space_strokes(server, "demo", board)) == count


# ------------------------------------------------- 留着再试的


def test_ink_kept_for_later_survives_another_tab(browser, server, monkeypatch):
    """Mac 没收下、留在 iPad 上的几笔：同一个浏览器又开了一个标签页，看了一眼就关掉。回到那块白板时照样送到。"""
    from whiteboard.hub import WhiteboardPolicy

    monkeypatch.setattr(WhiteboardPolicy, "can_deliver_late", lambda *_args: False)  # 旧版本不收，正好留着
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(UNSENT)
    assert poll_page(ipad, "async () => (await __t.savedHeld()) === 3", timeout=15_000)

    glance = prepare(ipad.context.new_page())
    glance.set_extra_http_headers({"X-Forwarded-For": "192.168.1.20"})
    glance.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    glance.wait_for_function("() => __t.joined()")
    wait_board(glance, new)
    glance.close()
    go_offline(ipad)
    go_online(ipad)

    pick_board(mac, old)
    wait_strokes(mac, 3, timeout=15_000)
    wait_board(ipad, old)
    wait_strokes(ipad, 3)
    wait_delivered(ipad)


def test_ink_for_a_board_whose_file_was_away_is_sent_once_it_is_back(browser, server, make_server):
    """断线时写的那块白板，文件被人从文件夹里移走了：说出来，留着。放回去之后还是那一块，照样送到。"""
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    old = current(mac)
    go_offline(ipad)
    write_lines(ipad)
    new = new_board(mac)
    server.stop()
    file = next(server.config.data_dir.rglob(f"{old}.wbz"))
    file.rename(file.with_suffix(".away"))
    again = make_server(port=server.port)
    go_online(mac)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(UNSENT)
    again.stop()
    for page in (mac, ipad):
        page.wait_for_function("() => !__t.joined()")
    file.with_suffix(".away").rename(file)
    make_server(port=server.port)
    for page in (mac, ipad):
        go_online(page)
    pick_board(mac, old)
    wait_strokes(mac, 3, timeout=15_000)
    wait_board(ipad, old)
    wait_delivered(ipad)


@pytest.mark.parametrize("reconnected", [False, True])
def test_ink_for_a_deleted_board_stays_out_of_a_new_one_with_the_same_id(browser, demo, make_gate, reconnected):
    """刷题页断线时在第一题上写了一笔，这道题的白板随后删掉，又用同一个编号新建：旧的那笔不写进新的一块。
    ``reconnected``：中间又断过一次。"""
    gate = make_gate(demo.port)
    pad = open_demo(browser, gate.port)
    pad.evaluate("() => { window.refused = []; pad.on('rejected', (r) => refused.push([r.board, r.reason, r.held])); }")
    gate.refuse()
    pad.wait_for_function("() => pad.status === 'offline'")
    draw_embedded(pad, LINE)
    pad.evaluate("() => { pad.open('q2', { create: {} }).catch(() => {}); }")
    in_server(demo, demo_hub(demo).delete_board("q1"))
    gate.restore()
    pad.wait_for_function("() => pad.board.id === 'q2' && refused.length > 0", timeout=15_000)
    if reconnected:
        gate.refuse()
        pad.wait_for_function("() => pad.status === 'offline'")
        gate.restore()
        pad.wait_for_function("() => pad.status === 'online'", timeout=15_000)
    pad.evaluate("() => pad.open('q1', { create: {} }).then(() => true)")
    draw_embedded(pad, [(300, 500), (360, 540), (430, 500)])  # 这一笔是写在新的一块上的
    pad.wait_for_function("() => pad.status === 'online' && pad.snapshot().strokes.length === 1")
    wait_saved(demo, "q1", 1)
    assert pad.evaluate("() => refused") == [["q1", "deleted", True]]


# ------------------------------------------------- 后来删掉的


def test_a_refused_edit_does_not_bring_back_a_box_deleted_later(browser, server, monkeypatch):
    """两边写的合起来超过了 Mac 收得下的，平板的那一步留着；后来把这个框删了。重新连上之后框不能又回来。"""
    monkeypatch.setattr(models, "MAX_TEXT_CHARS", 30)
    mac, tablet = open_mac(browser, server.port), open_touch(browser, server.port)
    box = {
        "id": "note",
        "tool": "text",
        "color": "#000000",
        "w": 1,
        "p": [300, 300, 0, 500, 340, 0],
        "x": "字",
        "fs": 18,
    }
    tablet.evaluate("(box) => __t.addStrokes([box])", box)
    wait_strokes(mac, 1)
    go_offline(tablet)
    for page, words in ((mac, "甲" * 20), (tablet, "乙" * 20)):
        page.evaluate("(x) => __t.changeTexts([{ id: 'note', x }])", "字" + words)
    wait_delivered(mac)
    go_online(tablet)
    tablet.wait_for_selector(UNSENT)
    tablet.evaluate("() => __t.removeStrokes(['note'])")
    wait_strokes(mac, 0)
    go_offline(tablet)
    go_online(tablet)
    wait_delivered(tablet)
    tablet.evaluate("() => __t.askAgain()")
    wait_delivered(tablet)
    assert (stroke_count(mac), stroke_count(tablet)) == (0, 0)


def test_two_hundred_long_boxes_are_deleted_without_losing_the_connection(browser, server):
    """一次删掉两百个很长的文字框：发出去的话带着每个框原来的样子，合起来超过一条消息的上限，要拆开发。"""
    page = open_mac(browser, server.port)
    # 放得远远的，不用画出来；带着换行的位置，不用一个个量
    page.evaluate("""() => __t.addStrokes([...Array(200)].map((_, i) => ({ id: `box-${i}`, tool: 'text', color: '#000000',
      w: 1, fs: 18, p: [90000 + i * 60, 90000, 0, 90050 + i * 60, 90030, 0], x: '字'.repeat(15000), br: [7000] })))""")
    wait_delivered(page, timeout=60_000)
    page.evaluate("() => { window.lost = 0; setInterval(() => { if (__t.offline()) lost += 1; }, 20); }")
    page.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_delivered(page, timeout=60_000)
    assert page.evaluate("() => lost") == 0
    look = open_mac(browser, server.port)
    assert stroke_count(look) == 0


# ------------------------------------------------- 没做成要说出来


def test_a_clear_that_arrives_after_the_mac_moved_on_is_said(browser, server):
    """iPad 断线时写了三笔又清空，Mac 换了白板：清空不收（会清掉别人后来写的），要说出来。"""
    server.config.set_remote_permission("clear", True)
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    write_lines(mac)
    wait_strokes(ipad, 3)
    old = current(mac)
    go_offline(ipad)
    ipad.evaluate("() => __t.clearBoard()")
    wait_strokes(ipad, 0)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(f'{UNSENT}:has-text("原来的白板没有清空")')
    pick_board(mac, old)
    wait_board(ipad, old)
    wait_strokes(ipad, 3)
    wait_strokes(mac, 3)


def test_a_refused_clear_is_said_even_right_after_refused_ink(browser, server, monkeypatch):
    """iPad 断线时写了三笔又清空，Mac 换了白板，两样都没收下：先说笔迹会再试，清空没有做成也要说，不能只说第一条。"""
    from whiteboard.hub import WhiteboardPolicy

    monkeypatch.setattr(WhiteboardPolicy, "can_deliver_late", lambda *_args: False)
    server.config.set_remote_permission("clear", True)
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    go_offline(ipad)
    write_lines(ipad)
    ipad.evaluate("() => __t.clearBoard()")
    wait_strokes(ipad, 0)
    new = new_board(mac)
    go_online(ipad)
    wait_board(ipad, new)
    ipad.wait_for_selector(f'{UNSENT}:has-text("将自动重试")')
    ipad.wait_for_selector(f'{UNSENT}:has-text("原来的白板没有清空")')
    assert ipad.locator(UNSENT).count() == 2, "三笔只说一次，清空说一次"


def test_a_board_that_cannot_be_read_does_not_leave_the_page_waiting(browser, demo, monkeypatch):
    """换题时服务端读那道题的白板出了错：页面不能显示连着、写的却不发；那块读得出来了就自己换过去。"""
    pad = open_demo(browser, demo.port)
    hub = demo_hub(demo)
    in_server(demo, hub.create_board("q9", {}))
    in_server(demo, hub.flush())
    in_server(demo, forget(hub, "q9"))
    read, fail = hub.storage.read_file, [True]

    def broken(board):
        if board == "q9" and fail[0]:
            raise RuntimeError("读不了")
        return read(board)

    monkeypatch.setattr(hub.storage, "read_file", broken)
    pad.evaluate("() => { window.states = [pad.status]; pad.on('status', (s) => states.push(s)); }")
    pad.evaluate("() => { pad.open('q9').catch(() => {}); }")
    pad.wait_for_function("() => states.includes('offline')", timeout=15_000)
    fail[0] = False
    pad.wait_for_function("() => pad.board.id === 'q9' && pad.status === 'online'", timeout=15_000)
    draw_embedded(pad, LINE)
    pad.wait_for_function("() => pad.status === 'online' && pad.snapshot().strokes.length === 1")
    wait_saved(demo, "q9", 1)


async def forget(hub, board):
    hub.forget(board)
