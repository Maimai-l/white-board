"""「同步切换白板」（docs/backlog/032-independent-apps.md）：关掉以后各看各的。

三种设备都连着：Mac 窗口、能管理白板的 iPad、没有这项权限的浏览器。只看它们收到的消息。
"""

from __future__ import annotations

import asyncio

import pytest
from test_permissions import _pdf_bytes, make_client, receive, run

from whiteboard import netinfo
from whiteboard.config import Config
from whiteboard.server import CONFIG_KEY, HUB_KEY, refresh_permissions


async def join(client, name, board=None, **more):
    ws = await client.ws_connect("/ws", headers={"X-Who": name})
    await ws.send_json({"t": "hello", "role": name, "client": name, "board": board, "since": 0, "epoch": None, **more})
    return ws, await ws.receive_json()


async def shows(ws, board, timeout=1.0):
    msg = await receive(ws, "switch", timeout)
    return msg is not None and msg["board"]["id"] == board


async def stays(ws):
    return await receive(ws, "switch", timeout=0.2) is None


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """``run(desk(steps))``：``steps(hub, client, mac, ipad, two)``，``two`` 是另外两块白板。"""

    async def go(steps, manage=True):
        async with make_client(tmp_path, monkeypatch, remote=False) as (client, app):
            monkeypatch.setattr(netinfo, "is_local_request", lambda request: request.headers.get("X-Who") == "mac")
            config: Config = app[CONFIG_KEY]
            config.set_remote_permission("manage", manage)
            hub = app[HUB_KEY]
            two = [hub.store.create_board(name, make_current=False)["id"] for name in ("二", "三")]
            mac, _ = await join(client, "mac")
            ipad, _ = await join(client, "ipad")
            await steps(hub, client, mac, ipad, two)

    return go


async def turn(ws, on, *others):
    await ws.send_json({"t": "together", "on": on})
    for one in (ws, *others):
        while (await receive(one, "boards"))["together"] is not on:
            pass


def test_boards_switch_together_until_it_is_turned_off(desk):
    async def steps(hub, client, mac, ipad, two):
        await ipad.send_json({"t": "sel", "board": two[0]})
        assert await shows(mac, two[0]) and await shows(ipad, two[0])

        await turn(mac, False, ipad)
        await ipad.send_json({"t": "sel", "board": two[1]})
        assert await shows(ipad, two[1])
        assert await stays(mac) and hub.current_id == two[0]
        first = [m["id"] for m in hub.store.list_metas() if m["id"] not in two][0]
        await mac.send_json({"t": "sel", "board": first})
        assert await shows(mac, first) and await stays(ipad)

    run(desk(steps))


def test_the_list_stays_true_on_a_device_with_its_own_board(desk):
    """Mac 上新建、导入、删掉当前那块时，自己选看哪块的设备不换白板，名单照样要跟上。"""

    async def listed(ws):
        found = await receive(ws, "boards")
        return {m["id"] for m in found["boards"] if not (m.get("data") or {}).get("trashed")} if found else None

    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await ipad.send_json({"t": "sel", "board": two[0]})
        assert await shows(ipad, two[0])
        await mac.send_json({"t": "newboard", "kind": "board"})
        made = (await receive(mac, "switch"))["board"]["id"]
        assert made in await listed(ipad)
        reply = await client.post("/api/doc?name=b.pdf", data=_pdf_bytes(), headers={"X-Who": "mac"})
        doc = (await reply.json())["board"]["id"]
        assert doc in await listed(ipad)
        await mac.send_json({"t": "delboard", "board": doc})
        assert doc not in await listed(ipad)

    run(desk(steps))


def test_creating_a_board_does_not_undo_a_choice_made_meanwhile(desk, monkeypatch):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        real, started, go = hub.core.create_board, asyncio.Event(), asyncio.Event()

        async def slow(*args, **more):
            started.set()
            await go.wait()
            return await real(*args, **more)

        monkeypatch.setattr(hub.core, "create_board", slow)
        await ipad.send_json({"t": "newboard", "kind": "board"})
        await started.wait()
        await mac.send_json({"t": "sel", "board": two[1]})
        assert await shows(mac, two[1])
        go.set()
        assert await receive(ipad, "switch")
        assert hub.current_id == two[1] and await stays(mac)

    run(desk(steps))


def test_turning_it_on_brings_everyone_to_the_board_of_that_device(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await ipad.send_json({"t": "sel", "board": two[1]})
        assert await shows(ipad, two[1])
        await ipad.send_json({"t": "together", "on": True})
        assert await shows(mac, two[1]) and await stays(ipad)
        assert hub.current_id == two[1]

    run(desk(steps))


def test_what_a_device_creates_opens_only_there(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        before = hub.current_id
        await ipad.send_json({"t": "newboard", "kind": "note"})
        made = await receive(ipad, "switch")
        assert made["board"]["id"] not in (before, *two)
        assert await stays(mac) and hub.current_id == before

        reply = await client.post("/api/doc?name=a.pdf", data=_pdf_bytes(), headers={"X-Who": "ipad"})
        doc = (await reply.json())["board"]["id"]
        assert await stays(mac) and hub.current_id == before
        await ipad.send_json({"t": "sel", "board": doc})  # 页面拿到回复后自己打开
        assert await shows(ipad, doc)

        reply = await client.post("/api/doc?name=b.pdf", data=_pdf_bytes(), headers={"X-Who": "mac"})
        assert await shows(mac, (await reply.json())["board"]["id"]) and await stays(ipad)

    run(desk(steps))


def test_a_deleted_board_does_not_stay_open_anywhere(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await ipad.send_json({"t": "sel", "board": two[0]})
        assert await shows(ipad, two[0])
        await mac.send_json({"t": "delboard", "board": two[0]})
        assert await shows(ipad, hub.current_id) and await stays(mac)

        await ipad.send_json({"t": "sel", "board": two[1]})
        assert await shows(ipad, two[1])
        gone = hub.current_id
        await mac.send_json({"t": "delboard", "board": gone})
        assert await shows(mac, two[1]) and await stays(ipad)  # iPad 看的不是那块

    run(desk(steps))


def test_a_device_comes_back_to_its_own_board(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await ipad.close()
        back, hello = await join(client, "ipad", board=two[1], lead=True)
        assert hello["board"]["id"] == two[1] and hello["together"] is False
        assert await stays(mac)
        await back.close()
        await mac.send_json({"t": "delboard", "board": two[1]})
        assert await receive(mac, "boards")
        _again, hello = await join(client, "ipad", board=two[1])
        assert hello["board"]["id"] == hub.current_id  # 那块删掉了

    run(desk(steps))


def test_a_device_that_may_not_choose_keeps_following_the_mac(desk):
    async def steps(hub, client, mac, ipad, two):
        await mac.send_json({"t": "together", "on": False})
        assert (await receive(mac, "boards"))["together"] is False
        await ipad.send_json({"t": "together", "on": True})
        await mac.send_json({"t": "sel", "board": two[0]})
        assert await shows(mac, two[0]) and await shows(ipad, two[0])
        assert hub.together is False

    run(desk(steps, manage=False))


def test_a_device_that_loses_the_permission_returns_to_the_mac(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await ipad.send_json({"t": "sel", "board": two[1]})
        assert await shows(ipad, two[1])
        client.server.app[CONFIG_KEY].set_remote_permission("manage", False)
        await refresh_permissions(client.server.app)
        assert await shows(ipad, hub.current_id)

    run(desk(steps))


def test_a_sketch_leaves_devices_that_choose_for_themselves_alone(desk):
    async def steps(hub, client, mac, ipad, two):
        await turn(mac, False, ipad)
        await hub.start_sketch()
        assert await receive(mac, "switch") and await stays(ipad)
        await hub.end_sketch()
        assert await shows(mac, hub.current_id) and await stays(ipad)

    run(desk(steps))
