"""换界面的浏览器测试共用的（test_web_bundle.py、test_web_patches.py）。

要等看守、等停笔数秒的情况很多，时间都是干等，所以同时做（``together``）：每种情况一个生成器，各用各的服务端和页面，要等的
地方 ``yield`` 条件。失败时写明是哪一种。
"""

from __future__ import annotations

import threading
import time
import traceback
from types import SimpleNamespace

import inksync.server as inksync_server
import pytest

from e2e.support import new_page, start_server, wait_online, wait_strokes
from release_site import Site
from web_bundle import APP, install, make, swap, titled
from whiteboard import webpatch, webwatch
from whiteboard.server import WATCH_KEY, WEB_KEY

LINE = [(400, 300), (460, 340), (520, 300)]
# 一打开就报错的界面
THROWS = {APP: swap("async function start() {", 'async function start() {\n  throw new Error("坏的补丁");')}


def titled_and(title, edits):
    return {**titled(title), **edits}


def until(page, check, timeout=30.0):
    """等 ``check()`` 成立。页面的请求由同一个线程放行，所以边等边让 Playwright 处理它们。"""
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "没有等到"
        page.wait_for_timeout(50)


def wait_title(page, title, timeout=30_000):
    page.wait_for_function("(title) => document.title === title", arg=title, timeout=timeout)


def ready(page, title, strokes):
    """这一份界面真的能用：连着，笔迹一笔不少。"""
    wait_title(page, title)
    wait_online(page, timeout=15_000)
    wait_strokes(page, strokes, timeout=15_000)


class Beats:
    """看守报来的每一次。"""

    def __init__(self, server):
        watch = server.app[WATCH_KEY]
        self.all, heard = [], watch.heard

        async def listen(report):
            self.all.append(report)
            return await heard(report)

        watch.heard = listen

    def links(self, kind):
        return sum(beat["page"]["link"] == kind for beat in self.all)


def window_url(server):
    """Mac 应用自己的窗口打开的地址。"""
    return f"http://127.0.0.1:{server.port}/?role=mac&window=inset"


def used_before(page):
    """这台设备以前打开过白板。"""
    page.add_init_script(
        "localStorage.getItem('whiteboard.opened') || localStorage.setItem('whiteboard.opened', '以前的')"
    )
    return page


@pytest.fixture
def quick(monkeypatch):
    """少等一会儿：平时的 10 秒、30 秒太久。"""
    monkeypatch.setattr(webwatch, "IDLE", 3)
    monkeypatch.setattr(webwatch, "STUCK", 4)


def patch(server):
    """服务端现在用的是第几个补丁，出厂的是 None。"""
    current = server.app[WEB_KEY].current
    return current and current.patch


@pytest.fixture
def together(browser, tmp_path, monkeypatch, make_gate, web_key):
    """``together({名字: 情况})``：同时做，都做完再说哪几种不对。

    情况是一个生成器函数 ``情况(case)``。``case.install(改动)`` 装一份界面包，``case.page()`` 开一个页面，``case.beats`` 是看守
    报来的。``case.fetch()`` 让应用去 ``case.site``（假的 Release）取补丁。"""
    started, builds, closing = [], {}, []
    # 构建号在进程里只有一份：一个服务端换了界面，别的服务端也会跟着报。让每个服务端报自己的，和各开各的应用一样
    monkeypatch.setattr(inksync_server, "build_id", lambda: builds[threading.get_ident()].build)

    def start(name, scenario):
        folder = tmp_path / str(len(started))
        folder.mkdir()
        server = start_server(folder)
        started.append(server)

        async def thread():
            return threading.get_ident()

        builds[server.run_coroutine(thread()).result(10)] = server.app[WEB_KEY]
        case = SimpleNamespace(name=name, server=server, pages=[], beats=Beats(server), window=window_url(server))
        case.device = f"http://127.0.0.1:{server.port}/?role=ipad"

        def page(**options):
            case.pages.append(new_page(browser, **options))
            return case.pages[-1]

        case.page = page
        case.gate = lambda: make_gate(server.port)
        case.install = lambda edits: install(server, make(folder / "bundle", 1, edits))
        case.site = Site()
        closing.append(case.site.close)

        def fetch():
            patches = webpatch.Patches(lambda: server, lambda: True, case.site.url, first=0.0, every=0.2)
            closing.append(patches.stop)
            patches.start()

        case.fetch = fetch
        case.steps, case.met, case.deadline = scenario(case), lambda: True, 0.0
        return case

    def advance(case):
        """往下走一步；做完了返回 True。"""
        if not case.met():
            if time.monotonic() > case.deadline:
                case.steps.throw(AssertionError("没有等到"))
            return False
        try:
            case.met = next(case.steps)
        except StopIteration:
            return True
        case.deadline = time.monotonic() + 30
        return False

    def run(scenarios, at_once):
        waiting, running, wrong = list(scenarios.items()), [], []
        idle = browser.new_page()  # 路由和看守的请求都由这个线程放行：等的时候也要让 Playwright 处理它们
        while waiting or running:
            while waiting and len(running) < at_once:
                running.append(start(*waiting.pop(0)))
            for case in list(running):
                try:
                    if not advance(case):
                        continue
                    for page in case.pages:
                        page.context.close()
                except Exception:  # noqa: BLE001 - 记下来，别的接着做；页面留着截图
                    wrong.append(f"【{case.name}】\n{traceback.format_exc()}")
                running.remove(case)
            idle.wait_for_timeout(20)
        assert not wrong, "\n".join([f"{len(wrong)} 种不对", *wrong])

    yield run
    for close in closing:
        close()
    for server in started:
        server.stop()


class Window:
    """Mac 应用的窗口：重新载入就是让那个页面重新打开。"""

    def __init__(self, page):
        self.page, self.urls = page, []

    def load_url(self, url):
        self.urls.append(url)

    def follow(self):
        until(self.page, lambda: self.urls)
        self.page.goto(self.urls.pop())
