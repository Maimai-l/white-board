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
    """假的窗口。``hangs`` 时问了不回答，``busy`` 时应用自己的主线程也没空；``ends`` 是结束网页进程做不做得成。"""

    def __init__(self, hangs=False, busy=False, ends=True, cured=True):
        self.hangs, self.busy, self.ends, self.cured = hangs, busy, ends, cured
        self.ended, self.asked, self.told, self.queue = 0, threading.Event(), [], []

    def on_main(self, action):
        self.queue.append(action)
        if not self.busy:
            self.free()

    def free(self):
        self.busy = False
        while self.queue:
            self.queue.pop(0)()

    def ask(self, answered):
        self.asked.set()
        self.on_main(lambda: None if self.hangs else answered())

    def end(self):
        self.ended += 1
        self.hangs = self.hangs and not (self.ends and self.cured)
        return self.ends

    def tell(self, *words):
        self.told.append(words)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(webhang, "STEP", 0.01)
    monkeypatch.setattr(webhang, "STUCK", 0.05)
    monkeypatch.setattr(webhang, "PATIENCE", 0.03)


def seen_as_hung(view, looks=200):
    """看着它，问过 ``looks`` 次「打开了没有」以后当成打开了。"""
    told, asked = [], []

    def unopened():
        asked.append(1)
        return 7 if len(asked) < looks and not told else None

    webhang.watch(view, unopened, lambda patch, seconds: told.append(patch), threading.Event())
    return told


def test_a_window_that_stays_silent_is_hung(fast):
    assert seen_as_hung(View(hangs=True)) == [7]
    assert seen_as_hung(View(hangs=True), looks=4) == []


def asleep(monkeypatch):
    clock = iter(range(0, 10**9, 60))  # 每等一步，钟走了一分钟：电脑睡着了
    monkeypatch.setattr(webhang.time, "time", lambda: next(clock))


def test_what_is_not_a_hang(fast, monkeypatch):
    assert seen_as_hung(View()) == []  # 一直有回答，只是还没起来：由网页里的看守管
    assert seen_as_hung(View(hangs=True, busy=True)) == []  # 应用自己没空
    asleep(monkeypatch)
    assert seen_as_hung(View(hangs=True)) == []


def reloaded(view, always=True):
    loads = []
    webhang.reload(view, lambda: loads.append(1), always)
    return len(loads)


def test_only_a_hung_page_is_ended(fast):
    good, bad = View(), View(hangs=True)
    assert [reloaded(good), reloaded(bad), reloaded(None)] == [1, 1, 1]
    assert (good.ended, bad.ended) == (0, 1) and not bad.told
    # 别的设备上打不开而退回：好的窗口自己会换，只管卡死的
    assert [reloaded(View(), always=False), reloaded(View(hangs=True), always=False)] == [0, 1]


def test_an_app_that_is_busy_does_not_lose_its_page(fast):
    """点「恢复上一版界面」时应用自己正忙（菜单还开着）：等它有空，不能把好好的网页进程结束掉。"""
    view, loads = View(busy=True), []
    work = threading.Thread(target=webhang.reload, args=(view, lambda: loads.append(1), True), daemon=True)
    work.start()
    work.join(webhang.PATIENCE * 20)
    assert not view.ended and not loads
    view.free()
    work.join(20)
    assert not view.ended and loads == [1]


@pytest.mark.parametrize(
    "view", [View(hangs=True, ends=False), View(hangs=True, cured=False)], ids=["结束不了", "还是卡"]
)
def test_a_window_that_cannot_be_saved_says_what_to_do(fast, view):
    """没有那个非公开的方法了，或者重新载入了还是没有反应：请用户重新打开应用。"""
    assert reloaded(view) == 1
    assert view.told == [("白板没有响应", "退出后重新打开白板")]


@pytest.fixture
def window(tmp_path, monkeypatch, fast, web_key):
    """真的服务端，假的窗口；``loaded`` 是窗口重新载入过。"""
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


def test_the_window_is_still_watched_after_changing_the_folder(window, tmp_path):
    """新界面还没打开过就换了存储目录：换上来的服务端也要接着看。"""
    window.view.hangs = window.view.busy = True  # 应用正忙，还不算卡死
    install(window.server, make(tmp_path / "one", 1))
    before = window.server
    assert window._change_data_dir(str(tmp_path / "moved"))
    assert window.server is not before and window.server.unopened_interface == 1
    window.loaded.clear()
    window.view.free()
    assert window.loaded.wait(20)
    assert not window.server.can_restore_interface
