"""页面和服务端之间的一道闸：模拟 Mac 退出、睡眠、不在同一网络。

页面连的是闸的端口，闸再转给真正的服务端。只停服务端测不出后两种：

- ``open``    照常转发。
- ``refused`` 应用退出了：端口上没人听，已有的连接断开（页面马上知道）。
- ``frozen``  Mac 睡着了、网络断了：已有的连接还在、收发都没有动静，也不会断开；新的连接
  连得上（路由器或睡眠代理替它应答），但不回应。页面收不到任何通知，只能自己发现。
"""

from __future__ import annotations

import selectors
import socket
import struct
import threading
import time


class Gate:
    def __init__(self, target):
        self.target = target
        self.port = 0  # 第一次听的时候由系统给。先问一个空闲端口再去占，中间会被别的连接拿走
        self.mode = "open"
        self.freeze_on = None  # 请求这个路径时进入 frozen（请求本身也不回应）
        self.requests = []
        self._lock = threading.RLock()
        self._pairs = []  # [页面这头, 服务端那头]；frozen 里新来的连接没有服务端那头
        self._dead = []  # 睡之前的连接：留着不关，页面那头看不出它已经作废
        self._stranded = []  # 见 strand
        self._sockets = []  # 其中升级成 WebSocket 的；其余是取文件的，空着也不关
        self._listener = None
        self._running = True
        self._listen()
        self._thread = threading.Thread(target=self._loop, name="gate", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------- 开关

    def refuse(self):
        """应用退出：不再监听，已有的连接都断开。"""
        with self._lock:
            self.mode = "refused"
            self._unlisten()
            self._drop_all()

    def freeze(self):
        """Mac 睡着、网络断开：谁也不通知，只是再也没有动静。"""
        with self._lock:
            self.mode = "frozen"

    def thaw(self):
        """只是卡了一下：攒着的都接着送到，连接没断。用来让两台设备的改动在路上错开。"""
        with self._lock:
            self.mode = "open"

    def strand(self):
        """已有的连接都卡住、不断开，新的连接照常：网断了一下又好，页面已经换了新连接，旧连接里的数据
        还在路上。"""
        with self._lock:
            self._stranded += self._pairs
            self._pairs = []

    def deliver_stranded(self):
        """卡住的旧连接通了，攒着的都送到。页面早就要关它了：服务端按顺序处理完里面的，才轮到关闭；
        等到都关掉再返回。"""
        with self._lock:
            late, self._stranded = self._stranded, []
            self._pairs += late
        deadline = time.monotonic() + 15
        late = [pair for pair in late if pair in self._sockets]
        while any(pair in self._pairs for pair in late):
            assert time.monotonic() < deadline, "旧连接一直没关掉"
            time.sleep(0.02)

    def restore(self):
        """Mac 回来了，新的连接照常。睡之前的连接已经作废：不通知页面，页面再往上面发东西时才被拒绝
        （对端的系统不认识这条连接，回一个 RST）。"""
        with self._lock:
            self.mode = "open"
            self.freeze_on = None
            for page, _server in self._pairs:
                self._drain(page)
            self._dead += self._pairs
            self._pairs = []
            if self._listener is None:
                self._listen()

    def close(self):
        self._running = False
        self._thread.join(timeout=5)
        with self._lock:
            self._unlisten()
            self._pairs += self._dead + self._stranded
            self._drop_all()

    # ------------------------------------------------------------- 转发

    def _listen(self):
        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", self.port))
        listener.listen(64)
        self.port = listener.getsockname()[1]
        self._listener = listener

    def _unlisten(self):
        if self._listener is not None:
            self._listener.close()
            self._listener = None

    def _drop_all(self):
        for pair in self._pairs:
            for end in pair:
                if end is not None:
                    end.close()
        self._pairs = []

    def _loop(self):
        while self._running:
            with self._lock:
                watched = {}
                if self._listener is not None:
                    watched[self._listener] = None
                if self.mode == "open":
                    for pair in self._pairs:
                        watched[pair[0]] = watched[pair[1]] = pair
                    for pair in self._dead:
                        watched[pair[0]] = pair
            selector = selectors.DefaultSelector()
            try:
                for end in watched:
                    selector.register(end, selectors.EVENT_READ)
                ready = [key.fileobj for key, _ in selector.select(timeout=0.02)]
            except (OSError, ValueError):  # 选的时候别的线程正好关掉了它：下一圈重新来
                continue
            finally:
                selector.close()
            with self._lock:
                for end in ready:
                    if end is self._listener:
                        self._accept()
                    elif self.mode == "open" and watched[end] in self._pairs:
                        self._forward(end, watched[end])
                    elif self.mode == "open" and watched[end] in self._dead:
                        self._dead.remove(watched[end])
                        self._reset(watched[end])

    @staticmethod
    def _drain(end):
        """扔掉睡着时收到的：只有回来之后再发的才会被拒绝，卡在半路的请求照样没有回音。"""
        end.setblocking(False)
        try:
            while end.recv(65536):
                pass
        except OSError:  # 读完了（BlockingIOError），或者页面那头已经关了
            pass
        end.setblocking(True)

    @staticmethod
    def _reset(pair):
        for end in pair:
            if end is not None:
                end.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                end.close()

    def _accept(self):
        page, _ = self._listener.accept()
        server = None
        if self.mode == "open":
            try:
                server = socket.create_connection(("127.0.0.1", self.target), timeout=5)
            except OSError:  # 服务端没开：和应用退出一样，页面的连接断开
                page.close()
                return
        self._pairs.append([page, server])

    def _forward(self, end, pair):
        page, server = pair
        try:
            data = end.recv(65536)
            if end is page and data.startswith((b"GET ", b"POST ")):
                path = data.split(b" ", 2)[1].decode("latin-1")
                self.requests.append(path)
                if b"upgrade: websocket" in data.lower():
                    self._sockets.append(pair)
                if self.freeze_on and path.startswith(self.freeze_on):
                    self.mode = "frozen"
                    return
            if data:
                (server if end is page else page).sendall(data)
                return
        except OSError:  # 对端断开了：按正常关闭处理
            pass
        page.close()
        server.close()
        self._pairs.remove(pair)
