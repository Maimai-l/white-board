"""033 里服务端和存储的重现脚本：python docs/backlog/033-repro/server.py

每条直接调真实代码，数据都在临时目录里。打印的是现在的结果，修好以后应该不一样。
"""

import asyncio
import json
import os
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "packages/inksync")]

from inksync import FileStorage, storage  # noqa: E402
from inksync import Hub as CoreHub  # noqa: E402
from inksync.hub import Conn  # noqa: E402
from inksync.policy import Principal  # noqa: E402
from whiteboard.hub import Hub  # noqa: E402
from whiteboard.store import BoardStore  # noqa: E402


def stroke(i):
    return {"id": f"s{i}", "tool": "pen", "color": "#000000", "w": 3, "p": [0, 0, 0.5, 10, 10, 0.5]}


def add(*ids):
    return {"op": "add", "strokes": [stroke(i) for i in ids]}


def read(path):
    return json.loads(zlib.decompress(Path(path).read_bytes()))


def ids(path):
    return [s["id"] for s in read(path)["strokes"]]


def folder():
    return Path(tempfile.mkdtemp())


def made(d):
    store = BoardStore(d)
    board = store.current_id
    store.save_board(store.get_meta(board), [stroke(0)])
    return store, board


class Socket:
    def __init__(self):
        self.out = []

    async def send_json(self, message):
        self.out.append(message)


def client(core, name, local=False):
    who = Principal(id=None, local=local, address="x", attrs={"perms": frozenset()})
    conn = Conn(core, name, Socket(), who)
    conn.ext["follow"] = True
    core.attach(conn)
    return conn


def two_processes():
    d = folder()
    store, board = made(d)
    one, two = Hub(store), Hub(BoardStore(d))
    a, b = one.core.board(board), two.core.board(board)
    a.apply(add("from-one"))
    b.apply(add("from-two"))
    one.save_all()
    two.save_all()
    return ids(store.core.board_path(board))


def changed_outside():
    store, board = made(folder())
    hub = Hub(store)
    runtime = hub.core.board(board)
    path = store.core.board_path(board)
    data = read(path)
    data["strokes"].append({**data["strokes"][0], "id": "from-outside", "n": 9})
    path.write_bytes(zlib.compress(json.dumps(data).encode()))
    runtime.apply(add("mine"))
    hub.save_all()
    return ids(path)


def file_missing_for_a_while():
    store, board = made(folder())
    path = store.core.board_path(board)
    path.rename(path.with_name("aside"))
    hub = Hub(store)
    runtime = hub.core.board(board)
    runtime.apply(add("new"))
    hub.save_all()
    return {"锁住": runtime.problem, "新文件里": ids(path)}


def unreadable_at_start():
    d = folder()
    store = BoardStore(d)
    meta = store.create_board(
        "讲义", canvas={"mode": "fixed", "width": 600, "height": 800}, data={"doc": {"file": "a.pdf"}, "folder": "数学"}
    )
    store.core.flush()
    store.core.close()
    os.remove(d / "index.sqlite")
    real = Path.read_bytes

    def broken(self):
        if self.suffix == ".wbz":
            raise PermissionError(13, "暂时读不出")
        return real(self)

    Path.read_bytes = broken
    try:
        store = BoardStore(d)
        store.core.flush()
        store.core.close()
    finally:
        Path.read_bytes = real
    store = BoardStore(d)
    path = store.core.board_path(meta["id"])
    before = read(path)["meta"]
    store.rename_board(meta["id"], "改名")
    after = read(path)["meta"]
    return {"改名前": (before["canvas"], before["data"]), "改名后": (after["canvas"], after["data"])}


def disk_full():
    store, board = made(folder())
    hub = Hub(store)
    runtime = hub.core.board(board)
    runtime.apply(add("lost"))
    real = storage.os.fsync

    def full(_fd):
        raise OSError(28, "磁盘满")

    storage.os.fsync = full
    try:
        hub.save_all()
    finally:
        storage.os.fsync = real
    return {"save_all 照常返回，盘上": ids(store.core.board_path(board))}


def clock_ahead():
    store, board = made(folder())
    store.create_board("另一块")

    async def run():
        hub = Hub(store)
        await hub.trash_board(board)
        real = time.time
        time.time = lambda: real() + 31 * 86400
        try:
            await hub.purge_expired()
        finally:
            time.time = real

    asyncio.run(run())
    return {"刚删的板还在": store.core.board_path(board).exists()}


def late_stroke_after_switch():
    async def run():
        hub = Hub(BoardStore(folder()))
        board = hub.current_id
        ipad = client(hub.core, "ipad")
        await hub.core.open(ipad, board)
        await hub.create_board()
        await hub.broadcast_switch()
        await hub.core.handle_op(ipad, board, add("late"), "c1")
        return ipad.ws.out[-1]

    return asyncio.run(run())


def clear_sent_twice():
    async def run():
        hub = CoreHub(FileStorage(folder()))
        await hub.create_board("b1")
        ipad, mac = client(hub, "ipad", True), client(hub, "mac0", True)
        for conn in (ipad, mac):
            await hub.open(conn, "b1")
        await hub.handle_op(mac, "b1", add("old"), "m0")
        await hub.handle_op(ipad, "b1", {"op": "clear"}, "c1")
        await hub.handle_op(mac, "b1", add("new"), "m1")
        await hub.handle_op(ipad, "b1", {"op": "clear"}, "c1")
        return list(hub.runtime("b1").strokes)

    return asyncio.run(run())


CASES = [
    ("A2 换白板之后才送到的一笔", late_stroke_after_switch),
    ("A4 两个进程开同一个目录", two_processes),
    ("A5 开着时文件被外部改动", changed_outside),
    ("A6 文件暂时不在", file_missing_for_a_while),
    ("A7 启动时读不出，之后改名", unreadable_at_start),
    ("A8 磁盘满", disk_full),
    ("A9 清空的回执丢了，重发", clear_sent_twice),
    ("A10 时钟快 31 天", clock_ahead),
]

if __name__ == "__main__":
    for name, case in CASES:
        print(f"{name}：{case()}")
    os._exit(0)
