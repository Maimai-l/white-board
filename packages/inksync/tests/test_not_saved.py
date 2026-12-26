"""存不进磁盘：每台连着的设备都知道，存上了也知道；同一件事不反复说。"""

from __future__ import annotations

import asyncio
import errno
import json
import threading
import time
import zlib

import pytest
from helpers import hello, send_op, serve, stroke

from inksync import FileStorage, Hub
from inksync import hub as hub_module


class Disk(FileStorage):
    """``broken`` 里的白板写不进去：白板 id → 错误号。"""

    def __init__(self, *args):
        super().__init__(*args)
        self.broken = {}
        self.answers = threading.Event()  # 没有响应的磁盘：清掉以后每次写都等着
        self.answers.set()

    def keep_ours(self, meta, *args, **kwargs):
        if meta["id"] in self.broken:
            raise OSError(self.broken[meta["id"]], "写不进去")
        return super().keep_ours(meta, *args, **kwargs)

    def write_file(self, meta, *args, **kwargs):
        assert self.answers.wait(30)
        if meta["id"] in self.broken:
            raise OSError(self.broken[meta["id"]], "写不进去")
        return super().write_file(meta, *args, **kwargs)


def make_hub(tmp_path):
    return Hub(Disk(tmp_path / "data"), autosave=3600)


async def told(ws, wait=0.05):
    """到现在为止收到的 unsaved 消息，按先后。"""
    heard = []
    while True:
        try:
            msg = await ws.receive_json(timeout=wait)
        except asyncio.TimeoutError:
            return heard
        if msg["t"] == "unsaved":
            heard.append(msg["reason"])


async def round_of_saving(hub):
    hub.tick()
    deadline = time.monotonic() + 10
    while any(hub.runtime(board).saving for board in hub.loaded()):
        assert time.monotonic() < deadline, "一直没有存完"
        await asyncio.sleep(0.01)


async def write_on(ws, cid):
    assert "rejected" not in await send_op(ws, cid, {"op": "add", "strokes": [stroke(cid)]})


@pytest.mark.parametrize(
    "number, reason",
    [(errno.ENOSPC, "full"), (errno.EDQUOT, "full"), (errno.EIO, "error"), (errno.EACCES, "error")],
)
def test_all_devices_hear_it_once_and_again_when_it_is_saved(tmp_path, number, reason):
    async def scenario():
        hub, failed = make_hub(tmp_path), []
        hub.on("failed", lambda board, why: failed.append((board, why)))
        async with serve(tmp_path, hub=hub) as (client, _):
            writer, _ = await hello(client, "b1", client_id="writer")
            other, _ = await hello(client, "b2", client_id="other")
            hub.storage.broken["b1"] = number
            await write_on(writer, "one")
            for _ in range(3):
                await round_of_saving(hub)
            assert await told(writer) == [reason] and await told(other) == [reason]
            assert failed == [("b1", reason)]

            late, first = await hello(client, "b2", client_id="late")
            assert first["unsaved"] == reason

            hub.storage.broken.clear()
            await round_of_saving(hub)
            assert await told(writer) == [None] and await told(other) == [None] and await told(late) == [None]
            _, first = await hello(client, "b2", client_id="later")
            assert "unsaved" not in first

    asyncio.run(scenario())


def test_one_board_saved_does_not_hide_another_that_is_not(tmp_path):
    async def scenario():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            one, _ = await hello(client, "b1", client_id="one")
            two, _ = await hello(client, "b2", client_id="two")
            hub.storage.broken.update(b1=errno.EIO, b2=errno.EIO)
            await write_on(one, "one")
            await write_on(two, "two")
            await round_of_saving(hub)
            assert await told(one) == ["error"]
            del hub.storage.broken["b1"]
            await round_of_saving(hub)
            assert await told(one) == [] and hub.unsaved == "error"
            del hub.storage.broken["b2"]
            await round_of_saving(hub)
            assert await told(one) == [None]

    asyncio.run(scenario())


def test_a_deleted_board_is_no_longer_waiting_to_be_saved(tmp_path):
    async def scenario():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            gone, _ = await hello(client, "b1", client_id="gone")
            other, _ = await hello(client, "b2", client_id="other")
            hub.storage.broken["b1"] = errno.EIO
            await write_on(gone, "one")
            await round_of_saving(hub)
            assert await told(other) == ["error"]
            await hub.delete_board("b1")
            hub.tick()
            assert await told(other) == [None]

    asyncio.run(scenario())


def test_a_copy_that_cannot_be_kept_is_reported_until_it_is(tmp_path):
    """文件在别处换成了认不出先后的一份，磁盘又满：这里的只剩内存里有，退出就没了。腾出地方两份都在。"""

    async def scenario():
        hub, elsewhere = make_hub(tmp_path), Hub(FileStorage(tmp_path / "elsewhere"), autosave=3600)
        async with serve(tmp_path, hub=hub) as (client, _), serve(tmp_path, hub=elsewhere) as (other, _):
            here, _ = await hello(client, "b1", client_id="here")
            await write_on(here, "mine")
            await round_of_saving(hub)
            there, _ = await hello(other, "b1", client_id="there")
            await write_on(there, "theirs")
            await round_of_saving(elsewhere)

            hub.storage.broken["b1"] = errno.ENOSPC
            hub.storage.board_path("b1").write_bytes(elsewhere.storage.board_path("b1").read_bytes())
            hub.tick()
            await hub._check
            assert await told(here) == ["full"]
            hub.save_all()  # 退出之前存的那次也没成
            assert hub.unsaved == "full" and hub.runtime("b1").at_risk

            hub.storage.broken.clear()
            hub.tick()
            await hub._check
            hub.tick()
            assert await told(here) == [None] and not hub.runtime("b1").at_risk
        files = (tmp_path / "data/boards").glob("*.wbz")
        kept = [stroke["id"] for file in files for stroke in json.loads(zlib.decompress(file.read_bytes()))["strokes"]]
        assert sorted(kept) == ["mine", "theirs"]

    asyncio.run(scenario())


def test_a_disk_that_does_not_answer_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_module, "SLOW_SAVE", 0.05)

    async def scenario():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _ = await hello(client, "b1", client_id="one")
            hub.storage.answers.clear()
            await write_on(ws, "one")
            hub.tick()
            await asyncio.sleep(0.1)
            hub.tick()
            hub.tick()
            assert await told(ws) == ["error"]
            hub.storage.answers.set()
            await round_of_saving(hub)
            assert await told(ws) == [None]

    asyncio.run(scenario())
