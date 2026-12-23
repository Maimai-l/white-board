"""服务端线程的启动 / 退出，重点是 mDNS 绝不能拖累启动。"""

import shutil
import socket
import threading
import time
import urllib.request

from whiteboard import netinfo
from whiteboard.config import Config
from whiteboard.runner import ServerThread


def make_config(tmp_path, port):
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    config.port = port
    return config


def fetch(port, path="/api/info", timeout=5):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as response:
        return response.status, response.read()


def test_starts_quickly_with_mdns_enabled(tmp_path):
    """开着 mDNS 也必须马上就绪：广播是启动之后的后台任务。"""
    server = ServerThread(make_config(tmp_path, 8471), advertise=True)
    started = time.monotonic()
    port = server.start()
    elapsed = time.monotonic() - started
    try:
        assert elapsed < 5, f"启动耗时 {elapsed:.1f}s，mDNS 又跑到关键路径上了"
        assert fetch(port)[0] == 200
    finally:
        server.stop()


def test_mdns_failure_does_not_break_startup(tmp_path, monkeypatch):
    async def boom(self):
        raise RuntimeError("zeroconf 炸了")

    monkeypatch.setattr(netinfo.MDNSAdvertiser, "start", boom)
    server = ServerThread(make_config(tmp_path, 8473), advertise=True)
    port = server.start()
    try:
        assert fetch(port)[0] == 200
    finally:
        server.stop()


def test_port_in_use_falls_back_to_next_port(tmp_path):
    first = ServerThread(make_config(tmp_path, 8475), advertise=False)
    first.start()
    second = ServerThread(make_config(tmp_path / "other", 8475), advertise=False)
    try:
        assert second.start() == first.port + 1
        assert fetch(second.port)[0] == 200
    finally:
        second.stop()
        first.stop()


def test_stop_saves_boards(tmp_path):
    server = ServerThread(make_config(tmp_path, 8477), advertise=False)
    server.start()
    hub = server.hub
    hub.board().apply({"op": "add", "strokes": [{"id": "a", "p": [0, 0, 0.5, 1, 1, 0.5], "color": "#000000"}]})
    server.save_now()
    server.stop()
    from whiteboard.store import BoardStore

    store = BoardStore(tmp_path / "data")
    _, strokes = store.load_board(store.current_id)
    assert [s["id"] for s in strokes] == ["a"]


def test_mdns_default_is_off_on_macos(monkeypatch):
    monkeypatch.setattr(netinfo.sys, "platform", "darwin")
    assert netinfo.mdns_default() is False
    monkeypatch.setattr(netinfo.sys, "platform", "linux")
    assert netinfo.mdns_default() is True


def test_shutdown_is_quick_even_with_a_live_websocket(tmp_path):
    """关窗口时不能干等：服务必须先把长连接断掉再收摊。"""
    import asyncio
    import threading

    import aiohttp

    server = ServerThread(make_config(tmp_path, 8479), advertise=False)
    port = server.start()

    connected = threading.Event()

    def hold():
        async def main():
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(f"http://127.0.0.1:{port}/ws") as ws:
                    await ws.send_json({"t": "hello", "role": "ipad", "client": "ipad-hold"})
                    await ws.receive_json()
                    connected.set()
                    async for _ in ws:  # 一直连着，直到服务端关掉这个连接
                        pass

        try:
            asyncio.run(main())
        except Exception:  # noqa: BLE001, S110 - 忽略：连接被服务端关掉是预期结果
            pass

    threading.Thread(target=hold, daemon=True).start()
    assert connected.wait(10), "测试用的连接没建立起来"

    started = time.monotonic()
    server.save_now()
    server.stop()
    elapsed = time.monotonic() - started
    assert elapsed < 3, f"关闭耗时 {elapsed:.1f}s，长连接又把关服务拖住了"


def test_stopping_logs_changes_to_the_space_that_were_never_saved(tmp_path, caplog):
    """space.json 一直读不出来：这期间的改动存不下来，退出时日志里要写明是哪些。"""
    config = make_config(tmp_path, 8498)
    config.data_dir.mkdir(parents=True)
    (config.data_dir / "space.json").mkdir()  # 读它就出错
    server = ServerThread(config, advertise=False)
    server.start()

    async def rename():
        server.hub.core.storage.kv.set("order", ["x"])

    try:
        server.run_coroutine(rename()).result(10)
    finally:
        server.stop()
    assert "KeyValue.close" in caplog.text and "没有存上：order" in caplog.text


def draw(server) -> None:
    stroke = {"id": "last", "p": [0, 0, 0.5, 1, 1, 0.5], "color": "#000000"}
    server.hub.board().apply({"op": "add", "strokes": [stroke]})


def busy(server) -> socket.socket:
    """上传到一半的请求：停服务端时要等它两秒，之后才保存。"""
    sock = socket.create_connection(("127.0.0.1", server.port))
    sock.sendall(b"POST /api/doc?name=a.pdf HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 1000000\r\n\r\nabc")
    return sock


def drawn_in(copy) -> list:
    """``copy`` 是存储目录这一刻的样子。"""
    from whiteboard.store import BoardStore

    store = BoardStore(copy)
    return [stroke["id"] for stroke in store.load_board(store.current_id)[1]]


def test_saving_while_the_server_is_stopping_waits_until_everything_is_saved(tmp_path):
    """停的途中退出应用：最后写的几笔要等存完。"""
    server = ServerThread(make_config(tmp_path, 8499), advertise=False)
    server.start()
    sock = busy(server)
    draw(server)
    stopping = threading.Thread(target=server.stop)
    stopping.start()
    try:
        while not server._closed:
            time.sleep(0.01)
        server.save_now()
        shutil.copytree(tmp_path / "data", tmp_path / "copy", ignore=shutil.ignore_patterns(".lock"))
        assert drawn_in(tmp_path / "copy") == ["last"]
    finally:
        stopping.join(20)
        sock.close()
