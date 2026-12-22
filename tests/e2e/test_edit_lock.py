"""编辑锁：正在改字的设备断线了，别的设备最多等 10 秒就能改（docs/backlog/029-test-audit-1218.md 第 7 项，
规定在 docs/backlog/023-text-editing.md）。

断线有两种。页面关掉、刷新时连接正常断开，Mac 马上知道。Wi-Fi 断了、设备睡着了时连接不会断开，只是再也
没有消息：这里在一台设备和 Mac 之间放一个转发程序，让它停止转发但不断开，就是这种情况。
"""

from __future__ import annotations

import select
import socket
import threading
import time

import pytest

from e2e.support import TABLET_UA, new_page, open_mac, wait_online
from e2e.test_text import EDITOR, TEXT_MAC, drag, wait_text

LOCK = "#ui .text-lock:has-text('正在编辑')"
RELEASE_S = 10


class Relay:
    """把连到 ``port`` 的 TCP 连接原样转给服务端。``frozen`` 之后什么都不转，两头都不断开。"""

    def __init__(self, target):
        self.target = target
        self.frozen = threading.Event()
        self.stopped = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self.stopped.is_set():
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._pump, args=(client,), daemon=True).start()

    def _pump(self, client):
        with client, socket.create_connection(("127.0.0.1", self.target)) as upstream:
            pairs = {client: upstream, upstream: client}
            while not self.stopped.is_set():
                if self.frozen.is_set():
                    self.stopped.wait(0.05)
                    continue
                ready, _, _ = select.select(list(pairs), [], [], 0.05)
                if self.frozen.is_set():
                    continue
                for source in ready:
                    try:
                        data = source.recv(65536)
                        if not data:
                            return
                        pairs[source].sendall(data)
                    except OSError:
                        return

    def close(self):
        self.stopped.set()
        self.listener.close()


@pytest.fixture
def relay(server):
    relay = Relay(server.port)
    yield relay
    relay.close()


def open_through(browser, port):
    page = new_page(browser, user_agent=TABLET_UA, touch=True)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def start_editing(writer, reader):
    """``writer`` 拖一个框打字、停在编辑里；``reader`` 上这个框标着谁在改。"""
    writer.bring_to_front()
    writer.click(TEXT_MAC)
    drag(writer, (300, 200), (600, 300))
    writer.wait_for_selector(EDITOR, state="visible")
    writer.keyboard.type("实验结论")
    wait_text(reader, "实验结论")
    reader.wait_for_selector(LOCK)


def edit_there(mac):
    """Mac 上点两下这个框，进得去编辑、改得了字。"""
    mac.bring_to_front()
    mac.keyboard.press("t")
    mac.mouse.dblclick(360, 218)
    mac.wait_for_selector(EDITOR, state="visible")


def test_a_device_that_silently_drops_off_gives_up_the_lock_within_ten_seconds(browser, server, relay):
    mac = open_mac(browser, server.port)
    other = open_through(browser, relay.port)
    start_editing(other, mac)
    # 还连着、只是停下来想：过了 10 秒也还占着
    mac.wait_for_timeout((RELEASE_S + 2) * 1000)  # 经过的时间本身就是被测的条件
    assert mac.locator(LOCK).is_visible()
    relay.frozen.set()
    began = time.monotonic()
    mac.wait_for_selector(LOCK, state="detached", timeout=60000)
    took = time.monotonic() - began
    assert took < RELEASE_S + 3, f"断线 {took:.0f} 秒之后才放开"
    edit_there(mac)


def test_closing_the_page_gives_up_the_lock_at_once(browser, server):
    mac = open_mac(browser, server.port)
    other = open_through(browser, server.port)
    start_editing(other, mac)
    other.close()
    mac.wait_for_selector(LOCK, state="detached", timeout=RELEASE_S * 500)
    edit_there(mac)
