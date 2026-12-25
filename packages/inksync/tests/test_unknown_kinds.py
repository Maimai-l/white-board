"""以后的版本写的、这一版不认识的内容：原样留着，不当成笔迹，不让整块白板打不开。"""

from __future__ import annotations

import asyncio
import json
import zlib

import pytest
from helpers import hello, receive, send_op, serve

from inksync import codec, models
from inksync.storage import FILE_VERSION, FileStorage

INK = {"id": "ink", "tool": "pen", "color": "#000000", "w": 3.0, "p": [0.0, 0.0, 1.0, 9.0, 9.0, 1.0], "dev": "", "n": 0}
PHOTO = {
    "id": "photo",
    "tool": "photo",
    "color": "#e03131",
    "w": 300,
    "p": [100, 100, 0, 300, 200, 0],
    "n": 1,
    "dev": "ipad",
    "src": "assets/1.png",
    "crop": [0, 0.25, 1, 1],
    "alt": None,
    "flip": False,
    "turn": 0,
    "edit": {"light": 0.5, "steps": []},
}


def newer_file(store, board_id, *strokes):
    """更新的版本写的文件：版本号比这一版高，里面有这一版没有的种类。"""
    payload = {
        "v": FILE_VERSION + 1,
        "meta": models.new_board_meta(board_id, {}),
        "strokes": [{**stroke, "p": codec.encode_points_b64(stroke["p"])} for stroke in strokes],
    }
    path = store.board_path(board_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zlib.compress(json.dumps(payload).encode()))


def test_a_kind_this_version_does_not_know_is_kept_with_every_field(tmp_path):
    store = FileStorage(tmp_path)
    newer_file(store, "b1", INK, PHOTO)
    meta, strokes, problem = store.read_file("b1")
    assert problem["reason"] == "newer"
    assert strokes == [INK, PHOTO]
    # 选了「仍然编辑」、写了一笔、存盘：不认识的那一样还是一个字段不少
    store.write_file(meta, [*strokes, {**INK, "id": "ink2", "n": 2}])
    _, again, problem = FileStorage(tmp_path).read_file("b1")
    assert again[:2] == [INK, PHOTO]
    # 文件仍然写成更新的版本：1.3 的程序会只读打开它，不会把这一样存成钢笔
    assert problem["reason"] == "newer" and problem["version"] > FILE_VERSION


def test_a_board_without_it_is_written_as_before(tmp_path):
    store = FileStorage(tmp_path)
    newer_file(store, "b1", INK, PHOTO)
    meta, strokes, _ = store.read_file("b1")
    store.write_file(meta, strokes[:1])
    assert FileStorage(tmp_path).read_file("b1").problem is None


def test_it_is_added_moved_removed_and_restored_like_ink(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [PHOTO]})
            [added] = (await receive(ipad, "op"))["op"]["strokes"]
            assert added == {**PHOTO, "n": added["n"]}
            moved = {**added, "p": [110, 100, 0, 310, 200, 0]}
            await send_op(mac, "c2", {"op": "update", "strokes": [moved]})
            assert (await receive(ipad, "op"))["op"]["strokes"] == [moved]
            await send_op(mac, "c3", {"op": "remove", "ids": ["photo"]})
            await receive(ipad, "op")
            await send_op(mac, "c4", {"op": "restore", "strokes": [moved]})
            assert (await receive(ipad, "op"))["op"]["strokes"] == [moved]
            await mac.close()
            await ipad.close()

    asyncio.run(main())


def deep(levels):
    value = 1
    for _ in range(levels):
        value = [value]
    return value


@pytest.mark.parametrize(
    "bad",
    [
        {"p": [1, 2]},
        {"p": "x"},
        {"id": "no spaces"},
        {"crop": float("nan")},
        {"crop": [1, float("inf")]},
        {"turn": 10**5000},
        {"edit": deep(500)},
    ],
)
def test_what_could_not_be_saved_is_refused(bad):
    """存不进文件的不能收：收下了整块白板都存不了。"""
    assert models.sanitize_stroke({**PHOTO, **bad}) is None


def test_half_an_emoji_in_an_unknown_field_does_not_stop_the_board_from_saving(tmp_path):
    store = FileStorage(tmp_path)
    clean = models.sanitize_stroke({**PHOTO, "edit": {"\ud83d": ["好\ud83d"]}})
    store.write_file(models.new_board_meta("b1", {}), [clean])
    assert store.read_file("b1").strokes[0]["edit"] == {"\ufffd": ["好\ufffd"]}


def test_fields_the_page_draws_with_are_checked_like_those_of_ink():
    clean = models.sanitize_stroke({**PHOTO, "color": "red", "w": "wide", "dev": 5})
    assert clean == {**PHOTO, "color": "#1b1b1f", "w": 3.0, "dev": ""}


def test_an_unknown_tool_with_nothing_of_its_own_is_still_a_pen():
    """没有自己的字段就没有要留的东西：和以前一样当成钢笔，画得出来。"""
    clean = models.sanitize_stroke({**INK, "tool": "crayon"})
    assert clean == INK


# ------------------------------------------------- 1.3.3 的页面只记得外框，自己的字段早就丢了

OWN = ("src", "crop", "alt", "flip", "turn", "edit")


def lossy(stroke, **changes):
    return {**{key: value for key, value in stroke.items() if key not in OWN}, **changes}


@pytest.mark.parametrize("tool", ["photo", "pen"])
def test_a_page_that_lost_the_fields_cannot_erase_them(tmp_path, tool):
    """Mac 升级了，iPad 上还是 1.3.3 的页面（或者新页面读了它存的缓存）：挪一下，发来的就没有自己的字段。"""

    async def main():
        async with serve(tmp_path) as (client, _):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [PHOTO]})
            [kept] = (await receive(ipad, "op"))["op"]["strokes"]
            moved = [110, 100, 0, 310, 200, 0]
            await send_op(ipad, "c2", {"op": "update", "strokes": [lossy(kept, tool=tool, p=moved)]})
            assert (await receive(mac, "op"))["op"]["strokes"] == [{**kept, "p": moved}]
            await mac.close()
            await ipad.close()

    asyncio.run(main())


@pytest.mark.parametrize("gone", [{"op": "clear"}, {"op": "remove", "ids": ["photo"]}])
def test_undoing_a_clear_on_such_a_page_brings_the_fields_back(tmp_path, gone):
    async def main():
        async with serve(tmp_path) as (client, _):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [INK, PHOTO]})
            _, kept = (await receive(ipad, "op"))["op"]["strokes"]
            await send_op(ipad, "c2", gone)
            await receive(mac, "op")
            await send_op(ipad, "c3", {"op": "restore", "strokes": [lossy(kept)]})
            assert (await receive(mac, "op"))["op"]["strokes"] == [kept]
            await mac.close()
            await ipad.close()

    asyncio.run(main())


def test_the_fields_come_back_after_the_board_left_memory(tmp_path):
    """清空之后 iPad 睡了一觉，白板已经从内存里释放；醒来撤销清空。"""

    async def main():
        async with serve(tmp_path, idle_unload=0.0) as (client, hub):
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            [kept] = (await send_op(ipad, "c1", {"op": "add", "strokes": [PHOTO]}))["op"]["strokes"]
            await send_op(ipad, "c2", {"op": "clear"})
            await ipad.close()
            while "b1" in hub.loaded():
                hub.tick()
                await asyncio.sleep(0.01)
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            ack = await send_op(ipad, "c3", {"op": "restore", "strokes": [lossy(kept)]})
            assert ack["op"]["strokes"] == [kept]
            await ipad.close()

    asyncio.run(main())


NOTE = {**PHOTO, "id": "note", "tool": "note", "x": "买牛奶", "fs": 18, "link": "https://example.com/a"}
SHARED = ("id", "tool", "color", "w", "p", "n", "dev", "m", "cut", "x", "fs", "lh", "b", "br", "aw")


@pytest.mark.parametrize("undo", [False, True])
def test_a_kind_that_shares_names_with_text_keeps_its_other_fields(tmp_path, undo):
    """便签这样的内容也用 ``x`` 存字。1.3.3 的页面只发笔迹和文字框有的字段：别的不能因此没了。"""

    async def main():
        async with serve(tmp_path) as (client, _):
            mac, _ = await hello(client, "b1", client_id="mac-one")
            ipad, _ = await hello(client, "b1", client_id="ipad-one")
            await send_op(mac, "c1", {"op": "add", "strokes": [NOTE]})
            [kept] = (await receive(ipad, "op"))["op"]["strokes"]
            sent = {key: value for key, value in kept.items() if key in SHARED}
            assert "link" not in sent and "x" in sent
            moved = {**sent, "p": [110, 100, 0, 310, 200, 0], "w": 450}
            if undo:
                await send_op(ipad, "c2", {"op": "clear"})
                await receive(mac, "op")
            await send_op(ipad, "c3", {"op": "restore" if undo else "update", "strokes": [moved]})
            assert (await receive(mac, "op"))["op"]["strokes"] == [{**kept, "p": moved["p"], "w": 450}]
            await mac.close()
            await ipad.close()

    asyncio.run(main())


def test_what_can_no_longer_be_completed_is_refused_and_not_saved_as_a_pen(tmp_path):
    """清空、应用重启、撤销：服务端不记得原来的字段了。存成钢笔就再也找不回来；不收，页面留着完整的那份。"""

    async def main():
        async with serve(tmp_path) as (client, _):
            ws, _ = await hello(client, "b1")
            await send_op(ws, "c1", {"op": "add", "strokes": [PHOTO]})
            await send_op(ws, "c2", {"op": "clear"})
            await ws.close()
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "b1")
            # 和别的一起发来时是 invalid：页面会拆成一样一条再发
            both = await send_op(ws, "c3", {"op": "restore", "strokes": [INK, lossy(PHOTO)]})
            assert both["rejected"] == "invalid" and await hub.strokes("b1") == []
            assert "op" in await send_op(ws, "c4", {"op": "restore", "strokes": [INK]})
            # 只有它自己时是 error：页面留着，不丢
            assert (await send_op(ws, "c5", {"op": "restore", "strokes": [lossy(PHOTO)]}))["rejected"] == "error"
            assert [s["id"] for s in await hub.strokes("b1")] == [INK["id"]]
            assert "op" in await send_op(ws, "c6", {"op": "restore", "strokes": [PHOTO]})
            assert (await hub.strokes("b1"))[-1]["src"] == PHOTO["src"]
            await ws.close()

    asyncio.run(main())


# ------------------------------------------------- 太大的


def test_one_thing_that_would_not_fit_in_a_message_is_refused(tmp_path):
    """收下了就再也发不回来：页面撤销清空时那一条超过一条消息的上限，连接断开，之后的改动都送不到。"""

    async def main():
        async with serve(tmp_path) as (client, _):
            ws, _ = await hello(client, "b1")
            for own in ({"src": "x" * 5_100_000}, {"edit": {"字" * 1_680_000: 1}}, {"crop": [0.5] * 1_260_000}):
                sent = {"t": "op", "cid": "c1", "op": {"op": "add", "strokes": [{**PHOTO, **own}]}}
                await ws.send_str(json.dumps(sent, ensure_ascii=False))
                ack = await receive(ws, "ack", timeout=10)
                assert ack["rejected"] == "invalid", own.keys()
            fits = {**PHOTO, "src": "x" * 4_100_000}
            await ws.send_json({"t": "op", "cid": "c2", "op": {"op": "add", "strokes": [fits]}})
            ack = await receive(ws, "ack", timeout=10)
            assert len(ack["op"]["strokes"][0]["src"]) == 4_100_000
            await ws.close()

    asyncio.run(main())


def test_a_file_may_hold_more_than_a_message(tmp_path):
    """文件里已经有的不看大小：打开时丢掉的话，存盘就真的没了。"""
    store = FileStorage(tmp_path)
    large = {**PHOTO, "src": "x" * 9_000_000}
    newer_file(store, "b1", INK, large)
    assert store.read_file("b1").strokes == [INK, large]


# ------------------------------------------------- 遮罩

MASKS = [[[8, 100, 100, 300, 200]], [], "x", {"soft": [1, 2]}, [[1, 2], None]]


@pytest.mark.parametrize("mask", MASKS)
def test_whatever_it_keeps_in_m_and_cut_is_left_alone(tmp_path, mask):
    """这一版不知道它的 m、cut 是什么意思，按笔迹的遮罩校验会改掉、丢掉。"""
    store = FileStorage(tmp_path)
    odd = {**PHOTO, "m": mask, "cut": 9}
    newer_file(store, "b1", INK, odd)
    meta, strokes, _ = store.read_file("b1")
    assert strokes == [INK, odd]
    store.write_file(meta, strokes)
    assert store.read_file("b1").strokes == [INK, odd]
    assert models.incoming_stroke(odd) == odd


def test_only_what_the_eraser_can_erase_takes_a_mask(tmp_path):
    """1.3.3 的页面、升级前没送到的操作还会给文字框和不认识的内容发遮罩：收下的话，先后打开的两个页面画得不一样。"""
    text = {"id": "text", "tool": "text", "color": "#1b1b1f", "p": [0, 0, 0, 90, 20, 0], "x": "a", "fs": 18}
    bite = [[8.0, 5.0, 5.0, 9.0, 9.0]]

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "b1")
            await send_op(ws, "c1", {"op": "add", "strokes": [INK, text, {**PHOTO, "m": MASKS[0]}]})
            before = await hub.strokes("b1")
            for name in ("text", "photo"):
                ack = await send_op(ws, f"to-{name}", {"op": "mask", "masks": [{"id": name, "m": bite}]})
                assert "op" not in ack and "rejected" not in ack
            assert await hub.strokes("b1") == before
            masks = [{"id": name, "m": bite} for name in ("text", "ink", "photo")]
            assert (await send_op(ws, "c2", {"op": "mask", "masks": masks}))["op"]["masks"] == [masks[1]]
            await ws.close()

    asyncio.run(main())


def test_names_starting_with_an_underscore_are_not_taken():
    """页面把算出来的外框、路径记在这样的名字下：别处来的 ``_bbox`` 会被它当成自己算的。"""
    assert models.sanitize_stroke({**PHOTO, "_bbox": {"x0": 0}, "_": 1}) == PHOTO
    assert models.sanitize_stroke({**INK, "tool": "crayon", "_bbox": {"x0": 0}}) == INK


# ------------------------------------------------- 解除过只读的


async def released(hub, board_id):
    """没人开着，过了 ``idle_unload``：从内存里释放。"""
    while board_id in hub.loaded():
        hub.tick()
        await asyncio.sleep(0.01)


def backups(store):
    return sorted((store.root / "backups" / "locked").glob("*.wbz"))


@pytest.mark.parametrize("edited", [False, True])
def test_a_board_stays_editable_after_nobody_had_it_open(tmp_path, edited):
    """以前两分钟没人开着就又变只读，每选一次「仍然编辑」多一份备份。"""
    store = FileStorage(tmp_path / "data")
    newer_file(store, "b1", INK, PHOTO)

    async def main():
        async with serve(tmp_path, idle_unload=0.0) as (client, hub):
            assert hub.exists("b1")
            ws, init = await hello(client, "b1", create=None)
            assert init["locked"]["reason"] == "newer"
            await ws.send_json({"t": "unlock"})
            assert (await receive(ws, "locked"))["locked"] is None
            if edited:
                await send_op(ws, "c1", {"op": "add", "strokes": [{**INK, "id": "ink2"}]})
            before = await hub.strokes("b1")
            await ws.close()
            await released(hub, "b1")
            ws, init = await hello(client, "b1", create=None)
            assert init["locked"] is None and init["strokes"] == before
            assert "op" in await send_op(ws, "c2", {"op": "add", "strokes": [{**INK, "id": "ink3"}]})
            await ws.close()
            await released(hub, "b1")
            # 文件在别处改过：那份里可能又有别的不认识的，重新问
            newer_file(store, "b1", INK, PHOTO, {**PHOTO, "id": "photo2", "n": 5})
            ws, init = await hello(client, "b1", create=None)
            assert init["locked"]["reason"] == "newer"
            await ws.close()
        assert len(backups(store)) == 1

    asyncio.run(main())
    # 重启应用之后照旧先只读
    assert FileStorage(tmp_path / "data").read_file("b1").problem["reason"] == "newer"


def test_the_same_content_is_not_backed_up_twice(tmp_path):
    for _ in range(3):  # 每次都是重新启动的应用，没有改过内容
        store = FileStorage(tmp_path)
        if not store.exists("b1"):
            newer_file(store, "b1", INK, PHOTO)
        store.read_file("b1")
        copy = store.backup_file("b1")
        assert copy.read_bytes() == store.board_path("b1").read_bytes()
    assert backups(store) == [copy]
    newer_file(store, "b1", INK)
    store.read_file("b1")
    assert store.backup_file("b1") != copy and len(backups(store)) == 2


def test_removing_the_same_thing_twice_in_one_operation(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _):
            ws, _ = await hello(client, "b1")
            await send_op(ws, "c1", {"op": "add", "strokes": [INK, PHOTO]})
            ack = await send_op(ws, "c2", {"op": "remove", "ids": ["photo", "photo", "ink", "ink"]})
            assert "rejected" not in ack and set(ack["op"]["ids"]) == {"photo", "ink"}
            await ws.close()

    asyncio.run(main())
