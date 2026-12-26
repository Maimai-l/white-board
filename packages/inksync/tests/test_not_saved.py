"""存不进磁盘：每台连着的设备都知道，存上了也知道；同一件事不反复说。"""

from __future__ import annotations

import asyncio
import errno
import time

import pytest
from helpers import hello, send_op, serve, stroke

from inksync import FileStorage, Hub


class Disk(FileStorage):
    """``broken`` 里的白板写不进去：白板 id → 错误号。"""

    def __init__(self, *args):
        super().__init__(*args)
        self.broken = {}

    def write_file(self, meta, *args, **kwargs):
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
