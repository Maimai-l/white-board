"""Mac 菜单栏（whiteboard/appmenu.py）：中文、应用菜单里的检查更新、关于用系统的关于窗口。

菜单本身由 pywebview 在 Mac 上建，只能在真机上看（发版检查表）。这里测的是不依赖 AppKit 的部分。
"""

from __future__ import annotations

import sys
import types

from whiteboard import app, appmenu, resources
from whiteboard.config import Config

# pywebview 6.2 的 webview/localization.py 里 macOS 菜单用到的键：每一个都要有中文
COCOA_KEYS = {
    "cocoa.menu.about",
    "cocoa.menu.services",
    "cocoa.menu.view",
    "cocoa.menu.edit",
    "cocoa.menu.hide",
    "cocoa.menu.hideOthers",
    "cocoa.menu.showAll",
    "cocoa.menu.quit",
    "cocoa.menu.fullscreen",
    "cocoa.menu.cut",
    "cocoa.menu.copy",
    "cocoa.menu.paste",
    "cocoa.menu.selectAll",
}


def test_every_menu_string_is_chinese():
    assert COCOA_KEYS <= set(appmenu.LOCALIZATION)
    for key, text in appmenu.LOCALIZATION.items():
        assert text and not text.isascii(), key


def test_the_app_name_follows_without_a_space():
    """pywebview 拼出来的是「关于 白板」；中文应用名前面不留空格，拉丁字母的应用名照旧。"""
    assert appmenu.tidy_title("关于 白板") == "关于白板"
    assert appmenu.tidy_title("隐藏 白板") == "隐藏白板"
    assert appmenu.tidy_title("退出 白板") == "退出白板"
    assert appmenu.tidy_title("隐藏其他") == "隐藏其他"
    assert appmenu.tidy_title("关于 Python", "Python") == "关于 Python"


class FakeWindow:
    def __init__(self):
        self.scripts = []

    def evaluate_js(self, script):
        self.scripts.append(script)


def test_check_for_updates_in_the_app_menu(tmp_path, monkeypatch):
    """应用菜单里的检查更新：交给 Sparkle 时窗口里不说话（Sparkle 有自己的窗口）；
    从源码运行或者没有 Sparkle 时，窗口里提示一句。"""
    api = app.NativeApi(Config(tmp_path / "config.json"), server=None)
    api.window = FakeWindow()

    api._menu_check_update()
    assert api.window.scripts == ['whiteboard.ui.message("源码运行时用 git pull 更新")']

    monkeypatch.setattr(resources, "is_frozen", lambda: True)
    api.window.scripts.clear()
    api._menu_check_update()
    assert api.window.scripts == ['whiteboard.ui.message("这个版本不支持自动更新")']

    monkeypatch.setattr(api.sparkle, "check_now", lambda: True)
    api.window.scripts.clear()
    api._menu_check_update()
    assert api.window.scripts == []


class FakeItem:
    """pywebview 的 Menu、MenuAction（Linux 上没有装）。"""

    def __init__(self, title, content):
        self.title = title
        self.items = self.function = content


def test_the_help_menu(monkeypatch):
    """「帮助」菜单：提交反馈…、拷贝最近的日志，一条分隔线，恢复上一版界面，各做各的。"""
    fake = types.ModuleType("webview.menu")
    fake.Menu = fake.MenuAction = FakeItem
    fake.MenuSeparator = lambda: FakeItem("—", lambda: done.append("—"))
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    monkeypatch.setitem(sys.modules, "webview.menu", fake)
    done = []
    menus = appmenu.build_menu(
        *[lambda name=name: done.append(name) for name in ("update", "feedback", "log", "restore")]
    )
    items = {menu.title: [(item.title, item.function) for item in menu.items] for menu in menus}
    assert [title for title, _ in items["帮助"]] == ["提交反馈…", "拷贝最近的日志", "—", "恢复上一版界面"]
    for _title, run in items["帮助"]:
        run()
    assert done == ["feedback", "log", "—", "restore"]


class ReadyPage(FakeWindow):
    """准备好了的页面：``ask`` 问一次就有回答。"""

    def __init__(self):
        super().__init__()
        self.shown = 0

    def show(self):
        self.shown += 1

    def evaluate_js(self, script):
        super().evaluate_js(script)
        return {"value": None}


def test_feedback_in_the_help_menu_opens_the_dialog(tmp_path):
    """窗口收在程序坞里时先放出来。"""
    api = app.NativeApi(Config(tmp_path / "config.json"), server=None)
    api.window = api._page.window = ReadyPage()
    api._menu_feedback()
    assert api.window.shown == 1
    (script,) = api.window.scripts
    assert "app.openFeedback()" in script


def test_copying_the_log_puts_the_whole_text_on_the_clipboard(tmp_path, monkeypatch):
    """和别的设备向 Mac 要的是同一份；拷贝好了、拷贝不了，窗口里都说一句。"""
    from e2e.support import start_server

    server = start_server(tmp_path)
    copied = []
    monkeypatch.setattr(app.pasteboard, "write", lambda text: copied.append(text) or True)
    api = app.NativeApi(server.config, server)
    api.window = api._page.window = ReadyPage()
    try:
        api._menu_copy_log()
    finally:
        server.stop()
    (text,) = copied
    assert text.startswith("版本：") and "\n白板：" in text
    assert "app.sayCopied(true)" in api.window.scripts[-1]
    api._menu_copy_log()  # 服务端停了
    assert len(copied) == 1 and "app.sayCopied(false)" in api.window.scripts[-1]


def test_about_shows_the_whole_version_and_two_links():
    """系统关于窗口：「版本 1.3.0 (alpha.…)」，下面是更新日志和日志文件两个链接。"""
    about = appmenu.about_options(
        "1.3.0-alpha.20261121.150435", "1.3.0-alpha.20261121.150435", "https://r", "/L/白板.log"
    )
    assert about["ApplicationName"] == "白板"
    assert about["ApplicationVersion"] == "1.3.0"
    assert about["Version"] == "alpha.20261121.150435"
    assert about["links"] == [("更新日志", "https://r"), ("日志文件", "file:///L/白板.log")]


def test_about_shows_the_build_for_a_release_or_a_source_run():
    assert appmenu.about_options("1.3.0", "1.3.0", "u", "/l")["Version"] == ""
    assert appmenu.about_options("1.3.0", "dev@abc1234", "u", "/l")["Version"] == "dev@abc1234"


def test_menu_methods_are_not_exposed_to_the_page():
    """pywebview 把 js_api 上不以下划线开头的方法暴露给网页；菜单用的不该在里面。"""
    exposed = {name for name in dir(app.NativeApi) if not name.startswith("_")}
    assert not {name for name in exposed if "menu" in name}
    assert not hasattr(app.NativeApi, "_menu_about")
