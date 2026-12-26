"""2026-12-22 独立审校找出的测试缺口：断线时的提示、重新载入、几台设备同时擦。

每一条都是把实现改坏、原有的测试照样全过的行为（做法见 docs/design/test-audit.zh-CN.md）。
"""

from __future__ import annotations

import pytest

from e2e.support import (
    LIBRARY,
    TABLET_UA,
    board_menu,
    draw,
    menu_pick,
    new_board,
    open_mac,
    pick_pixel_eraser,
    wait_online,
    wait_strokes,
)
from e2e.test_devices import assert_same_picture, four  # noqa: F401  （four 是 fixture）
from e2e.test_mac_offline import BACK, IPAD_UA, LOST, open_ipad, wait_lost

NOTICE = f'.notice:not(.leaving):has-text("{LOST}")'

# ------------------------------------------------------------- 找不到 Mac 的提示


@pytest.mark.parametrize("what", ["open", "delete", "rename"])
def test_every_change_in_the_library_says_the_mac_is_missing(browser, make_server, make_gate, what):
    """断线时在白板库里打开、删除、重命名白板：和新建一样，点了就说找不到 Mac。"""
    server = make_server(prepare=lambda config: config.remote_permissions.update(manage=True))
    mac = open_mac(browser, server.port)
    first = mac.evaluate("() => whiteboard.state.id")
    new_board(mac)
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port, TABLET_UA)
    gate.refuse()
    wait_lost(page, timeout=6000)
    page.locator(NOTICE).click()  # 点掉断线时的那一条
    page.wait_for_selector(NOTICE, state="detached")
    page.click('button[aria-label="白板库"]')
    card = f'{LIBRARY} .board-item[data-board="{first}"]'
    if what == "open":
        page.click(f"{card} .board-card")
    else:
        board_menu(page, first)
        menu_pick(page, "移到回收站" if what == "delete" else "重命名")
    if what == "rename":
        page.wait_for_function("() => document.activeElement.matches('input.board-name')")
        page.keyboard.type("改个名字")
        page.keyboard.press("Enter")
    page.wait_for_selector(NOTICE, timeout=3000)


def test_the_notice_comes_once_and_not_with_every_attempt(browser, server, make_gate):
    """Mac 一直不在：说一次就够了，不是每试着连一次就弹一条。"""
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port)
    page.clock.install()
    gate.refuse()
    page.clock.run_for(4000)
    page.wait_for_selector(NOTICE)
    page.locator(NOTICE).click()
    page.wait_for_selector(NOTICE, state="detached")
    # 页面里的时间快进，每一轮都真的又试了一次
    for _ in range(4):
        with page.expect_websocket():
            page.clock.run_for(9000)
        page.wait_for_function("() => !whiteboard.net.ws || whiteboard.net.ws.readyState === WebSocket.CLOSED")
        page.clock.run_for(3500)
        assert page.locator(NOTICE).count() == 0


def test_the_notice_leaves_as_soon_as_the_mac_is_back(browser, server, make_gate):
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port)
    page.clock.install()
    gate.refuse()
    page.clock.run_for(4000)
    page.wait_for_selector(NOTICE)
    # 页面里的时间停住：提示不会因为到时间了自己走
    page.clock.pause_at(page.evaluate("() => (Date.now() + 100) / 1000"))
    assert page.locator(NOTICE).count() == 1
    gate.restore()
    page.evaluate("() => dispatchEvent(new Event('online'))")
    wait_online(page)
    page.clock.run_for(500)  # 收起的动画
    page.wait_for_selector(NOTICE, state="detached", timeout=3000)


# ------------------------------------------------------------------- 重新载入


def test_a_page_that_stays_old_reloads_only_once(browser, server):
    """服务端升级了，重新载入拿到的还是旧脚本（缓存）：只载入一次，不能一直刷，写到一半的都没了。"""
    import inksync.server as inksync_server
    from whiteboard.server import SPACES_KEY

    page = open_ipad(browser, server.port)
    mac = open_mac(browser, server.port)
    # 版本号写在这个文件里：重新载入时浏览器给的还是缓存里旧的那份
    old = page.request.get(f"http://127.0.0.1:{server.port}/inksync/version.js").text()
    page.route("**/inksync/version.js", lambda route: route.fulfill(body=old, content_type="text/javascript"))
    page.evaluate("() => { window.__first = true; }")

    async def drop():
        for space in server.app[SPACES_KEY].hubs().values():
            await space.close_connections()

    original = inksync_server.BUILD
    try:
        inksync_server.BUILD = "next-build"
        server.run_coroutine(drop()).result(10)
        page.wait_for_function("() => window.whiteboard && !window.__first", timeout=15000)
        wait_online(page)
        page.evaluate("() => { window.__second = true; }")
        # 又断开、连上两回，每回都还是对不上版本
        for count in (1, 2):
            server.run_coroutine(drop()).result(10)
            page.wait_for_function("() => window.__second && whiteboard.net.joined", timeout=BACK)
            draw(page, [(300, 200 + 100 * count), (360, 240 + 100 * count), (430, 200 + 100 * count)])
            wait_strokes(mac, count)
        assert page.evaluate("() => window.__second") is True
    finally:
        inksync_server.BUILD = original


@pytest.mark.page_errors("载入失败，别的照常")
def test_a_page_that_never_starts_stops_reloading_and_keeps_the_button(browser, server):
    """Mac 在、脚本却一直取不到：自己重新载入三次就停下，留着重试，点了能好。"""
    page = browser.new_context(user_agent=IPAD_UA, has_touch=True).new_page()
    opened, answered = [], []
    page.on("request", lambda request: opened.append(1) if request.is_navigation_request() else None)

    def fourth_answer(response):
        """每次载入起不来都先问一声 Mac 在不在，在才重新载入。"""
        if "version.js" in response.url:
            answered.append(1)
        return len(answered) == 4

    page.route("**/static/js/app.js", lambda route: route.abort())
    with page.expect_response(fourth_answer):
        page.goto(f"http://127.0.0.1:{server.port}/?role=ipad", wait_until="commit")
    retry = page.get_by_role("button", name="重试")
    page.wait_for_function("() => document.querySelector('#mac-lost button')?.disabled === false")
    assert retry.is_visible() and len(opened) == 4
    page.unroute("**/static/js/app.js")
    retry.click()
    wait_online(page)
    assert page.get_by_text(LOST).count() == 0


# ------------------------------------------------------------------- 同时擦


def test_two_devices_rubbing_parts_of_one_stroke_at_once_agree(four):  # noqa: F811
    """两台同时用像素橡皮擦同一笔的不同地方，其中一台的网卡住了：放开以后，哪台上都是两个缺口。"""
    pages, (_other, slow) = four
    mac, late = pages[0], pages[3]
    draw(mac, [(300 + 10 * i, 400) for i in range(50)])
    for page in pages:
        wait_strokes(page, 1)

    def rub(page, x):
        pick_pixel_eraser(page)
        page.mouse.move(x, 340)
        page.mouse.down()
        page.mouse.move(x, 460, steps=6)
        page.mouse.up()

    slow.freeze()
    rub(late, 400)
    late.wait_for_function("() => whiteboard.net.outbox.length > 0")
    rub(mac, 600)
    mac.wait_for_function("() => whiteboard.net.outbox.length === 0")
    slow.thaw()
    assert_same_picture(pages, 1)
