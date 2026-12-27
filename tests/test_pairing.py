"""配对：码什么时候有效，配好的设备能做什么，移除之后马上不能。"""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from whiteboard import netinfo
from whiteboard.config import Config
from whiteboard.pairing import CODE_LIFE, PROTOCOL, WRONG_CODES, NotPaired, Pairing, authorization
from whiteboard.server import HUB_KEY, create_app
from whiteboard.store import BoardStore

LAN = {"X-Test-From": "lan"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def pairing(tmp_path, clock):
    return Pairing(tmp_path / "paired.json", clock)


def why(pairing, code, device="pad"):
    with pytest.raises(NotPaired) as caught:
        pairing.claim(code, device, "iPad")
    return caught.value.reason


def test_a_code_pairs_one_device_once(pairing):
    code = pairing.open()
    device, key = pairing.claim(code["secret"], "pad", "  My\niPad ")
    assert device["name"] == "My iPad" and pairing.of(authorization("pad", key)) == "pad"
    assert why(pairing, code["secret"], "other") == "over"
    assert why(pairing, code["code"], "other") == "over"


def test_the_six_digits_may_be_typed_with_a_space(pairing):
    code = pairing.open()["code"]
    assert len(code) == 6 and code.isdigit()
    pairing.claim(f"{code[:3]} {code[3:]}", "pad", "iPad")


def test_a_code_ends_with_its_time_its_panel_and_the_next_one(pairing, clock):
    old = pairing.open()
    clock.now += CODE_LIFE
    assert why(pairing, old["code"]) == "over"
    closed = pairing.open()
    pairing.close(closed["id"])
    assert why(pairing, closed["code"]) == "over"
    first, second = pairing.open(), pairing.open()
    pairing.close(first["id"])  # 先开的那个窗口后关上，不影响现在这个码
    assert why(pairing, first["secret"]) == "wrong"
    pairing.claim(second["secret"], "pad", "iPad")


def test_guessing_ends_the_code(pairing):
    right = pairing.open()["code"]
    wrong = "000000" if right != "000000" else "111111"
    assert [why(pairing, wrong) for _ in range(WRONG_CODES)] == ["wrong"] * (WRONG_CODES - 1) + ["over"]
    assert why(pairing, right) == "over"


def test_same_names_get_numbers_and_a_device_keeps_its_name_when_it_pairs_again(pairing):
    for device in ("a", "b", "c"):
        pairing.claim(pairing.open()["code"], device, "iPad")
    assert [one["name"] for one in pairing.listing()] == ["iPad", "iPad 2", "iPad 3"]
    assert pairing.rename("b", " 书房  iPad ") and not pairing.rename("b", "  ")
    _, key = pairing.claim(pairing.open()["code"], "b", "iPad")
    assert {one["id"]: one["name"] for one in pairing.listing()}["b"] == "书房 iPad"
    assert pairing.of(authorization("b", key)) == "b"


def test_devices_are_kept_without_their_keys_and_only_the_last_key_counts(pairing, tmp_path, clock):
    _, old = pairing.claim(pairing.open()["code"], "pad", "iPad")
    _, key = pairing.claim(pairing.open()["code"], "pad", "iPad")
    pairing.synced("pad")
    again = Pairing(tmp_path / "paired.json", clock)
    assert again.of(authorization("pad", key)) == "pad" and again.of(authorization("pad", old)) is None
    assert again.listing() == [{"id": "pad", "name": "iPad", "synced": clock.now}]
    assert key not in (tmp_path / "paired.json").read_text("utf-8")
    for wrong in ("", "Whiteboard ", "Whiteboard pad", "Whiteboard pad.", f"Bearer pad.{key}", f"Whiteboard x.{key}"):
        assert again.of(wrong) is None


def test_a_broken_list_does_not_stop_the_app(tmp_path):
    for text in ("{", "[]", '{"devices": 3}', '{"devices": [1, {"id": "pad"}]}'):
        (tmp_path / "paired.json").write_text(text, "utf-8")
        assert Pairing(tmp_path / "paired.json").devices == []


def play(tmp_path, monkeypatch, scenario):
    """``LAN`` 头的请求当成从局域网来的，别的是这台 Mac 自己的。"""
    monkeypatch.setattr(netinfo, "is_local_request", lambda request: "X-Test-From" not in request.headers)

    async def main():
        config = Config(path=tmp_path / "config.json")
        config.data_dir = tmp_path / "data"
        app = create_app(config, BoardStore(config.data_dir))
        async with TestClient(TestServer(app)) as client:
            await scenario(app[HUB_KEY], client)

    asyncio.run(asyncio.wait_for(main(), 30))


async def pair(client, device="pad"):
    code = await (await client.post("/api/pair/code")).json()
    body = {"code": code["code"], "device": device, "name": "iPad", "protocol": PROTOCOL}
    answer = await client.post("/api/pair", json=body, headers=LAN)
    assert answer.status == 200
    return {**LAN, "Authorization": authorization(device, (await answer.json())["key"])}


async def hear(ws, kind):
    while True:
        msg = json.loads((await ws.receive(timeout=5)).data)
        if msg["t"] == kind:
            return msg


async def join(client, headers, **more):
    ws = await client.ws_connect("/ws", headers=headers)
    await ws.send_json({"t": "hello", "v": 2, "id": more.pop("id", "x"), "follow": True, **more})
    return ws, await hear(ws, "init")


def test_a_paired_device_may_do_everything_until_it_is_removed(tmp_path, monkeypatch):
    async def scenario(hub, client):
        assert (await client.get("/api/sync", headers=LAN)).status == 401
        mine = await pair(client)
        assert (await client.get("/api/sync", headers=mine)).status == 200
        ws, _ = await join(client, mine)
        page = await (await client.get("/?role=ipad", headers=mine)).text()
        assert 'data-perms="clear export manage settings"' in page
        assert (await client.delete("/api/pair/devices/pad")).status == 200
        assert (await hear(ws, "perms"))["perms"] == []
        refused = await client.get("/api/sync", headers=mine)
        assert refused.status == 401 and await refused.json() == {"library": client.server.app[HUB_KEY].shared.id()}

    play(tmp_path, monkeypatch, scenario)


def test_the_mac_shows_the_code_when_an_ipad_asks_and_not_again_at_once(tmp_path, monkeypatch):
    async def scenario(hub, client):
        mac, _ = await join(client, {})
        other, _ = await join(client, LAN, id="y")

        async def show():
            assert (await hear(mac, "pairing"))["asked"] == "iPad"
            return await (await client.post("/api/pair/code")).json()

        shown = asyncio.create_task(show())
        answer = await (await client.post("/api/pair/ask", json={"name": "iPad"}, headers=LAN)).json()
        assert answer["shown"] and answer["library"] == hub.shared.id() and answer["protocol"] == PROTOCOL
        await client.delete(f"/api/pair/code/{(await shown)['id']}")
        again = await (await client.post("/api/pair/ask", json={"name": "iPad"}, headers=LAN)).json()
        assert again["shown"] is False
        await pair(client)
        done = await hear(mac, "pairing")
        assert "asked" not in done and done["done"] == {"id": "pad", "name": "iPad"}
        await other.send_json({"t": "ping"})
        with pytest.raises(asyncio.TimeoutError):  # 局域网上的别的设备听不到这些
            await asyncio.wait_for(hear(other, "pairing"), 0.3)

    play(tmp_path, monkeypatch, scenario)


def test_an_app_that_syncs_differently_is_told_so_and_the_code_stays(tmp_path, monkeypatch):
    async def scenario(hub, client):
        code = (await (await client.post("/api/pair/code")).json())["code"]
        body = {"code": code, "device": "pad", "name": "iPad", "protocol": PROTOCOL + 1}
        answer = await client.post("/api/pair", json=body, headers=LAN)
        assert answer.status == 409 and (await answer.json())["protocol"] == PROTOCOL
        assert (await client.post("/api/pair", json={**body, "protocol": PROTOCOL}, headers=LAN)).status == 200

    play(tmp_path, monkeypatch, scenario)


def test_an_ipad_that_comes_back_keeps_the_board_it_was_on(tmp_path, monkeypatch):
    async def scenario(hub, client):
        mine = await pair(client)
        first = hub.current_id
        second = (await hub.create_board())["id"]
        mac, start = await join(client, {})
        assert start["board"]["id"] == second
        _, start = await join(client, mine, id="p", board=first, lead=True)
        assert start["board"]["id"] == first
        assert (await hear(mac, "switch"))["board"]["id"] == first
        # 没有权限的设备、已经没有的白板，都不算数
        _, start = await join(client, LAN, id="q", board=second, lead=True)
        assert start["board"]["id"] == first
        _, start = await join(client, mine, id="p", board="gone", lead=True)
        assert start["board"]["id"] == first

    play(tmp_path, monkeypatch, scenario)
