"""读不全的白板以只读方式打开：提示、停止书写、在 Mac 上决定要不要仍然编辑。"""

from __future__ import annotations

import json
import zlib

import pytest

from e2e.support import (
    draw,
    go_offline,
    go_online,
    gone,
    new_board,
    open_mac,
    open_pages,
    serve_with_perms,
    stroke_count,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_lost_ink import UNSENT, current, pick_board, write_lines
from whiteboard.store import BoardStore


def serve_locked(make_server, content):
    """起一个服务端，当前那块白板的文件换成 ``content(原来的路径)`` 返回的字节。"""
    where = {}

    def prepare(config):
        store = BoardStore(config.data_dir)
        path = store.boards_dir / f"{store.current_id}.wbz"
        path.write_bytes(content(path))
        where["path"] = path

    thread = make_server(prepare=prepare)
    return thread, where["path"]


def damaged(_path):
    return b"not a board"


def newer_version(path):
    payload = json.loads(zlib.decompress(path.read_bytes()))
    payload["v"] = 99
    return zlib.compress(json.dumps(payload).encode("utf-8"))


@pytest.mark.webkit
def test_a_board_that_cannot_be_read_opens_read_only_until_unlocked(browser, make_server):
    """文件损坏的白板：两边都提示并停止书写；Mac 上选「仍然编辑」之后，
    先备份原文件，两边一起恢复书写。"""
    thread, board_file = serve_locked(make_server, damaged)
    mac, ipad = open_pages(browser, thread.port)
    for page in (mac, ipad):
        page.wait_for_selector(".dialog.locked")
        assert page.evaluate("() => whiteboard.locked.reason") == "corrupt"
    # 只有 Mac（有管理权限）才有「仍然编辑」；测试里两边都是本机，所以都有
    ipad.locator(".dialog.locked button.danger").wait_for()
    # 两句话：出了什么事，能怎么办（docs/ui-text.md）
    assert ipad.locator(".dialog.locked .ask-text").inner_text() == "无法完整读取这块白板"
    assert ipad.locator(".dialog.locked .ask-note").inner_text() == "仍然编辑会先备份原文件"
    assert ipad.locator(".dialog.locked button.danger").get_attribute("title") == "仍然编辑"

    # 只读时落笔不生效，也不会发给服务端（合成事件直接发到画布上，不经过提示框）
    draw(ipad, [(300, 300), (360, 340), (430, 300)])
    assert stroke_count(ipad) == 0
    assert thread.hub.board().strokes == {}
    assert board_file.read_bytes() == b"not a board"

    mac.locator(".dialog.locked button.danger").click()
    for page in (mac, ipad):
        page.wait_for_function("() => whiteboard.locked === null")
    # 在 Mac 上选了之后，iPad 上还开着的那个提示也自己收起来
    for page in (mac, ipad):
        gone(page, ".dialog.locked")
    backups = list((thread.config.data_dir / "backups" / "locked").glob("*.wbz"))
    assert len(backups) == 1 and backups[0].read_bytes() == b"not a board"

    draw(ipad, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(mac, 1)


def test_keep_read_only_really_keeps_it_read_only(browser, make_server):
    thread, path = serve_locked(make_server, lambda _p: b"damaged")
    mac, _ipad = open_pages(browser, thread.port)
    mac.wait_for_selector(".dialog.locked")
    mac.click('.dialog.locked button[title="保持只读"]')
    gone(mac, ".dialog.locked")
    draw(mac, [(300, 300), (380, 340)], pointer_type="mouse")
    assert stroke_count(mac) == 0
    assert thread.hub.board().locked
    assert path.read_bytes() == b"damaged"


def test_a_board_from_a_newer_version_says_so(browser, make_server):
    thread, _path = serve_locked(make_server, newer_version)
    mac, _ipad = open_pages(browser, thread.port)
    mac.wait_for_selector(".dialog.locked")
    assert "更新版本" in mac.inner_text(".dialog.locked")
    assert mac.evaluate("() => whiteboard.locked.reason") == "newer"


def test_a_device_without_manage_cannot_unlock(browser, make_server):
    """没有「管理白板」权限的设备只看得到说明，没有「仍然编辑」。"""
    thread, _path = serve_locked(make_server, damaged)
    _mac, ipad = open_pages(browser, thread.port)
    serve_with_perms(ipad, "clear export settings")
    ipad.wait_for_selector(".dialog.locked")
    assert ipad.query_selector(".dialog.locked button.danger") is None
    assert "可以在 Mac 上选择仍然编辑" in ipad.inner_text(".dialog.locked")


@pytest.mark.parametrize("reason", ["missing", "unreadable"])
def test_a_board_whose_file_is_not_there_yet_does_not_offer_to_edit(browser, server, make_server, reason):
    """从白板库打开一块白板，它的文件被移走了，或者暂时读不了：没有内容可以改，点「仍然编辑」什么也不会发生，
    所以不给这个按钮，也不说可以选它。文件回来以后自己就能写。"""
    mac = open_mac(browser, server.port)
    draw(mac, [(300, 500), (360, 540), (430, 500)], pointer_type="mouse")
    wait_strokes(mac, 1)
    wait_delivered(mac)
    board = current(mac)
    new_board(mac)
    mac.reload()  # 刚写的那一笔不用再补发：补发会让服务端先把这块白板读进来
    wait_online(mac)
    server.stop()  # 重新打开应用：这块白板还没有读进内存
    again = make_server(port=server.port)
    go_online(mac)
    path = server.config.data_dir / "boards" / f"{board}.wbz"
    away = path.with_suffix(".away")
    path.rename(away)
    if reason == "unreadable":
        path.mkdir()
    pick_board(mac, board)
    mac.wait_for_selector(".dialog.locked")
    assert again.hub.board().problem["reason"] == reason
    assert mac.locator(".dialog.locked .ask-text").inner_text() == "无法完整读取这块白板"
    assert mac.locator(".dialog.locked button").all_inner_texts() == ["保持只读"]
    assert "仍然编辑" not in mac.inner_text(".dialog.locked")

    if reason == "unreadable":
        path.rmdir()
    away.rename(path)
    gone(mac, ".dialog.locked", timeout=15_000)
    wait_strokes(mac, 1, timeout=15_000)
    draw(mac, [(300, 600), (360, 640), (430, 600)], pointer_type="mouse")
    wait_strokes(mac, 2)


def test_ink_written_offline_arrives_once_the_board_is_unlocked(browser, server, make_server):
    """iPad 断线时写了三笔，这期间白板的文件坏了、成了只读：连上之后说解除只读后自动重试；
    Mac 上点「仍然编辑」，三笔就到，不用重新连接。"""
    mac, ipad = open_pages(browser, server.port)
    board = current(mac)
    go_offline(ipad)
    write_lines(ipad)

    server.stop()
    path = server.config.data_dir / "boards" / f"{board}.wbz"
    make_server(prepare=lambda _config: path.write_bytes(b"not a board"), port=server.port)
    mac.wait_for_selector(".dialog.locked")
    go_online(ipad)
    ipad.wait_for_selector(f'{UNSENT}:has-text("白板解除只读后将自动重试")')
    assert stroke_count(mac) == 0

    mac.locator(".dialog.locked button.danger").click()
    wait_strokes(mac, 3, timeout=8000)
    wait_delivered(ipad)
    wait_strokes(ipad, 3)


@pytest.mark.webkit
def test_a_board_becomes_writable_when_its_file_is_back(browser, server, make_server):
    """文件只同步了一半，白板只读地开着：下载完之后不用点、不用重启，提示收起来，内容出来，能接着写；
    iPad 断线时写的、只读期间没收下的也到了。"""
    mac, ipad = open_pages(browser, server.port)
    board = current(mac)
    draw(mac, [(300, 500), (360, 540), (430, 500)], pointer_type="mouse")
    wait_strokes(ipad, 1)
    go_offline(ipad)
    write_lines(ipad)

    server.stop()
    path = server.config.data_dir / "boards" / f"{board}.wbz"
    whole = path.read_bytes()
    make_server(prepare=lambda _config: path.write_bytes(whole[:-20]), port=server.port)
    mac.wait_for_selector(".dialog.locked")
    go_online(ipad)
    ipad.wait_for_selector(f'{UNSENT}:has-text("白板解除只读后将自动重试")')

    aside = path.with_suffix(".sync")
    aside.write_bytes(whole)
    aside.replace(path)
    for page in (mac, ipad):
        gone(page, ".dialog.locked", timeout=15_000)
        wait_strokes(page, 4, timeout=15_000)
    draw(mac, [(300, 600), (360, 640), (430, 600)], pointer_type="mouse")
    wait_strokes(ipad, 5)
