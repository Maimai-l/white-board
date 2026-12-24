"""随机操作白板库，同时让别的程序动它的文件，看有没有丢东西。

每一笔的 id 都不一样，规矩有三条：写进过磁盘的每一笔最后都还在某个白板文件里；没有别的程序动过内容时，
不会多出「在别处改过的版本」；重启之后列表和文件一致。失败时把种子加进 ``SEEDS`` 就能重现。

``STORAGE_ROUNDS=2000 pytest tests/test_storage_random.py`` 跑更多轮。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import zlib

import pytest

from inksync import codec, storage
from whiteboard.hub import Hub
from whiteboard.store import BoardStore

SEEDS = range(int(os.environ.get("STORAGE_ROUNDS", 15)))
POINTS = [0.0, 0.0, 0.5, 5.0, 5.0, 0.5]
OURS = ["draw", "draw", "draw", "flush", "rename", "move", "trash", "restore", "copy", "unload", "restart", "save"]
OURS += ["open and rename", "touch"]
THEIRS = ["add", "add", "add to all", "take away", "bring back", "put back an old one"]


def read(path):
    return json.loads(zlib.decompress(path.read_bytes()))


class Library:
    def __init__(self, root, seed):
        self.root, self.random = root, random.Random(seed)
        self.open()
        self.boards = [self.store.create_board(f"n{i}", make_current=False)["id"] for i in range(3)]
        self.count, self.must, self.log, self.away, self.older = 0, set(), [], {}, {}

    def open(self):
        self.store = BoardStore(self.root)
        self.hub = Hub(self.store, autosave=9)

    async def close(self):
        await self.hub.core.flush()
        self.store.core.close()

    def path(self, board):
        return self.store.core.board_path(board)

    def new_id(self, kind):
        self.count += 1
        return f"{kind}{self.count}"

    async def unload(self, board):
        while self.hub.core.runtime(board) is not None:
            await self.hub.core.flush()
            self.hub.core.forget(board)  # 保存刚写完、还没登记的时候不会移除
            await asyncio.sleep(0)

    async def step(self, kind, board):
        hub, name = self.hub, f"r{self.count}-{len(self.log)}"
        self.log.append((kind, self.boards.index(board)))
        if kind == "draw":
            runtime, stroke = await hub.core.load(board), self.new_id("s")
            op, reason = runtime.apply(
                {
                    "op": "add",
                    "strokes": [{"id": stroke, "tool": "pen", "color": "#111111", "w": 3.0, "p": list(POINTS)}],
                }
            )
            assert op or reason == "locked", reason
            if op:
                self.must.add(stroke)
        elif kind == "flush":
            await hub.core.flush()
        elif kind == "save":
            hub.core.tick()  # 后台保存，不等它写完就做下一步
        elif kind == "rename":
            done = await hub.rename_board(board, name)
            assert board in self.away or (done and hub.core.board_meta(board)["name"] == name)
        elif kind == "open and rename":
            await self.unload(board)
            await asyncio.gather(hub.core.load(board), hub.rename_board(board, name))
        elif kind == "move":
            await hub.move_board(board, self.random.choice(["", "甲", "乙"]))
        elif kind == "trash":
            await hub.trash_board(board)
        elif kind == "restore":
            trashed = hub.is_trashed(board)
            done = await hub.restore_board(board)
            assert board in self.away or not trashed or (done and not hub.is_trashed(board))
        elif kind == "copy":
            await hub.duplicate_board(board)
        elif kind == "unload":
            await self.unload(board)
        elif kind == "restart":
            await self.close()
            self.open()
        elif kind == "touch" and self.path(board).exists():
            os.utime(self.path(board))
        elif kind == "add":
            await hub.core.flush()
            self.add(board)
        elif kind == "add to all":  # 正在后台保存、载入的时候文件被换掉
            loading = asyncio.gather(*[hub.core.load(item) for item in self.boards])
            await asyncio.sleep(self.random.random() * 0.004)
            for item in self.boards:
                self.add(item)
            await loading
        elif kind == "put back an old one":
            self.put_back(board)
        elif kind == "take away" and board not in self.away:
            await self.unload(board)
            self.away[board] = self.root / f"away-{board}"
            self.path(board).rename(self.away[board])
        elif kind == "bring back" and board in self.away:
            await self.unload(board)
            self.bring_back(board)

    def bring_back(self, board):
        assert not self.path(board).exists(), "文件不在的时候写出了一块新的"
        self.away.pop(board).rename(self.path(board))
        # 启动时不在的不在列表里，再看列表时才重新出现
        self.store.list_metas()
        self.store.core.flush()

    def put_back(self, board):
        """像恢复备份那样：文件换成以前的一份。现在文件里的笔画内存里都有，才算得上我们的事。"""
        runtime, path = self.hub.core.runtime(board), self.path(board)
        if not path.exists():
            return
        with self.store.core._files:
            now = path.read_bytes()
            old = self.older.setdefault(board, now)
            if (
                runtime is None
                or runtime.locked
                or not {s["id"] for s in read(path)["strokes"]} <= set(runtime.strokes)
            ):
                return
            aside = path.with_suffix(".sync")
            aside.write_bytes(old)
            os.replace(aside, path)
            self.older[board] = now

    def add(self, board):
        """像同步盘那样：在磁盘上的这份里加一笔，写好再替换。

        不落在「比对完、马上要替换」那一次系统调用的空当里（存储挡不住，见 ``FileStorage._replace``）。"""
        if self.path(board).exists():
            with self.store.core._files:
                self._add(board)

    def _add(self, board):
        path = self.path(board)
        payload, stroke = read(path), self.new_id("x")
        points = codec.encode_points_b64(POINTS)
        payload["strokes"].append({"id": stroke, "tool": "pen", "color": "#111111", "w": 3.0, "n": 99, "p": points})
        aside = path.with_suffix(".sync")
        aside.write_bytes(zlib.compress(json.dumps(payload).encode()))
        os.replace(aside, path)
        self.must.add(stroke)

    async def check(self, theirs):
        for board in list(self.away):
            await self.unload(board)
            self.bring_back(board)
        await self.close()
        self.open()
        files = {path.stem: read(path) for path in self.store.boards_dir.glob("*.wbz")}
        found = {stroke["id"] for payload in files.values() for stroke in payload["strokes"]}
        assert self.must <= found, f"丢了 {self.must - found}"
        metas = {meta["id"]: meta for meta in self.store.list_metas()}
        assert {board: payload["meta"] for board, payload in files.items()} == metas
        copies = [meta["name"] for meta in metas.values() if "在别处改过的版本" in meta["name"]]
        assert theirs or not copies
        assert not list(self.root.rglob(".tmp-*"))
        await self.close()


@pytest.mark.parametrize("theirs", [False, True], ids=["alone", "with-other-programs"])
def test_nothing_is_lost(tmp_path, theirs, caplog, monkeypatch):
    monkeypatch.setattr(storage, "RETRY_UNREAD", 0.0)
    caplog.set_level(logging.CRITICAL)
    kinds = OURS + (THEIRS if theirs else [])

    async def play(seed):
        library = Library(tmp_path / str(seed), seed)
        try:
            for _ in range(40):
                await library.step(library.random.choice(kinds), library.random.choice(library.boards))
            await library.check(theirs)
        except Exception as exc:
            raise AssertionError(f"种子 {seed}：{exc}；最后几步 {library.log[-8:]}") from exc

    for seed in SEEDS:
        asyncio.run(play(seed))
