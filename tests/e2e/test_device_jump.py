"""跳到别的设备正在看的地方（docs/backlog/022-device-jump.md）。

用户在 iPad 上写着，想让 Mac 的屏幕看同一个地方（反过来也一样）：打开连接面板，名单里
每台设备写着它在第几页，点「前往」就跳过去，看到的范围和那台设备一样。这里像用户一样
滚动、缩放、点按钮，看面板里写的和跳过去之后屏幕上是什么。
"""

from __future__ import annotations

from e2e.support import LIBRARY, open_gallery, open_mac
from e2e.test_chrome import native_mac, remote_ipad
from e2e.test_doc_pages import drop_pdf, page_point, wait_doc

VISIBLE = "() => whiteboard.viewport.visibleRect(whiteboard.renderer.viewW, whiteboard.renderer.viewH)"


def visible(page):
    return page.evaluate(VISIBLE)


def assert_shows(page, other):
    """``page`` 现在看到的范围（Mac 上不算顶栏盖住的那一条）把 ``other`` 整块装下、中心对齐，至少有一边正好贴住。"""
    mine = visible(page)
    bar = page.locator("#topbar")
    if bar.count():
        mine["y0"] += bar.bounding_box()["height"] * (mine["y1"] - mine["y0"]) / page.viewport_size["height"]
    for a, b in (("x0", "x1"), ("y0", "y1")):
        assert abs((mine[a] + mine[b]) / 2 - (other[a] + other[b]) / 2) < 2, (mine, other)
    width = (mine["x1"] - mine["x0"]) / (other["x1"] - other["x0"])
    height = (mine["y1"] - mine["y0"]) / (other["y1"] - other["y0"])
    assert min(width, height) > 0.99 and abs(min(width, height) - 1) < 0.01, (mine, other)


def settled(page):
    """等跳转的视野动画走完（点「前往」时同步开始，走完 viewAnim 归零）。"""
    page.wait_for_function("() => !whiteboard.pendingJump && !whiteboard.jumpQueued && !whiteboard.viewAnim")


def test_the_ipad_jumps_to_where_the_mac_is_looking(browser, server):
    """无限白板：Mac 缩小、滚到别处画一笔；iPad 在连接状态里点 Mac 的「前往」，
    看到和 Mac 一样的范围，那一笔在 iPad 屏幕正中。"""
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)

    mac.mouse.move(600, 400)
    mac.keyboard.press("Meta+Minus")
    for _ in range(4):
        mac.mouse.wheel(900, 1300)
    stage = mac.evaluate("() => { const r = whiteboard.input.stage.getBoundingClientRect(); return [r.left, r.top]; }")
    cx = stage[0] + mac.evaluate("() => whiteboard.renderer.viewW") / 2
    cy = stage[1] + mac.evaluate("() => whiteboard.renderer.viewH") / 2
    mac.mouse.move(cx - 30, cy)
    mac.mouse.down()
    mac.mouse.move(cx, cy, steps=6)
    mac.mouse.move(cx + 30, cy, steps=6)
    mac.mouse.up()
    ipad.wait_for_function("() => whiteboard.state.strokes.length === 1")
    target = visible(mac)

    ipad.bring_to_front()
    ipad.click("#status")
    row = ipad.locator(".panel-status .mac-row")
    go = row.locator('button:has-text("前往")')
    go.wait_for()
    go.click()
    ipad.wait_for_selector(".panel-status", state="detached")
    settled(ipad)
    assert_shows(ipad, target)
    sx, sy = ipad.evaluate(
        "() => { const s = whiteboard.state.strokes[0]; const p = s.p; const n = p.length / 3 | 0;"
        " return whiteboard.viewport.toScreen(p[(n >> 1) * 3], p[(n >> 1) * 3 + 1]); }"
    )
    assert abs(sx - ipad.evaluate("() => whiteboard.renderer.viewW") / 2) < 4
    assert abs(sy - ipad.evaluate("() => whiteboard.renderer.viewH") / 2) < 4


def test_the_mac_sees_which_page_the_ipad_is_on_and_jumps_there(browser, server):
    """文档板：iPad 看着第 4 页，Mac 的「连接其他设备」里 iPad 那一行写着「第 4 页」，
    点「前往」Mac 跳到第 4 页、看到和 iPad 一样的范围。Mac 打开白板库后，iPad 上 Mac 那一行
    改成「没有打开白板」，没有「前往」。"""
    mac = native_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", 6)
    mac.wait_for_selector(".import-dialog")
    mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    wait_doc(ipad, before)

    page_point(ipad, 3, 0.5)  # iPad 停在第 4 页中间
    mac.click("#status")
    row = mac.locator('.panel-connect .device-row:has-text("iPad")')
    row.locator('.device-place:has-text("第 4 页")').wait_for()
    target = visible(ipad)
    mac.bring_to_front()  # 用户点的是面前的窗口；后面的页面 Chromium 不跑动画帧
    row.locator('button:has-text("前往")').click()
    settled(mac)
    assert mac.evaluate("() => whiteboard.currentDocPage().index") == 3
    assert_shows(mac, target)

    mac.click('#topbar button[aria-label="白板库"]')
    mac.wait_for_selector(".gallery")
    ipad.bring_to_front()
    ipad.click("#status")
    mac_row = ipad.locator(".panel-status .mac-row")
    mac_row.locator('.device-place:has-text("没有打开白板")').wait_for()
    assert mac_row.locator("button").count() == 0


def test_go_from_the_library_settings_closes_the_library_and_jumps(browser, server):
    """用户 2026-12-17 截图：白板库「设置」里「连接其他设备」那一栏，iPad 写着「第 6 页」，点「前往」没反应。
    点了要关掉白板库，跳到 iPad 看的那一页。现在电脑上的浏览器里还有这一栏，Mac 应用里在连接面板上。"""
    mac = open_mac(browser, server.port)
    ipad = remote_ipad(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", 6)
    mac.wait_for_selector(".import-dialog")
    mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    wait_doc(ipad, before)
    page_point(ipad, 5, 0.5)  # iPad 停在第 6 页
    target = visible(ipad)

    mac.bring_to_front()
    open_gallery(mac)
    mac.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    row = mac.locator(f'{LIBRARY} .device-row:has-text("iPad")')
    row.locator('.device-place:has-text("第 6 页")').wait_for()
    row.locator('button:has-text("前往")').click()
    mac.wait_for_selector(LIBRARY, state="detached")
    settled(mac)
    assert mac.evaluate("() => whiteboard.currentDocPage().index") == 5
    assert_shows(mac, target)


def test_the_devices_line_up_with_the_row_below_them(browser, server):
    """Mac 面板里，设备那一行的图标和「前往」，左右和下面「添加设备」那一行对齐。"""
    mac = native_mac(browser, server.port)
    remote_ipad(browser, server.port)
    mac.click("#status")
    row = mac.locator('.panel-connect .device-row:has-text("iPad")')
    row.locator('button:has-text("前往")').wait_for()

    def box(where):
        return where.bounding_box()

    icon, go = box(row.locator(".device-icon")), box(row.locator('button:has-text("前往")'))
    add, mark = box(mac.locator(".connect-add span").first), box(mac.locator(".connect-add-mark"))
    assert abs(icon["x"] - add["x"]) < 1, (icon, add)
    assert abs(go["x"] + go["width"] - mark["x"] - mark["width"]) < 1, (go, mark)
