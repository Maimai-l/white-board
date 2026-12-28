"""配对时 Mac 上看到的：连接面板里的配对码，iPad 请求配对时自己打开，设置里的已配对设备。

iPad 那一头用请求代替：输配对码换密钥，和 App 发的一样。设计稿见 docs/backlog/032 的「配对」。
"""

from __future__ import annotations

import re
import threading

import pytest

from e2e.support import LIBRARY, native_window, open_gallery
from e2e.test_mac_panels import QUIET
from e2e.ui_check import still

PAD = "ABCDEF01-0000-4000-8000-00000000000"


@pytest.fixture
def mac(browser, server):
    page = native_window(browser, server.port)
    page.port = server.port
    return page


def post(mac, path, body):
    return mac.request.post(f"http://127.0.0.1:{mac.port}/api/pair{path}", data=body)


def code_on(mac):
    mac.wait_for_function("() => /\\d{3} \\d{3}/.test(document.querySelector('.pair-digits')?.textContent)")
    return mac.locator(".pair-digits").inner_text()


def pair(mac, code, number=1, name="iPad"):
    return post(mac, "", {"device": f"{PAD}{number}", "code": code, "name": name, "protocol": 1})


def ask(mac, name="iPad"):
    """iPad 上点了「配对」。请求要等 Mac 的页面打开面板才回来，所以另起一个线程发。"""
    import json
    import urllib.request

    got = {}

    def send():
        request = urllib.request.Request(
            f"http://127.0.0.1:{mac.port}/api/pair/ask",
            data=json.dumps({"name": name}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as answer:
            got.update(json.load(answer))

    thread = threading.Thread(target=send)
    thread.start()
    return thread, got


def open_settings_page(mac):
    open_gallery(mac)
    mac.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    mac.wait_for_selector(".pair-links")


def names(mac):
    return mac.locator(".pair-list .device-name").all_inner_texts()


def test_the_code_on_the_panel_pairs_an_ipad_once(mac):
    mac.click("#status")
    code = code_on(mac)
    src = mac.get_attribute(".connect-qr", "src")
    assert "%23pair%3D" in src and code.replace(" ", "") not in src
    assert "pair" not in mac.locator(".panel-connect .addr").inner_text()
    assert pair(mac, code).ok
    mac.wait_for_selector('.notice:has-text("已与 iPad 配对")')
    mac.wait_for_selector('.panel-connect .device-row:has-text("正在同步")')
    assert mac.locator(".pair-digits").count() == 0
    assert pair(mac, code, 2).status == 403  # 用过就作废


def test_the_code_can_be_scanned_in_dark_appearance(mac):
    """二维码的图没有底色：深色的面板上要自己垫白，黑码叠在深灰上相机认不出来。"""
    import io

    from PIL import Image

    mac.emulate_media(color_scheme="dark")
    mac.click("#status")
    code_on(mac)
    mac.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    still(mac)
    where = mac.evaluate("""() => {
      const { x, y, width, height } = document.querySelector('.connect-qr').getBoundingClientRect();
      return { x, y, width, height };
    }""")
    shot = Image.open(io.BytesIO(mac.screenshot(clip=where))).convert("L")
    darkest, lightest = shot.getextrema()
    assert darkest < 30 and lightest > 240


def test_closing_the_panel_ends_the_code_and_opening_it_gives_a_new_one(mac):
    mac.click("#status")
    first = code_on(mac)
    with mac.expect_response(lambda r: "/api/pair/code/" in r.url):
        mac.keyboard.press("Escape")
    assert pair(mac, first).status == 403
    mac.wait_for_selector(".panel", state="detached")
    mac.click("#status")
    assert code_on(mac) != first


def test_five_wrong_codes_bring_a_new_one(mac):
    mac.click("#status")
    code = code_on(mac)
    wrong = "111111" if code != "111 111" else "222222"
    for _ in range(5):
        assert pair(mac, wrong).status == 403
    mac.wait_for_function(
        "(old) => { const now = document.querySelector('.pair-digits')?.textContent; return now && now !== old; }",
        arg=code,
    )
    assert pair(mac, code_on(mac)).ok


def test_an_ipad_that_asks_opens_the_panel(mac):
    thread, got = ask(mac, "小明的 iPad")
    mac.wait_for_selector('.panel-connect .group-title:has-text("小明的 iPad 请求配对")')
    code = code_on(mac)
    thread.join()
    assert pair(mac, code, name="小明的 iPad").ok
    assert got["shown"] is True and got["protocol"] == 1


def test_an_ipad_that_asks_opens_the_panel_over_the_library(mac):
    open_gallery(mac)
    thread, got = ask(mac)
    code_on(mac)
    thread.join()
    mac.wait_for_function(QUIET)
    spot = mac.locator(".pair-digits").bounding_box()
    seen = "([x, y]) => !!document.elementFromPoint(x, y).closest('.panel-connect')"
    assert mac.evaluate(seen, [spot["x"] + 20, spot["y"] + 10])
    assert got["shown"] is True


def test_in_full_screen_an_ipad_that_asks_only_lights_the_button(mac):
    mac.evaluate("() => { document.documentElement.dataset.window = 'full'; }")
    thread, got = ask(mac)
    mac.wait_for_selector("#status[data-asked]")
    thread.join()
    assert mac.locator(".panel").count() == 0 and got["shown"] is False
    mac.click("#status")
    mac.wait_for_selector('.panel-connect .group-title:has-text("iPad 请求配对")')
    code_on(mac)
    assert mac.locator("#status[data-asked]").count() == 0


def test_the_paired_message_can_undo_the_pairing(mac):
    mac.click("#status")
    key = pair(mac, code_on(mac)).json()["key"]
    mac.click('.notice:has-text("已与 iPad 配对") button:has-text("移除")')
    mac.keyboard.press("Escape")
    open_settings_page(mac)
    mac.wait_for_function("() => !document.querySelector('.pair-list .device-row')")
    left = mac.request.post(
        f"http://127.0.0.1:{mac.port}/api/pair/leave", headers={"Authorization": f"Whiteboard {PAD}1.{key}"}
    )
    assert left.status in (401, 403)


def test_paired_devices_are_listed_renamed_and_removed_in_settings(mac):
    open_settings_page(mac)
    for number in (1, 2):
        mac.click('.pair-links button:has-text("添加设备…")')
        assert pair(mac, code_on(mac), number).ok
        mac.wait_for_function("(n) => document.querySelectorAll('.pair-list .device-row').length === n", arg=number)
        mac.keyboard.press("Escape")
    assert names(mac) == ["iPad", "iPad 2"]
    assert mac.locator(".pair-list .device-place").first.inner_text() == "尚未同步"

    mac.locator(".pair-more").first.click()
    mac.click('.menu-item:has-text("重命名")')
    mac.keyboard.type("客厅的 iPad")
    mac.keyboard.press("Enter")
    mac.wait_for_function("() => document.querySelector('.pair-list .device-name')?.textContent === '客厅的 iPad'")

    mac.locator(".pair-more").first.click()
    mac.click('.menu-item:has-text("移除…")')
    text = re.sub(r"\s+", " ", mac.locator(".dialog").inner_text())
    assert text.startswith("移除 客厅的 iPad 移除后不再同步 两端的白板均会保留")
    mac.click('.dialog button:has-text("取消")')
    assert names(mac) == ["客厅的 iPad", "iPad 2"]
    mac.locator(".pair-more").first.click()
    mac.click('.menu-item:has-text("移除…")')
    mac.click('.dialog button:has-text("移除")')
    mac.wait_for_function("() => document.querySelectorAll('.pair-list .device-row').length === 1")
    assert names(mac) == ["iPad 2"]
