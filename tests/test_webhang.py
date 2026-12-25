"""Mac 窗口里的页面卡死时退回上一版界面（whiteboard/webhang.py）。

真的 WKWebView 在测试 Mac 上看过；这里用一个假窗口，看什么算卡死、什么不算。
"""

from __future__ import annotations

import threading

import pytest

from e2e.support import start_server
from web_bundle import install, make
from whiteboard import app, webhang


class View:
    """假的窗口。``hangs`` 时问了不回答，``busy`` 时应用自己的主线程也没空。"""

    def __init__(self, hangs=False, busy=False):
        self.hangs, self.busy, self.ended, self.asked = hangs, busy, 0, threading.Event()

    def on_main(self, action):
        if not self.busy:
            action()

    def ask(self, answered):
        self.asked.set()
        if not self.hangs:
            answered()

    def end(self):
        self.ended += 1
        self.hangs = False


class Ticks:
    """代替窗口关掉的那个事件：不真的等，``limit`` 次以后就当窗口关了。"""

    def __init__(self, limit):
        self.count, self.limit = 0, limit

    def wait(self, _seconds):
        self.count += 1
        return self.count > self.limit


def seen_as_hung(view, ticks=100, unopened=lambda: 7):
    told = []

    def hung(patch, seconds):
        told.append((patch, seconds))
        ticks_left.limit = 0

    ticks_left = Ticks(ticks)
    webhang.watch(view, unopened, hung, ticks_left)
    return told


def test_a_window_that_stays_silent_is_hung():
    assert seen_as_hung(View(hangs=True)) == [(7, webhang.STUCK)]
    assert seen_as_hung(View(hangs=True), ticks=webhang.STUCK - 1) == []


def test_what_is_not_a_hang(monkeypatch):
    assert seen_as_hung(View()) == []  # 一直有回答，只是还没起来：由网页里的看守管
    assert seen_as_hung(View(hangs=True, busy=True)) == []  # 应用自己没空
    clock = iter(range(0, 10**9, 60))  # 每等一秒，钟走了一分钟：电脑睡着了
    monkeypatch.setattr(webhang.time, "time", lambda: next(clock))
    assert seen_as_hung(View(hangs=True)) == []


def test_it_stops_looking_once_the_interface_is_open():
    left = iter([7, 7, 7])
    assert seen_as_hung(View(hangs=True), unopened=lambda: next(left, None)) == []


def test_only_a_hung_page_is_ended(monkeypatch):
    monkeypatch.setattr(webhang, "PATIENCE", 0.01)
    good, bad = View(), View(hangs=True)
    webhang.free(good)
    webhang.free(bad)
    webhang.free(None)
    assert (good.ended, bad.ended) == (0, 1)


@pytest.fixture
def window(tmp_path, monkeypatch):
    """真的服务端，假的窗口；``loaded`` 是窗口重新载入过。"""
    monkeypatch.setattr(webhang, "STEP", 0.01)
    monkeypatch.setattr(webhang, "STUCK", 0.05)
    monkeypatch.setattr(webhang, "PATIENCE", 0.01)
    server = start_server(tmp_path)
    api = app.NativeApi(server.config, server)
    api.view, api.loaded = View(), threading.Event()
    api.window = api._page.window = type("Window", (), {"load_url": lambda _self, _url: api.loaded.set()})()
    monkeypatch.setattr(webhang, "view_of", lambda _window: api.view)
    server.on_interface = api._interface_switched
    yield api
    api._close()
    api.server.stop()


def test_a_hung_window_goes_back_and_loads_again(window, tmp_path):
    """装上一份会卡死的：退回去，先结束卡死的网页进程，窗口再重新载入。"""
    window.view.hangs = True
    install(window.server, make(tmp_path / "one", 1))
    assert window.loaded.wait(20)
    assert window.view.ended == 1 and not window.server.can_restore_interface


def test_the_menu_frees_a_hung_window_too(window, tmp_path, monkeypatch):
    monkeypatch.setattr(webhang, "STUCK", 10**9)
    window.view.hangs = True
    install(window.server, make(tmp_path / "one", 1))
    window._menu_restore()
    assert window.loaded.wait(20)
    assert window.view.ended == 1


def test_nothing_is_watched_without_a_bundle(window):
    window._watch_interface()
    assert not window.view.asked.is_set()
    assert not [thread for thread in threading.enumerate() if thread.name == "watch-interface"]


def test_the_window_is_still_watched_after_changing_the_folder(window, tmp_path, monkeypatch):
    """新界面还没打开过就换了存储目录：换上来的服务端也要接着看。"""
    monkeypatch.setattr(webhang, "STUCK", 10**9)
    window.view.hangs = True
    install(window.server, make(tmp_path / "one", 1))
    before = window.server
    assert window._change_data_dir(str(tmp_path / "moved"))
    assert window.server is not before and window.server.unopened_interface == 1
    window.loaded.clear()
    monkeypatch.setattr(webhang, "STUCK", 0.05)
    assert window.loaded.wait(20)
    assert not window.server.can_restore_interface
