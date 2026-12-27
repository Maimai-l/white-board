"""连接面板里的「同步切换白板」（docs/backlog/032 的「配对」）。

开着时一台换白板大家一起换；关掉后 iPad 和 Mac 窗口各看各的，新建、导入的也只在自己这台打开。
"""

from __future__ import annotations

import pytest

from e2e.support import LIBRARY, gone, open_gallery
from e2e.test_chrome import native_mac, remote_ipad
from e2e.test_pdf_paging import paper_pdf

SWITCH = 'input[role="switch"][aria-label="同步切换白板"]'


def name(page):
    """顶上写着的白板名：Mac 在标题栏，iPad 在左上角。"""
    return page.locator("#topbar .topbar-name, #topleft .corner-text")


def on(page, board):
    name(page).filter(has_text=board).wait_for()


def open_board(page, board):
    open_gallery(page)
    page.locator(f'.board-item:has-text("{board}")').first.click()
    on(page, board)
    gone(page, LIBRARY)


def prepare(config):
    from whiteboard.store import BoardStore

    config.set_remote_permission("manage", True)
    store = BoardStore(config.data_dir)
    for board in ("数学", "物理"):
        store.create_board(board, make_current=False)


@pytest.fixture
def pair(browser, make_server):
    server = make_server(prepare=prepare)
    return native_mac(browser, server.port), remote_ipad(browser, server.port)


def switch(page):
    """点连接图标，返回面板里那个开关。"""
    page.click("#status")
    return page.locator(f".panel {SWITCH}")


def test_the_switch_lets_each_device_keep_its_own_board(pair):
    mac, ipad = pair
    open_board(ipad, "数学")
    on(mac, "数学")  # 开着：一起换

    row = switch(mac)
    assert row.is_checked()
    row.click()
    ipad.click("#status")
    ipad.locator(f".panel {SWITCH}:not(:checked)").wait_for()
    ipad.keyboard.press("Escape")
    gone(ipad, ".panel")

    open_board(ipad, "物理")
    mac.locator('.panel .device-place:has-text("正在查看 物理")').wait_for()
    assert name(mac).inner_text() == "数学"

    open_gallery(ipad)
    ipad.click(".lib-new")
    with ipad.expect_file_chooser() as choosing:
        ipad.click('.lib-new-panel button:has-text("导入 PDF 或图片…")')
    choosing.value.set_files({"name": "讲义.pdf", "mimeType": "application/pdf", "buffer": paper_pdf(1)})
    on(ipad, "讲义")
    mac.locator('.panel .device-place:has-text("正在查看 讲义")').wait_for()
    assert name(mac).inner_text() == "数学"

    switch(ipad).click()  # 在 iPad 上打开：Mac 换到 iPad 正在看的这块
    on(mac, "讲义")
    mac.locator(f".panel {SWITCH}:checked").wait_for()


def test_going_to_another_device_moves_only_this_one(pair):
    mac, ipad = pair
    switch(mac).click()
    open_board(ipad, "数学")
    row = mac.locator('.panel .device-row:has-text("iPad")')
    row.locator('.device-place:has-text("正在查看 数学")').wait_for()
    mac.bring_to_front()
    row.locator('button:has-text("前往")').click()
    on(mac, "数学")
    assert name(ipad).inner_text() == "数学"


def test_alone_there_is_nothing_to_switch_together(pair):
    mac, ipad = pair
    switch(ipad).wait_for()
    mac.close()
    ipad.locator(f".panel {SWITCH}").wait_for(state="detached")


def test_a_device_that_may_not_switch_has_no_switch(browser, server):
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    here = switch(ipad)
    ipad.locator(".panel .device-row").first.wait_for()
    assert here.count() == 0
    switch(mac).wait_for()
