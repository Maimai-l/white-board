"""白板库左下角的设置（docs/backlog/013-app-settings.md）。

用户反馈：在白板库里检查连接、改设置还得先打开一块白板，再点白板设置，很奇怪。现在边栏
最下面有设置，右边是完整的设置；编辑界面的白板设置面板照旧能随手改，底部的所有设置…进到这里。
局域网里任何设备的浏览器都能打开白板，界面上管所有设备的地方叫其他设备，不叫 iPad。
"""

from __future__ import annotations

from e2e.support import (
    LIBRARY,
    IPAD_UA,
    NO_PERMISSIONS,
    native_window,
    gone,
    new_page,
    open_gallery,
    open_mac,
    open_touch,
    wait_online,
)


SECTION_TITLES = "() => [...document.querySelectorAll('.lib-settings .settings-title')].map((h) => h.textContent)"


def native_mac(browser, port):
    return native_window(browser, port, remote_permissions=NO_PERMISSIONS)


def test_the_library_has_settings_at_the_bottom_left(browser, server):
    mac = native_mac(browser, server.port)
    open_gallery(mac)
    rows = mac.locator(f"{LIBRARY} .lib-side .lib-nav .lib-nav-label").all_inner_texts()
    assert rows[-2:] == ["回收站", "设置"]
    mac.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    mac.wait_for_selector(f"{LIBRARY} .lib-settings")
    assert mac.locator(f"{LIBRARY} .lib-title").inner_text() == "设置"
    assert mac.evaluate(SECTION_TITLES) == ["已配对设备", "浏览器访问权限", "存储位置", "反馈"]
    # 二维码、地址从这一页就能打开，不用先打开一块白板
    mac.click('.lib-settings button:has-text("添加设备…")')
    mac.wait_for_function("() => document.querySelector('.panel-connect .connect-qr')?.naturalWidth > 0")
    assert mac.locator(".panel-connect .addr").inner_text().startswith("127.0.0.1:")
    mac.keyboard.press("Escape")
    gone(mac, ".panel")
    # 权限开关在这里也能改，改的就是本地进程里那一份
    mac.click('.lib-settings .perm-row:has-text("导出白板")')
    mac.wait_for_function("() => __asked.set_remote_permission?.some(([name, on]) => name === 'export' && on)")


def test_board_settings_keep_their_switches_and_lead_to_all_settings(browser, server):
    """白板设置面板像控制中心：总设置里有了，面板里也照样能改；所有设置…直接停在设置那一页。"""
    mac = native_mac(browser, server.port)
    mac.click('#topbar button[aria-label="白板设置"]')
    mac.wait_for_selector(".panel-settings .group-title")
    titles = mac.evaluate(
        "() => [...document.querySelectorAll('.panel-settings .group-title')].map((h) => h.textContent)"
    )
    assert titles == ["背景", "这台 Mac", "浏览器访问权限", "存储位置"]
    mac.click('.panel-settings button:has-text("所有设置…")')
    mac.wait_for_selector(f"{LIBRARY} .lib-settings")
    gone(mac, ".panel")
    current = mac.locator(f"{LIBRARY} .lib-nav.current .lib-nav-label").inner_text()
    assert current == "设置"


def test_the_mac_calls_every_device_another_device(browser, server):
    mac = native_mac(browser, server.port)
    assert mac.locator('#topbar button[aria-label="连接其他设备"]').count() == 1
    mac.click("#status")
    mac.wait_for_selector(".panel-connect")
    assert mac.locator(".panel-connect .group-title").inner_text() == "连接其他设备"
    text = mac.locator(".panel-connect").inner_text()
    assert "iPad 可以" not in text and "连接 iPad" not in text


def test_a_tablet_sees_its_connection_in_library_settings(browser, server):
    tablet = open_touch(browser, server.port)
    open_gallery(tablet)
    tablet.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    tablet.wait_for_selector(f"{LIBRARY} .lib-settings")
    assert tablet.evaluate(SECTION_TITLES) == ["连接"]
    assert tablet.locator(".lib-settings .panel-title").inner_text() == "已连接"
    assert tablet.locator(".lib-settings .panel-row-text").inner_text().endswith(f":{server.port}")


def test_the_ipad_shell_can_switch_macs_from_library_settings(browser, server):
    ipad = new_page(browser, user_agent=IPAD_UA, touch=True)
    ipad.add_init_script("window.webkit = { messageHandlers: { whiteboard: { postMessage() {} } } };")
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    open_gallery(ipad)
    ipad.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    ipad.wait_for_selector('.lib-settings button:has-text("换一台 Mac")')


INSETS = """() => {
  const card = document.querySelector('.lib-settings .settings-card').getBoundingClientRect();
  const parts = document.querySelectorAll('.lib-settings .device-list :is(.group-title, .device-icon svg, .device-go)');
  return [...parts].map((node) => {
    const text = document.createRange();
    text.selectNodeContents(node);
    const r = (node.matches('.group-title') ? text : node).getBoundingClientRect(); // 标题占满一行，量字
    return [node.textContent || node.tagName, r.left - card.left, card.right - r.right];
  });
}"""


def test_other_devices_keep_their_distance_from_the_edge_of_the_card(browser, server):
    """用户 2026-12-25 截图：「其他设备」的标题和图标贴着卡片左边，「前往」压在右边框上。电脑上的浏览器里就是这一版。"""
    page = open_mac(browser, server.port)
    tablet = open_touch(browser, server.port, picker=True)
    open_gallery(page)
    page.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    page.wait_for_selector(".lib-settings .device-go")
    close = [part for part in page.evaluate(INSETS) if part[1] < 10 or part[2] < 10]
    assert not close, close
    tablet.close()
