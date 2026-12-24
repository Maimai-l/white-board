"""页面和服务端之间的 WebSocket，每条消息什么时候送到由测试定。

``gate.py`` 管的是整条连接（断了、卡住了）；这里按消息管：只攒住某一种，另一头照常送到。重连那一刻的先后
（内容到了没有、回执到了没有、这时又写了什么）只差几毫秒，要由测试摆出来，不能碰运气。

消息在测试等页面的时候（``wait_for_function``、``evaluate`` 这些）才转发。
"""

from __future__ import annotations

import json
import re

from e2e.support import wait_online


def nothing(_kind):
    return False


class Wire:
    """``page`` 刷新一次，之后它的每条连接都从这里过。

    ``hold_up``、``hold_down``：``t`` 是这一种的先攒着（页面发出去的、服务端给的），``release()`` 时按先后送到。
    ``edit_up``：改掉页面发出去的一条，``(消息) -> 消息``。``heard``：页面收到过的消息，``asked``：它每次连上时说的话。
    """

    def __init__(self, page):
        self.page = page
        self.hold_up = self.hold_down = nothing
        self.edit_up = lambda msg: msg
        self.heard, self.asked = [], []
        self._late = []  # 攒着的：(连接, 送给哪一头, 原文)
        self._socket = None
        page.route_web_socket(re.compile(r"/ws(\?|$)"), self._open)
        page.reload()
        wait_online(page)

    def _open(self, ws):
        server = ws.connect_to_server()
        self._socket = ws

        def up(text):
            msg = self.edit_up(json.loads(text))
            if msg["t"] == "hello":
                self.asked.append(msg)
            self._pass(ws, server, json.dumps(msg), self.hold_up(msg["t"]))

        def down(text):
            self._pass(ws, ws, text, self.hold_down(json.loads(text)["t"]))

        ws.on_message(up)
        server.on_message(down)

    def _pass(self, ws, end, text, hold):
        if hold or any(late[1] is end for late in self._late):  # 前面有攒着的，后来的不能抢先
            self._late.append((ws, end, text))
        else:
            self._send(ws, end, text)

    def _send(self, ws, end, text):
        if end is ws:
            self.heard.append(json.loads(text))
        end.send(text)

    def waiting(self, kind):
        """攒着的里有没有这种消息。"""
        return any(json.loads(text)["t"] == kind for _ws, _end, text in self._late)

    def wait_held(self, kind):
        """等到有一条这种消息被攒住。"""
        for _ in range(500):
            if self.waiting(kind):
                return
            self.page.evaluate("() => new Promise((done) => setTimeout(done, 10))")
        raise AssertionError(f"没有等到要攒住的 {kind}")

    def release(self):
        """不再攒，攒着的按先后送到。"""
        self.hold_up = self.hold_down = nothing
        late, self._late = self._late, []
        for one in late:
            self._send(*one)

    def cut(self):
        """连接断掉，攒着的都没了。页面过一会儿自己重连。"""
        self._late = []
        self.hold_up = self.hold_down = nothing
        ws, self._socket = self._socket, None
        ws.close()

    def again(self):
        """断一次，等页面重新连上、要到白板。返回服务端这次给的是整块（init）还是差量（sync）。"""
        before = len(self.heard)
        self.cut()
        for _ in range(1500):
            given = [msg["t"] for msg in self.heard[before:] if msg["t"] in ("init", "sync")]
            if given:
                self.page.wait_for_function("() => __t.joined()")
                return given[0]
            self.page.evaluate("() => new Promise((done) => setTimeout(done, 10))")
        raise AssertionError("一直没有重新连上")
