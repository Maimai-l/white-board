"""Mac 写不进磁盘：写的只在内存里，开着的设备都看得到提示，能存了提示自己收起（033 的 A8）。"""

from __future__ import annotations

import errno
import time

import pytest

from e2e.support import draw, open_mac, wait_online, wait_strokes
from e2e.test_chrome import remote_ipad
from inksync.storage import FileStorage

LINES = "() => [...document.querySelectorAll('#notices .notice')].map((n) => n.innerText.trim())"
FULL = "无法保存白板\n请清理 Mac 的磁盘空间"
BROKEN = "无法保存白板\n请检查存储目录所在的磁盘"


@pytest.fixture
def disk(monkeypatch):
    """白板文件写不写得进去：``disk["error"] = errno`` 之后每次写都是这个错，``None`` 是正常。"""
    state, real = {"error": None, "tries": 0}, FileStorage.write_file

    def write(self, *args, **kwargs):
        state["tries"] += 1
        if state["error"]:
            raise OSError(state["error"], "写不进去")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(FileStorage, "write_file", write)
    return state


def says(page, text):
    page.wait_for_function(f"(text) => ({LINES})().includes(text)", arg=text)


def tried_again(page, disk):
    """又存了一次，而且结果已经送到页面。"""
    before, deadline = disk["tries"], time.monotonic() + 20
    while disk["tries"] == before:
        assert time.monotonic() < deadline, "没有再存"
        page.evaluate("() => new Promise(requestAnimationFrame)")
    page.evaluate("() => fetch('/api/boards').then((r) => r.text())")  # 存完那一刻发的消息在这之前送到


def says_nothing(page):
    page.wait_for_function(f"() => !({LINES})().some((text) => text.includes('无法保存'))")


@pytest.fixture
def quick(server):
    """每 0.2 秒存一轮，不用等 3 秒。"""
    server.hub.core.autosave = 0.2
    return server


def test_every_device_says_so_until_the_strokes_are_saved(browser, quick, make_server, disk):
    server = quick
    mac, ipad = open_mac(browser, server.port), remote_ipad(browser, server.port)
    disk["error"] = errno.ENOSPC
    draw(ipad, [(300, 300), (420, 360), (520, 300)])
    wait_strokes(mac, 1)
    says(mac, FULL)
    says(ipad, FULL)

    # 刷新过的、后来才打开的也看得到
    ipad.reload()
    wait_online(ipad)
    says(ipad, FULL)
    late = open_mac(browser, server.port)
    says(late, FULL)

    disk["error"] = None
    for page in (mac, ipad, late):
        says_nothing(page)
    server.stop()
    again = make_server(port=server.port)
    wait_strokes(open_mac(browser, again.port), 1)


def test_a_message_that_was_closed_does_not_come_back(browser, quick, disk):
    """每一轮自动保存都会再失败一次：点掉的提示不能过几秒又出来。存上之后又出问题才再说。"""
    mac = open_mac(browser, quick.port)
    disk["error"] = errno.EIO
    draw(mac, [(300, 300), (420, 360)], "mouse")
    says(mac, BROKEN)
    mac.click("#notices .notice")
    says_nothing(mac)
    tried_again(mac, disk)
    draw(mac, [(300, 400), (420, 460)], "mouse")
    tried_again(mac, disk)
    assert not [text for text in mac.evaluate(LINES) if "无法保存" in text]

    disk["error"] = None
    tried_again(mac, disk)
    disk["error"] = errno.EIO
    draw(mac, [(300, 500), (420, 560)], "mouse")
    says(mac, BROKEN)
