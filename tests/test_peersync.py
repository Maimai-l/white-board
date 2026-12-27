"""Mac 这一边的同步接口：什么时候不做，做了什么才算数。合并本身在 kernel/python/test_peer.py。"""

from __future__ import annotations

import asyncio
import errno
import json
import zlib

import pytest
from aiohttp.test_utils import TestClient, TestServer

from whiteboard import peersync
from whiteboard.config import Config
from whiteboard.pairing import authorization
from whiteboard.routes import access
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore


def pen(name):
    return {"id": name, "tool": "pen", "color": "#112233", "w": 2.0, "p": [0, 0, 1, 20, 12, 1]}


def play(tmp_path, scenario):
    async def main():
        config = Config(path=tmp_path / "config.json")
        config.data_dir = tmp_path / "data"
        app = create_app(config, BoardStore(config.data_dir))
        pairing = app[access.PAIRING_KEY]
        _, key = pairing.claim(pairing.open()["code"], "pad", "iPad")
        async with TestClient(TestServer(app), headers={"Authorization": authorization("pad", key)}) as client:
            board = (await app[HUB_KEY].create_board())["id"]
            await scenario(app[HUB_KEY], client, board)

    asyncio.run(asyncio.wait_for(main(), 30))


async def head_of(client, board):
    response = await client.get(f"/api/sync/{board}")
    assert response.status == 200
    head, _, file = (await response.read()).partition(b"\n")
    return json.loads(head), json.loads(zlib.decompress(file))


def test_what_is_given_out_is_already_on_disk(tmp_path):
    async def scenario(hub, client, board):
        await hub.core.apply_batch(board, [{"op": "add", "strokes": [pen("a")]}], "one-1")
        assert hub.core.runtime(board).dirty
        head, file = await head_of(client, board)
        assert not hub.core.runtime(board).dirty and head["stamp"] == hub.store.core.stamp(board)
        assert [one["id"] for one in file["strokes"]] == ["a"] and "one-1" in head["cids"]

    play(tmp_path, scenario)


def test_a_batch_is_done_once_and_only_on_the_file_it_was_made_for(tmp_path):
    async def scenario(hub, client, board):
        head, _ = await head_of(client, board)
        batch = {"cid": "pad-1", "base": head["stamp"], "put": [pen("a")]}
        done = await client.post(f"/api/sync/{board}", json=batch)
        assert done.status == 200
        after, file = await head_of(client, board)
        assert (await done.json()) == {"stamp": after["stamp"], "mark": after["marks"][-1]}
        assert "pad-1" in after["cids"] and len(file["strokes"]) == 1

        again = await client.post(f"/api/sync/{board}", json={**batch, "cid": "pad-2", "put": [pen("b")]})
        assert again.status == 409
        # 有没存的也不行：iPad 没见过它
        await hub.core.apply_batch(board, [{"op": "add", "strokes": [pen("c")]}], "one-1")
        busy = {"cid": "pad-3", "base": after["stamp"], "put": [pen("b")]}
        assert (await client.post(f"/api/sync/{board}", json=busy)).status == 409
        assert set(hub.core.runtime(board).strokes) == {"a", "c"}

    play(tmp_path, scenario)


def test_it_does_not_say_yes_before_it_is_saved(tmp_path, monkeypatch):
    async def scenario(hub, client, board):
        head, _ = await head_of(client, board)

        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "满了")

        monkeypatch.setattr(hub.store.core, "write_file", full)
        batch = {"cid": "pad-1", "base": head["stamp"], "put": [pen("a")]}
        assert (await client.post(f"/api/sync/{board}", json=batch)).status == 507
        assert (await client.get(f"/api/sync/{board}")).status == 507
        monkeypatch.undo()
        hub.core.runtime(board).retry_at = 0
        assert "pad-1" in (await head_of(client, board))[0]["cids"]

    play(tmp_path, scenario)


@pytest.mark.parametrize("body", [b"{", b"[]", b"{}", b'{"cid": "a", "base": "", "put": [{"id": 3}]}'])
def test_what_makes_no_sense_changes_nothing(tmp_path, body):
    async def scenario(hub, client, board):
        assert (await client.post(f"/api/sync/{board}", data=body)).status == 400
        assert hub.core.board_meta(board) is not None

    play(tmp_path, scenario)


def test_missing_files_are_asked_for_first(tmp_path):
    async def scenario(hub, client, board):
        head, _ = await head_of(client, board)
        one = {**pen("a"), "tool": "image", "p": [0, 0, 0, 80, 40, 0], "src": "ab" * 20, "size": [40, 20]}
        response = await client.post(f"/api/sync/{board}", json={"cid": "p-1", "base": head["stamp"], "put": [one]})
        assert response.status == 424 and (await response.json())["missing"] == ["ab" * 20]
        assert not hub.core.runtime(board).strokes
        bad = await client.put(f"/api/sync/file/{'ab' * 20}?ext=.png", data=b"\x89PNG...")
        assert bad.status == 400
        for name in ("doc-..", "doc-a/b", "passwd"):
            assert (await client.put(f"/api/sync/file/{name}?ext=.pdf", data=b"%PDF")).status in (400, 404)
        assert (await client.put("/api/sync/file/doc-someboard?ext=.exe", data=b"MZ")).status == 400

    play(tmp_path, scenario)


def test_purged_boards_are_remembered_across_restarts(tmp_path):
    async def scenario(hub, client, board):
        library = (await (await client.get("/api/sync")).json())["library"]
        await hub.trash_board(board)
        await hub.purge_board(board)
        again = peersync.Shared(hub.store.data_dir)
        assert again.id() == library and again.purged == [board]

    play(tmp_path, scenario)
