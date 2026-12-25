"""服务开着的时候，白板文件在别处被换掉、拿走又放回来：Hub 要自己发现，内容都要在。"""

from __future__ import annotations

import asyncio
import json
import os
import time
import zlib

import pytest
from helpers import hello, receive, send_op, serve, stroke

from inksync import FileStorage, Hub
from inksync.hub import WRITE_BACKS


def make_hub(tmp_path, **options):
    return Hub(FileStorage(tmp_path / "data"), autosave=3600, **options)


def path_of(tmp_path, board="q"):
    return tmp_path / "data" / "boards" / f"{board}.wbz"


def read(path):
    return read_bytes_of(path.read_bytes())


def read_bytes_of(data):
    return json.loads(zlib.decompress(data))


def replace(path, content):
    """像同步盘那样换掉文件：先写好再替换。"""
    aside = path.with_name(path.name + ".sync")
    aside.write_bytes(content if isinstance(content, bytes) else zlib.compress(json.dumps(content).encode()))
    os.replace(aside, path)


def on_disk(tmp_path):
    """每块白板里有哪几笔，按 id。"""
    return {p.stem: sorted(s["id"] for s in read(p)["strokes"]) for p in (tmp_path / "data/boards").glob("*.wbz")}


def copies(tmp_path):
    return [strokes for board, strokes in on_disk(tmp_path).items() if board != "q"]


async def ticking(hub, condition, message="一直没有等到"):
    """后台任务一轮一轮地跑，直到条件成立。"""
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, message
        hub.tick()
        await asyncio.sleep(0.01)


async def quiet(hub, rounds=5):
    """再跑几轮，每一轮的检查都做完。"""
    for _ in range(rounds):
        hub.tick()
        while any(hub.runtime(b).saving for b in hub.loaded()) or not hub._check.done():
            await asyncio.sleep(0.005)


async def draw(ws, hub, *names):
    for name in names:
        ack = await send_op(ws, f"pad-one-{name}", {"op": "add", "strokes": [stroke(name)]})
        assert "rejected" not in ack
    await hub.flush()


async def opened(client, hub, path):
    """打开着的一块白板，写了两笔、都存好了。返回连接和只有第一笔的旧文件。"""
    ws, _ = await hello(client, "q", {})
    await draw(ws, hub, "s1")
    old = path.read_bytes()
    await draw(ws, hub, "s2")
    return ws, old


# ------------------------------------------------------------ 另存之后马上通知


def test_a_board_stored_separately_is_announced(tmp_path):
    async def main():
        hub, told = make_hub(tmp_path), []
        hub.on("created", lambda board, meta: told.append(("created", board, meta["name"])))
        hub.on("kept", lambda board, meta: told.append(("kept", board, meta["name"])))
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, old = await opened(client, hub, path_of(tmp_path))
            told.clear()
            theirs = read_bytes_of(old)
            theirs["strokes"][0]["id"] = "x1"
            replace(path_of(tmp_path), theirs)
            await send_op(ws, "pad-one-c", {"op": "add", "strokes": [stroke("s3")]})
            await ticking(hub, lambda: told, "另存之后没有通知")
            ((first, board, name), (second, same, _)) = told
            assert (first, second) == ("created", "kept") and board == same and "在别处改过的版本" in name
            # 别处那份先留好、通知，接着才写这一份：通知到时可能还在写
            both = {"q": ["s1", "s2", "s3"], board: ["x1"]}
            await ticking(hub, lambda: on_disk(tmp_path) == both, "没有写成两份")
            await ws.close()

    asyncio.run(main())


# ------------------------------------------------------------ 开着的白板，文件被换成旧的


@pytest.mark.parametrize("when", ["open", "idle", "stop"])
def test_what_is_only_in_memory_is_written_back(tmp_path, when):
    """都存好了的白板，文件被换成旧的一份：屏幕上的笔迹只剩内存里有。开着、放着没人看、退出，都要写回去。"""

    async def main():
        hub = make_hub(tmp_path, idle_unload=0 if when == "idle" else 3600)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, old = await opened(client, hub, path_of(tmp_path))
            if when == "idle":
                await ws.close()
                while hub.connections():
                    await asyncio.sleep(0.01)
            replace(path_of(tmp_path), old)
            if when == "stop":
                await hub.stop()
            else:
                await ticking(hub, lambda: on_disk(tmp_path)["q"] == ["s1", "s2"], "内存里的没有写回去")
                await quiet(hub)
            assert on_disk(tmp_path) == {"q": ["s1", "s2"]}, "旧的那份里没有别的，不用另存"
            assert (hub.runtime("q") is None) == (when == "idle")

    asyncio.run(main())


def test_a_board_whose_file_was_swapped_is_not_forgotten(tmp_path):
    """都存好了的白板，文件被换成旧的一份，这时要它从内存里放掉（重新打开之前会这样）：后写的只剩内存里有，不能放。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, old = await opened(client, hub, path_of(tmp_path))
            replace(path_of(tmp_path), old)
            hub.forget("q")
            assert [one["id"] for one in await hub.strokes("q")] == ["s1", "s2"]
            await ticking(hub, lambda: on_disk(tmp_path)["q"] == ["s1", "s2"], "内存里的没有写回去")
            # 文件先换好，保存线程再告诉 Hub 存完了：这之间还算在存，不放是对的
            await ticking(hub, lambda: hub.runtime("q").saving is None, "写回去之后一直没有存完")
            hub.forget("q")
            assert hub.runtime("q") is None, "存好了、文件也没换过的照常放掉"
            await ws.close()

    asyncio.run(main())


@pytest.mark.parametrize("when", ["open", "stop"])
def test_a_file_that_continues_from_ours_is_left_alone(tmp_path, when):
    """另一台电脑接着这份写：我们有的它都知道，不抢回来，也不多出一块。擦掉的也算。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            theirs = read(path_of(tmp_path))
            theirs["strokes"] = [{**theirs["strokes"][0], "id": "x1"}]
            theirs["cids"].append("pad-two-1")
            theirs["meta"]["updated"] += 5
            replace(path_of(tmp_path), theirs)
            await quiet(hub)
            if when == "stop":
                await hub.stop()
            assert on_disk(tmp_path) == {"q": ["x1"]}
            await ws.close()

    asyncio.run(main())


def test_more_strokes_from_a_version_without_op_numbers_is_left_alone(tmp_path):
    """旧版本的应用写的文件不记操作编号：每一笔都在，就不用写回去。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            theirs = read(path_of(tmp_path))
            theirs["strokes"].append({**theirs["strokes"][0], "id": "x1", "n": 9})
            theirs.pop("cids")
            replace(path_of(tmp_path), theirs)
            await quiet(hub)
            await hub.stop()
            assert on_disk(tmp_path) == {"q": ["s1", "s2", "x1"]}
            await ws.close()

    asyncio.run(main())


def test_pages_inserted_here_are_not_lost_to_a_newer_file(tmp_path):
    """整块换过内容（文档板插入空白页）没有操作编号：别处那份记着更早的编号，也不能当成接着这份改的。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            theirs = read(path_of(tmp_path))
            strokes = [{**one, "id": f"moved-{one['id']}"} for one in await hub.strokes("q")]
            assert await hub.replace_board("q", hub.board_meta("q"), strokes)
            await hub.flush()
            theirs["meta"]["updated"] = time.time() + 5
            replace(path_of(tmp_path), theirs)
            await ticking(hub, lambda: copies(tmp_path), "这边插入的页没有留下")
            await quiet(hub)
            assert on_disk(tmp_path)["q"] == ["s1", "s2"] and copies(tmp_path) == [["moved-s1", "moved-s2"]]
            await ws.close()

    asyncio.run(main())


@pytest.mark.parametrize("part", ["canvas", "layers"])
def test_a_change_of_pages_alone_is_not_lost_to_a_file_with_every_stroke(tmp_path, part):
    """只差一张空白页，笔画一笔没动：这边画布高了一截，或者去掉了一张纸。别处那份每一笔都有，也不能当成接着这份改的，
    这边改的页要留下。"""
    before = {
        "canvas": {"mode": "fixed", "width": 600.0, "height": 800.0},
        "layers": [{"sheet": True, "x": 0.0, "y": 0.0, "width": 600.0, "height": 800.0}],
    }
    changed = {"canvas": {**before["canvas"], "height": 1624.0}, "layers": []}

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            assert await hub.replace_board("q", {**hub.board_meta("q"), **before}, await hub.strokes("q"))
            await hub.flush()
            theirs = read(path_of(tmp_path))
            theirs["strokes"].append({**theirs["strokes"][0], "id": "x1", "n": 9})
            theirs.pop("cids")
            assert await hub.replace_board("q", {**hub.board_meta("q"), part: changed[part]}, await hub.strokes("q"))
            await hub.flush()
            mine = hub.board_meta("q")[part]
            assert mine != theirs["meta"][part]
            replace(path_of(tmp_path), theirs)
            await ticking(hub, lambda: copies(tmp_path), "这边改的页没有留下")
            await quiet(hub)
            assert on_disk(tmp_path)["q"] == ["s1", "s2", "x1"] and copies(tmp_path) == [["s1", "s2"]]
            (kept,) = [p for p in path_of(tmp_path).parent.glob("*.wbz") if p != path_of(tmp_path)]
            assert read(kept)["meta"][part] == mine
            await ws.close()

    asyncio.run(main())


def test_two_apps_sharing_a_directory_do_not_fight(tmp_path):
    """两台电脑用同步盘共享目录、开着同一块白板，内容分岔：不能你写一次我写一次，没完没了。"""

    async def main():
        one = make_hub(tmp_path)
        await one.create_board("q", {})
        two = make_hub(tmp_path)
        for hub in (one, two):
            await hub.load("q")
        for hub, name in ((one, "a"), (two, "b")):
            runtime = hub.runtime("q")
            runtime.apply({"op": "add", "strokes": [stroke(name)]})
            await hub.flush()
        writes = 0
        for _ in range(30):
            before = path_of(tmp_path).stat().st_mtime_ns
            await quiet(one, 1)
            await quiet(two, 1)
            writes += path_of(tmp_path).stat().st_mtime_ns != before
        assert writes < 8, "两边一直在互相覆盖"
        await one.stop()
        await two.stop()
        kept = on_disk(tmp_path)
        assert {name for strokes in kept.values() for name in strokes} == {"a", "b"} and len(kept) <= 4
        one.storage.close()
        two.storage.close()

    asyncio.run(main())


def test_the_file_is_not_fought_over_forever_but_nothing_is_lost(tmp_path):
    """文件一再被别处换成旧的：开着时写回几次就停手，没人看了再写回去，然后才释放。"""

    async def main():
        hub = make_hub(tmp_path, idle_unload=0)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, old = await opened(client, hub, path_of(tmp_path))
            for _ in range(WRITE_BACKS):
                replace(path_of(tmp_path), old)
                await ticking(hub, lambda: on_disk(tmp_path)["q"] == ["s1", "s2"])
            replace(path_of(tmp_path), old)
            await quiet(hub)
            assert on_disk(tmp_path)["q"] == ["s1"]
            await ws.close()
            await ticking(hub, lambda: hub.runtime("q") is None)
            assert on_disk(tmp_path) == {"q": ["s1", "s2"]}

    asyncio.run(main())


def test_a_file_still_being_synced_is_waited_for(tmp_path):
    """文件只下载了一半，读不全：等它下载完，不拿内存里的盖过去，也不留一块坏的。"""

    async def main():
        hub = make_hub(tmp_path, idle_unload=0)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            half = path_of(tmp_path).read_bytes()[:-20]
            replace(path_of(tmp_path), half)
            await quiet(hub)
            assert path_of(tmp_path).read_bytes() == half and len(list(path_of(tmp_path).parent.iterdir())) == 1
            await ws.close()
            while hub.connections():
                await asyncio.sleep(0.01)
            await quiet(hub)
            assert hub.runtime("q") is not None, "文件里没有的内容不能从内存里丢掉"
            await hub.stop()
            assert path_of(tmp_path).read_bytes() == half, "可能马上就下载完，不能换掉"
            (kept,) = [p for p in path_of(tmp_path).parent.glob("*.wbz") if p != path_of(tmp_path)]
            assert [s["id"] for s in read(kept)["strokes"]] == ["s1", "s2"]

    asyncio.run(main())


def test_a_board_whose_file_is_gone_stays_in_memory(tmp_path):
    async def main():
        hub = make_hub(tmp_path, idle_unload=0)
        await hub.create_board("q", {})
        path_of(tmp_path).rename(tmp_path / "aside")
        await quiet(hub)
        assert hub.runtime("q") is not None and not path_of(tmp_path).exists()
        (tmp_path / "aside").rename(path_of(tmp_path))
        await ticking(hub, lambda: hub.runtime("q") is None)

    asyncio.run(main())


# ------------------------------------------------------------ 释放之后文件被换掉


@pytest.mark.parametrize("changed", [True, False])
def test_a_reconnecting_device_gets_the_whole_board_if_the_file_changed(tmp_path, changed):
    async def main():
        hub = make_hub(tmp_path, idle_unload=0)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, first = await hello(client, "q", {})
            await draw(ws, hub, "s1")
            await ws.close()
            await ticking(hub, lambda: hub.runtime("q") is None)
            if changed:
                theirs = read(path_of(tmp_path))
                theirs["strokes"][0]["id"] = "x1"
                replace(path_of(tmp_path), theirs)
            ws, back = await hello(client, "q", {}, since=1, epoch=first["epoch"])
            assert back["t"] == ("init" if changed else "sync"), "没有整块重取，设备上一直是旧内容"
            if changed:
                assert [s["id"] for s in back["strokes"]] == ["x1"]
            await ws.close()

    asyncio.run(main())


# ------------------------------------------------------------ 只读打开之后文件回来了


@pytest.mark.parametrize("reason", ["missing", "corrupt"])
def test_a_locked_board_opens_when_its_file_is_back(tmp_path, reason):
    """只读地开着，同步盘把文件放回来、或者下载完了：不用重启，也不用换到别的白板再换回来。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            await ws.close()
            hub.forget("q")
            whole = path_of(tmp_path).read_bytes()
            if reason == "missing":
                path_of(tmp_path).unlink()
            else:
                replace(path_of(tmp_path), whole[:-20])
            ws, shown = await hello(client, "q", None)
            assert shown["locked"]["reason"] == reason and shown["strokes"] == []
            await quiet(hub)
            assert await receive(ws, "switch", timeout=0.05) is None, "还没回来，不用重发"

            replace(path_of(tmp_path), whole)
            await ticking(hub, lambda: not hub.runtime("q").locked, "文件回来了还是只读")
            shown = await receive(ws, "switch")
            assert shown["locked"] is None and [s["id"] for s in shown["strokes"]] == ["s1", "s2"]
            assert (await receive(ws, "locked"))["locked"] is None  # 只读期间没收下的，页面这时再发一次
            await draw(ws, hub, "s3")
            assert on_disk(tmp_path) == {"q": ["s1", "s2", "s3"]}
            await ws.close()

    asyncio.run(main())


def test_renaming_while_the_file_comes_back_keeps_both(tmp_path):
    """文件回来、正在重读的时候改名：不把占位的空元数据写进文件，名字也不退回去。"""

    async def main():
        hub = make_hub(tmp_path)
        async with serve(tmp_path, hub=hub) as (client, _):
            ws, _old = await opened(client, hub, path_of(tmp_path))
            await hub.edit_meta("q", {"data": {"folder": "数学"}, "background": {"pattern": "dots"}})
            await hub.flush()
            await ws.close()
            hub.forget("q")
            content = path_of(tmp_path).read_bytes()
            path_of(tmp_path).unlink()
            assert (await hub.load("q")).locked
            replace(path_of(tmp_path), content)
            hub.tick()
            while hub.runtime("q").locked and not await hub.edit_meta("q", {"name": "线性代数"}):
                await asyncio.sleep(0)
            await quiet(hub)
            await hub.edit_meta("q", {"name": "线性代数"})
            await hub.flush()
            meta = read(path_of(tmp_path))["meta"]
            assert (meta["name"], meta["data"], meta["background"]["pattern"]) == (
                "线性代数",
                {"folder": "数学"},
                "dots",
            )
            assert on_disk(tmp_path) == {"q": ["s1", "s2"]}

    asyncio.run(main())


def test_renaming_a_board_whose_file_is_away_fails(tmp_path):
    async def main():
        hub = make_hub(tmp_path)
        await hub.create_board("q", {"name": "甲"})
        hub.forget("q")
        aside = tmp_path / "aside"
        path_of(tmp_path).rename(aside)
        assert (await hub.load("q")).locked
        assert await hub.edit_meta("q", {"name": "乙"}) is None
        assert hub.board_meta("q")["name"] == "甲" == hub.list_boards()[0]["name"]

    asyncio.run(main())
