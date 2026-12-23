"""换了白板之后才送到的笔迹收不收（docs/backlog/033 的 A2，inksync 的 Hub._late_ink）。

没有「管理白板」的设备只能待在当前白板上。它在原来那块上写的要收；同时不能借这个口子往没打开过的白板写，
也不能清空、改元数据。客户端报的 id 是它自己说的，服务端也可能重启过，所以只认服务端发过的凭据。
"""

from __future__ import annotations

import asyncio
import itertools
import time
from contextlib import asynccontextmanager

import pytest
from aiohttp.test_utils import TestClient, TestServer

from whiteboard import netinfo
from whiteboard.config import Config
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore


def run(coro):
    return asyncio.run(coro)


def add(stroke_id):
    stroke = {"id": stroke_id, "tool": "pen", "color": "#000000", "w": 3, "p": [0, 0, 0.5, 10, 10, 0.5]}
    return {"op": "add", "strokes": [stroke]}


@asynccontextmanager
async def app_server(tmp_path, monkeypatch, permissions=()):
    """一个白板服务端，来的连接都算局域网里的其他设备。"""
    config = Config(path=tmp_path / "config.json")
    config.data_dir = tmp_path / "data"
    for name in permissions:
        config.set_remote_permission(name, True)
    monkeypatch.setattr(netinfo, "is_local_request", lambda request: False)
    app = create_app(config, BoardStore(config.data_dir))
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        yield client, app[HUB_KEY]
    finally:
        await client.close()


async def follow(client, client_id="ipad-1", board=None, epoch=None):
    ws = await client.ws_connect("/ws")
    await ws.send_json(
        {"t": "hello", "v": 2, "client": client_id, "follow": True, "board": board, "since": 0, "epoch": epoch}
    )
    return ws, await wait_for(ws, ("init", "sync"))


async def wait_for(ws, kinds):
    while True:
        msg = await ws.receive_json(timeout=2)
        if msg.get("t") in kinds:
            return msg


cids = itertools.count()


async def send(ws, board, op, epoch=None, **extra):
    msg = {"t": "op", "cid": f"c{next(cids)}", "board": board, "op": op, **extra}
    if epoch is not None:
        msg["epoch"] = epoch
    await ws.send_json(msg)
    return await wait_for(ws, ("ack",))


async def move_on(hub):
    """Mac 换到一块新的白板。返回新白板的 id。"""
    meta = await hub.create_board()
    await hub.broadcast_switch()
    return meta["id"]


def test_ink_in_flight_on_the_same_connection_is_taken(tmp_path, monkeypatch):
    """换白板那一刻还在路上的：同一条连接上打开过原来那块。旧页面不带 epoch，也收。"""

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            ws, init = await follow(client)
            old = init["board"]["id"]
            await move_on(hub)
            await wait_for(ws, ("switch",))
            ack = await send(ws, old, add("late"))
            assert "rejected" not in ack
            assert [s["id"] for s in await hub.strokes_of(old)] == ["late"]
            assert await hub.strokes_of(hub.current_id) == []

    run(main())


@pytest.mark.parametrize("old_page", [False, True])
def test_ink_after_a_reconnect_and_a_restart_is_taken_on_proof(tmp_path, monkeypatch, old_page):
    """重连之后服务端不记得这条连接打开过什么，重启之后更不记得：凭 epoch 认。
    旧页面的操作里没有 epoch，靠握手里的那一个。"""

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, _hub):
            _ws, init = await follow(client)
        old, epoch = init["board"]["id"], init["epoch"]
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            new = await move_on(hub)
            ws, again = await follow(client, "ipad-1", board=old if old_page else new, epoch=epoch)
            assert again["board"]["id"] == new and again["epoch"] != epoch
            ack = await send(ws, old, add("late"), epoch=None if old_page else epoch)
            assert "rejected" not in ack
            assert [s["id"] for s in await hub.strokes_of(old)] == ["late"]

    run(main())


def test_a_device_cannot_write_to_a_board_it_never_opened(tmp_path, monkeypatch):
    """没打开过的白板：不带凭据、带别的白板的、改几个字的、冒用别人的客户端 id，都不收。"""

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            other = hub.store.create_board("另一块", make_current=False)["id"]
            real = hub.core.board(other).epoch
            # 真的打开过 other 的那台（例如 Mac）还连着，坏人报同一个客户端 id
            hub.store.set_current(other)
            _mac, _ = await follow(client, "mac-window")
            await move_on(hub)
            ws, init = await follow(client, "mac-window", board=other, epoch="made-up")
            forged = [
                None,
                "",
                "x" * 500,
                7,
                {"a": 1},
                init["epoch"],  # 现在这块白板的
                real.split("-")[0],
                real[:-1] + ("0" if real[-1] != "0" else "1"),
                "锁-" + real.split("-")[1],
            ]
            for epoch in forged:
                assert (await send(ws, other, add("bad"), epoch))["rejected"] == "denied", epoch
            assert await hub.strokes_of(other) == []

    run(main())


@pytest.mark.parametrize("permissions", [(), ("clear", "settings")])
def test_late_delivery_never_clears_or_edits_the_board(tmp_path, monkeypatch, permissions):
    """就算这台设备有清空、设置的权限，换了白板之后也只收笔迹。"""

    async def main():
        async with app_server(tmp_path, monkeypatch, permissions) as (client, hub):
            ws, init = await follow(client)
            old, epoch = init["board"]["id"], init["epoch"]
            await send(ws, old, add("keep"))
            await move_on(hub)
            for op in ({"op": "clear"}, {"op": "meta", "meta": {"name": "改名"}}, {"op": "unknown"}):
                assert (await send(ws, old, op, epoch))["rejected"] == "denied"
            assert [s["id"] for s in await hub.strokes_of(old)] == ["keep"]
            assert hub.core.board_meta(old)["name"] != "改名"
            # 自己的笔迹照样能改、能擦
            assert "rejected" not in await send(ws, old, {"op": "remove", "ids": ["keep"]}, epoch)
            assert await hub.strokes_of(old) == []

    run(main())


def test_ink_from_an_earlier_sketch_does_not_land_in_the_next_one(tmp_path, monkeypatch):
    """速写板的 id 每次都一样：上一次速写的凭据对这一次没有用。"""

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            ws, _ = await follow(client)
            await hub.start_sketch()
            first = await wait_for(ws, ("switch",))
            await hub.end_sketch()
            await wait_for(ws, ("switch",))
            await hub.start_sketch()
            second = await wait_for(ws, ("switch",))
            await hub.broadcast_switch()  # Mac 上选了别的白板，速写还开着
            await wait_for(ws, ("switch",))
            board = second["board"]["id"]
            assert "rejected" not in await send(ws, board, add("now"), second["epoch"])
            await ws.close()

            ws, _ = await follow(client, "ipad-2")
            assert (await send(ws, board, add("before"), first["epoch"]))["rejected"] == "denied"
            assert [s["id"] for s in await hub.strokes_of(board)] == ["now"]

    run(main())


def test_proof_expires_after_thirty_days(tmp_path, monkeypatch):
    """旧 iPad 上留着的凭据 30 天后不再管用；白板开着很多天时，每次打开都给新的。"""

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            now = time.time()
            ws, init = await follow(client)
            old, epoch = init["board"]["id"], init["epoch"]
            await ws.close()
            monkeypatch.setattr(time, "time", lambda: now + 29 * 86400)
            assert hub.core.issued(old, epoch)
            ws, again = await follow(client, "ipad-2")
            assert again["board"]["id"] == old and again["epoch"] != epoch
            await move_on(hub)
            await ws.close()
            monkeypatch.setattr(time, "time", lambda: now + 31 * 86400)
            ws, _ = await follow(client, "ipad-3")
            assert (await send(ws, old, add("late"), epoch))["rejected"] == "denied"
            assert "rejected" not in await send(ws, old, add("late"), again["epoch"])

    run(main())


def test_late_words_do_not_reveal_what_others_wrote_there(tmp_path, monkeypatch):
    """晚到的字和别人写的合在一起，但这台设备已经看不到那块白板：回执里不能有别人的字。"""

    def text(words):
        return {"id": "t1", "tool": "text", "color": "#000000", "w": 1, "p": [0, 0, 0, 90, 30, 0], "x": words, "fs": 18}

    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            ws, init = await follow(client)
            old, epoch = init["board"]["id"], init["epoch"]
            await send(ws, old, {"op": "add", "strokes": [text("公开")]})
            await move_on(hub)
            await wait_for(ws, ("switch",))
            hub.core.board(old).apply({"op": "update", "strokes": [text("公开，后来写的私事")]})
            for op in (
                {"op": "update", "strokes": [text("我写的公开")]},
                {"op": "update", "strokes": [text("公开")]},
                {"op": "remove", "ids": ["t1"]},
            ):
                ack = await send(ws, old, op, epoch, base={"t1": text("公开")})
                assert "rejected" not in ack and "私事" not in str(ack) and not {"op", "boxes"} & set(ack)
            assert [s["x"] for s in await hub.strokes_of(old)] == ["我写的公开，后来写的私事"]

    run(main())


def test_a_refused_operation_is_logged(tmp_path, monkeypatch, caplog):
    async def main():
        async with app_server(tmp_path, monkeypatch) as (client, hub):
            other = hub.store.create_board("另一块", make_current=False)["id"]
            ws, _ = await follow(client)
            with caplog.at_level("INFO"):
                await send(ws, other, add("bad"))
            assert any("ipad-1" in line and other in line and "denied" in line for line in caplog.messages)

    run(main())
