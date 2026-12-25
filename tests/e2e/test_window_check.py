"""打包后开真窗口的那次检查（whiteboard/windowcheck.py）查得出 1.3.3 的问题：Mac 窗口当自己是浏览器。

CI 的 macOS 机器上看的是真窗口；这里把同一段检查接到浏览器页面上，确认该绿的绿、该红的红。
"""

from __future__ import annotations

from e2e.support import new_page, wait_online
from e2e.test_library_settings import native_mac
from whiteboard import page as page_module
from whiteboard import windowcheck


class Window:
    def __init__(self, page):
        self.evaluate_js = page.evaluate


def look(browser_page):
    page, taken = page_module.Page(), []
    page.window = Window(browser_page)
    return windowcheck.look(page, taken.append), taken


def test_a_window_that_knows_it_is_the_mac_app_passes(browser, server):
    result, taken = look(native_mac(browser, server.port))
    assert result["ok"], result["problems"]
    assert result["seen"]["folder"] and result["seen"]["code"] > 0
    assert taken == ["board", "settings"]


def test_a_window_that_takes_itself_for_a_browser_is_caught(browser, server, monkeypatch):
    monkeypatch.setattr(page_module, "LIMIT", 1.5)
    page = new_page(browser, viewport=(1200, 800))
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(page)
    result, _ = look(page)
    assert not result["ok"]
    assert "顶栏没有「连接其他设备」" in result["problems"]
    assert any(problem.startswith("设置里缺少其中的内容") for problem in result["problems"])
