"""写盘写到一半进程被杀、磁盘满。服务端在单独的进程里，真的用 SIGKILL 杀掉，再用同一个目录重新打开。"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import aiohttp
import ink
import pytest
from device import Device
from world import World

WAIT = 30.0


def todo(reason):
    return pytest.mark.xfail(strict=True, reason=reason, raises=AssertionError)


@contextlib.asynccontextmanager
async def connected(server):
    """连着 ``server`` 的几台设备，第一台已经打开白板。"""
    async with aiohttp.ClientSession() as http:
        world = World(server, http, Device, exact=False)
        await world.create()
        await world.do(("enter", 0))
        try:
            yield world, world.devices[0]
        finally:
            await world.close()


async def wrote(world, device, *strokes):
    """第一台写下这些，都收到了回执。"""
    device.add(list(strokes))
    await world.do(("send", 0, 9))
    await world.do(("recv", 0, 9))
    assert not device.outbox


async def until(child, word):
    """等子进程说 ``word``；太久没等到就杀掉它，等的那个线程才结束得了。"""
    try:
        await asyncio.wait_for(asyncio.to_thread(child.wait_for, word), WAIT)
    except asyncio.TimeoutError:
        child.process.kill()
        raise


async def reopened(backend, world, root):
    """进程没了以后，用同一个目录重新打开，``world`` 改连它。"""
    server = backend.Server(root)
    await server.start()
    for who in range(len(world.devices)):
        await world.cut(who, lose_acks=True)
    world.server = server
    return server


async def killed_while_writing(backend, root: Path, stage: str):
    """存好第一笔，写第二笔写到 ``stage`` 时杀掉。返回重新打开后一台新设备看到的笔画。"""
    child = backend.Child(root, autosave=0.02, halt=stage)
    try:
        async with connected(child) as (world, device):
            await wrote(world, device, ink.stroke("first", points=500))
            await until(child, "saved")
            child.arm()
            await wrote(world, device, ink.stroke("second", points=500))
            await until(child, "halted")
            child.kill()
            server = await reopened(backend, world, root)
            seen = await world.look()  # 只读、读不全都会在这里失败
            # 之后照常能写
            await world.do(("enter", 0))
            await wrote(world, device, ink.stroke("third"))
            assert "third" in (await world.look())["strokes"]
            await server.stop()
            return seen["strokes"]
    finally:
        child.kill()


@pytest.mark.parametrize("stage", ["half-written", "written", "renamed"])
def test_killed_while_writing_leaves_the_old_board_or_the_new_one(backend, tmp_path, stage):
    strokes = asyncio.run(killed_while_writing(backend, tmp_path, stage))
    whole = {name: ink.stroke(name, points=500)["p"] for name in ("first", "second")}
    assert {name: stroke["p"] for name, stroke in strokes.items()} in ({"first": whole["first"]}, whole)
    # 已经换上去的就是存好了
    assert stage != "renamed" or "second" in strokes


def test_a_write_cut_short_leaves_nothing_behind(backend, tmp_path):
    asyncio.run(killed_while_writing(backend, tmp_path, "half-written"))
    left = [path.name for path in tmp_path.rglob("*") if path.is_file() and path.stat().st_size > 0]
    assert [name for name in left if name.startswith(".tmp")] == []


async def power_cut_after_ack(backend, root):
    child = backend.Child(root, autosave=3600)
    try:
        async with connected(child) as (world, device):
            await wrote(world, device, ink.stroke("acked"))
            child.kill()
            server = await reopened(backend, world, root)
            await world.calm()
            strokes = (await world.look())["strokes"]
            await server.stop()
            return strokes
    finally:
        child.kill()


@todo("033 的 A13：回执在存盘之前发出，设备收到回执就不再留着这一笔，马上断电就没了（034 第 11 条）")
def test_what_was_acknowledged_survives_a_power_cut(backend, tmp_path):
    assert "acked" in asyncio.run(power_cut_after_ack(backend, tmp_path))


def test_what_was_not_acknowledged_is_sent_again_after_a_power_cut(backend, tmp_path):
    """正收着就被杀：每一笔要么收到过回执，要么重发，不会两头都没有。"""

    async def scenario():
        child = backend.Child(tmp_path, autosave=0.005)
        try:
            async with connected(child) as (world, device):
                link = world.links[0]
                for i in range(60):
                    device.add([ink.stroke(f"s{i}", points=200)])
                    world.unwatched.add(device.wire[0]["cid"])
                    await link.ws.send_json(device.wire.popleft())
                    if i == 40:
                        while len(link.acks) < 20:  # 有的收到了，有的还在路上
                            await asyncio.sleep(0.001)
                        child.kill()
                        break
                acked = {op["cid"] for op in link.acks.values()}
                kept = {item["op"]["strokes"][0]["id"] for item in device.outbox if item["cid"] not in acked}
                server = await reopened(backend, world, tmp_path)
                await world.calm()
                strokes = (await world.look())["strokes"]
                await server.stop()
                return kept, strokes
        finally:
            child.kill()

    kept, strokes = asyncio.run(scenario())
    assert kept <= set(strokes)


# ------------------------------------------------------------ 磁盘满


async def disk_fills_up(backend, root):
    """磁盘满的时候写一笔、存一次。返回设备因此收到的消息，和腾出地方、断电重开之后的笔画。"""
    server = backend.Server(root)
    await server.start()
    async with connected(server) as (world, device):
        await wrote(world, device, ink.stroke("before", points=2000))
        assert await server.save()
        with ink.full_disk():
            await wrote(world, device, ink.stroke("during", points=2000))
            assert not await server.save()
            await world.settle()
        told = [msg["t"] for msg in world.links[0].inbox]
        assert await server.save()
        await server.crash()
        await server.start()
        await world.cut(0, lose_acks=True)
        strokes = (await world.look())["strokes"]
    await server.stop()
    return told, strokes


def test_ink_written_while_the_disk_is_full_is_saved_once_there_is_room(backend, tmp_path):
    _told, strokes = asyncio.run(disk_fills_up(backend, tmp_path))
    assert set(strokes) == {"before", "during"}


@todo("033 的 A8：没存上只写日志，设备上看不到（034 第 11 条）")
def test_devices_are_told_when_the_disk_is_full(backend, tmp_path):
    told, _strokes = asyncio.run(disk_fills_up(backend, tmp_path))
    assert told
