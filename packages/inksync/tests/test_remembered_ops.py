"""收下过哪些操作：和内容一起存在白板文件里，重启之后照样认得（Hub._remember）；谁来重发、是不是同一块白板。

协议见 docs/protocol.zh-CN.md「回执」「操作规则」，文件见 docs/format.zh-CN.md 的 ``cids``。
"""

from __future__ import annotations

import asyncio
import json
import time
import zlib

import pytest
from helpers import hello, receive, send_op, serve, stroke
from test_textmerge import OLD, text

from inksync import FileStorage, Hub, models, storage, textmerge
from inksync import hub as hub_module


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 60))  # 等的那条消息一直不来时算失败，不卡住


def payload(path):
    return json.loads(zlib.decompress(path.read_bytes()))


def board_file(tmp_path, board="q"):
    return next(tmp_path.rglob(f"{board}.wbz"))


def test_an_operation_is_done_once_across_restarts(tmp_path):
    """清空、没有改动的删除、并进来的几步，重启之后再到都不再做。"""

    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "clear"})  # 空白板上没有可清的，也算收过
            covers = {"op": {"op": "add", "strokes": [stroke("s")]}, "covers": ["pad-one-1"]}
            await ws.send_json({"t": "op", "cid": "c2", **covers})
            await receive(ws, "ack")
            await ws.close()
        async with serve(tmp_path) as (client, hub):
            ws, init = await hello(client, "q", None, pending=["c1", "pad-one-1", "c2", "new"])
            assert init["applied"] == ["c1", "pad-one-1", "c2"]
            ack = await send_op(ws, "c1", {"op": "clear"})
            assert "rejected" not in ack and "op" not in ack
            assert [s["id"] for s in await hub.strokes("q")] == ["s"]
            await ws.close()

    run(main())


def test_what_was_done_is_on_disk_exactly_when_its_content_is(tmp_path):
    """断电之后，文件里有这笔就记着它的编号，没有就不记着：不会丢，也不会做两遍。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s1")]})
            hub.save_all()
            await send_op(ws, "c2", {"op": "add", "strokes": [stroke("s2")]})
            on_disk = FileStorage(board_file(tmp_path).parent.parent).read_file("q")
            assert ([s["id"] for s in on_disk.strokes], on_disk.cids) == (["s1"], ["c1"])
            await ws.close()

    run(main())


def test_a_board_released_from_memory_still_knows(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await send_op(ws, "c2", {"op": "remove", "ids": ["s"]})
            await ws.close()
            await hub.flush()
            hub.forget("q")
            assert hub.runtime("q") is None
            ws, _ = await hello(client, "q", None)
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            assert await hub.strokes("q") == []
            await ws.close()

    run(main())


def test_the_file_decides_when_it_was_replaced_by_an_older_one(tmp_path):
    """文件换成了更早的一份（恢复了备份）：那份里没有的，内存里记得收过也要再做。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            hub.save_all()
            older = board_file(tmp_path).read_bytes()
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await ws.close()
            await hub.flush()
            hub.forget("q")
            board_file(tmp_path).write_bytes(older)
            ws, _ = await hello(client, "q", None)
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            assert [s["id"] for s in await hub.strokes("q")] == ["s"]
            await ws.close()

    run(main())


def test_the_list_in_the_file_stays_short_and_only_belongs_to_that_board(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "MAX_CIDS", 3)

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            hub.save_all()
            assert "cids" not in payload(board_file(tmp_path))
            for index in range(5):
                await send_op(ws, f"c{index}", {"op": "add", "strokes": [stroke(f"s{index}")]})
            hub.save_all()
            assert [c for c in payload(board_file(tmp_path))["cids"] if not storage.MARK_RE.fullmatch(c)] == [
                "c2",
                "c3",
                "c4",
            ]
            # 导入成新白板、发给别人的都不带
            outside = tmp_path / "copy.wbz"
            outside.write_bytes(board_file(tmp_path).read_bytes())
            meta, _, _ = await hub.import_file(outside)
            assert "cids" not in payload(board_file(tmp_path, meta["id"]))
            shared = json.loads(zlib.decompress(storage.without_cids(outside.read_bytes())))
            assert "cids" not in shared and len(shared["strokes"]) == 5
            assert storage.without_cids(b"broken") == b"broken"
            await ws.close()

    run(main())


# ------------------------------------------------- 同一个 id 又新建了一块


def test_ink_for_a_deleted_board_does_not_land_in_its_namesake(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, first = await hello(client, "q", {})
            await hub.delete_board("q")
            await receive(ws, "deleted")
            await ws.send_json({"t": "open", "board": "q", "create": {}})
            second = await receive(ws, "init")
            late = {"t": "op", "cid": "c1", "board": "q", "op": {"op": "add", "strokes": [stroke("s")]}}
            await ws.send_json({**late, "epoch": first["epoch"]})
            assert (await receive(ws, "ack"))["rejected"] == "deleted"
            assert await hub.strokes("q") == []
            for index, epoch in enumerate((second["epoch"], "旧版本的", None, 5)):
                await ws.send_json({**late, "cid": f"d{index}", "epoch": epoch})
                assert "rejected" not in await receive(ws, "ack")
            await ws.close()

    run(main())


def test_a_board_that_was_away_and_came_back_is_the_same_board(tmp_path):
    """文件移走又放回来、应用重开、整块换过内容（插入一页）都还是它。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, first = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await hub.replace_board("q", hub.board_meta("q"), await hub.strokes("q"))
            await ws.close()
        path = board_file(tmp_path)
        path.rename(tmp_path / "away")
        late = {"t": "op", "cid": "c2", "epoch": first["epoch"], "op": {"op": "add", "strokes": [stroke("late")]}}
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", None)
            await ws.send_json(late)
            assert (await receive(ws, "ack"))["rejected"] == "locked"
            await ws.close()
            (tmp_path / "away").rename(path)
            hub.forget("q")
            ws, _ = await hello(client, "q", None)
            await ws.send_json(late)
            assert "rejected" not in await receive(ws, "ack")
            assert [s["id"] for s in await hub.strokes("q")] == ["s", "late"]
            await ws.close()

    run(main())


def test_a_file_without_a_creation_time_is_the_same_board_every_time(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            await ws.close()
        path = board_file(tmp_path)
        board = payload(path)
        del board["meta"]["created"]
        path.write_bytes(zlib.compress(json.dumps(board).encode()))
        tags = set()
        for _ in range(2):
            async with serve(tmp_path) as (client, _hub):
                ws, init = await hello(client, "q", None)
                tags.add(init["epoch"].partition("-")[0].split(".")[2])
                await ws.close()
        assert len(tags) == 1

    run(main())


# ------------------------------------------------- 由哪条连接来发


def test_what_a_closed_page_claimed_is_sent_after_claiming_it_again(tmp_path):
    """另一个标签页也存着这一项，连上时说由它来发，还没发就关了：这台重连再说一次就能发。它更早的连接上晚到的
    那一份还是不收。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            first, _ = await hello(client, "q", {})
            other, _ = await hello(client, "q", None, client_id="pad-two", pending=["c1"])
            await other.close()
            add = {"op": "add", "strokes": [stroke("s")]}
            assert (await send_op(first, "c1", add))["rejected"] == "stale"
            again, init = await hello(client, "q", None, pending=["c1"])
            assert init["applied"] == []
            assert (await send_op(first, "c1", add))["rejected"] == "stale"
            assert "rejected" not in await send_op(again, "c1", add)
            assert [s["id"] for s in await hub.strokes("q")] == ["s"]
            await first.close()
            await again.close()

    run(main())


# ------------------------------------------------- 很长的字、很大的消息


def test_words_from_both_sides_are_kept_past_the_typing_limit(tmp_path):
    """两边各写一万多字，合起来超过打字的上限：照样收下、存盘、读回来。"""

    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [text(OLD)]})
            for cid, more in (("c2", "甲" * 15000), ("c3", "乙" * 15000)):
                op = {"op": "update", "strokes": [text(OLD + more)]}
                await ws.send_json({"t": "op", "cid": cid, "op": op, "base": {"x": text(OLD)}})
                assert "rejected" not in await receive(ws, "ack")
            await ws.close()
        async with serve(tmp_path) as (client, _hub):
            ws, init = await hello(client, "q", None)
            assert init["locked"] is None
            assert init["strokes"][0]["x"] == OLD + "甲" * 15000 + "乙" * 15000
            await ws.close()

    run(main())


def rewritten(count, letters, first):
    """``count`` 个框，字都是从 ``first`` 开始的那一段里乱挑的。"""
    return [
        text("".join(chr(first + (i * 7919 + k * k * 31) % 2000) for k in range(letters)), stroke_id=f"t{i}")
        for i in range(count)
    ]


@pytest.mark.parametrize("busy", [False, True])
def test_a_message_that_takes_long_to_merge_does_not_hold_up_others(tmp_path, monkeypatch, busy):
    """一条消息里几百个改得面目全非的框：合并的总量有限，合的时候别的连接照常有应答，两边的字都在。
    ``busy``：合的时候那些框一直在变，几次之后就地用便宜的办法合。"""
    monkeypatch.setattr(hub_module, "MERGE_STEPS_ASIDE", 200_000)
    count = 40
    old, theirs, mine = (rewritten(count, 400, first) for first in (0x4E00, 0x5800, 0x6200))

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            other, _ = await hello(client, "q", None, client_id="pad-two")
            await send_op(ws, "c1", {"op": "add", "strokes": theirs})
            aside, merge = [], Hub._merge

            def watched(strokes, raw, base, work):
                if not work.strict and asyncio._get_running_loop() is None:
                    aside.append(work)
                    asyncio.run_coroutine_threadsafe(other.send_json({"t": "ping", "ts": len(aside)}), loop).result(5)
                    asyncio.run_coroutine_threadsafe(receive(other, "pong"), loop).result(5)  # 合的时候照样有应答
                    if busy:
                        runtime = hub.runtime("q")
                        runtime.strokes["t0"] = dict(runtime.strokes["t0"])
                return merge(strokes, raw, base, work)

            loop = asyncio.get_running_loop()
            monkeypatch.setattr(Hub, "_merge", staticmethod(watched))
            base = {one["id"]: one for one in old}
            await ws.send_json({"t": "op", "cid": "c2", "op": {"op": "update", "strokes": mine}, "base": base})
            ack = await receive(ws, "ack", 20)
            assert "rejected" not in ack and len(aside) == (hub_module.MERGE_ATTEMPTS if busy else 1)
            merged = {one["id"]: one["x"] for one in await hub.strokes("q")}
            for index in range(count):
                assert set(theirs[index]["x"]) | set(mine[index]["x"]) <= set(merged[f"t{index}"])
            await ws.close()
            await other.close()

    run(main())


def test_the_work_of_one_message_is_limited():
    work = textmerge.Work(1000)
    old, theirs, mine = (rewritten(3, 300, first) for first in (0x4E00, 0x5800, 0x6200))
    strokes, base = {one["id"]: one for one in theirs}, {one["id"]: one for one in old}
    started = time.process_time()
    ops, _ = textmerge.settle(strokes, {"op": "update", "strokes": mine}, base, work)
    assert time.process_time() - started < 1 and work.left < 0
    assert all(one["x"] == theirs[i]["x"] + mine[i]["x"] for i, one in enumerate(ops[0]["strokes"]))
    with pytest.raises(textmerge.TooHeavy):
        textmerge.settle(strokes, {"op": "update", "strokes": mine}, base, textmerge.Work(1000, strict=True))


# ------------------------------------------------- 读不出来


@pytest.mark.parametrize("kind", ["hello", "open"])
def test_a_board_that_cannot_be_read_ends_the_connection(tmp_path, monkeypatch, kind):
    """要的白板读的时候出了错：断开，让客户端过一会儿再来要。不能没有回音，客户端会一直等着。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            await hub.create_board("bad", {})
            hub.forget("bad")
            read = hub.storage.read_file

            def broken(board_id):
                if board_id == "bad":
                    raise RuntimeError("读不了")
                return read(board_id)

            monkeypatch.setattr(hub.storage, "read_file", broken)
            if kind == "open":
                ws, _ = await hello(client, "q", {})
                await ws.send_json({"t": "open", "board": "bad"})
            else:
                ws = await client.ws_connect("/ws")
                await ws.send_json({"t": "hello", "v": 2, "client": "pad-one", "board": "bad"})
            assert (await asyncio.wait_for(ws.receive(), 5)).data == 1011
            monkeypatch.setattr(hub.storage, "read_file", read)
            ws, init = await hello(client, "bad", None)
            assert init["t"] == "init"
            await ws.close()

    run(main())


def test_models_accept_long_text_and_refuse_absurd_text():
    assert models.sanitize_stroke(text("字" * models.MAX_TEXT_CHARS))["x"] == "字" * 200_000
    assert models.sanitize_stroke(text("字" * (models.MAX_TEXT_CHARS + 1))) is None


# ------------------------------------------------- 写不成 UTF-8 的字符（半个表情）


@pytest.mark.parametrize(
    "cid, op",
    [
        ("\ud800", {"op": "add", "strokes": [stroke("odd")]}),
        ("c1", {"op": "add", "strokes": [{**stroke("odd"), "dev": "\ud800"}]}),
        ("c1", {"op": "add", "strokes": [{**text("字", stroke_id="odd"), "dev": "\ud800"}]}),
        ("c1", {"op": "meta", "meta": {"name": "名字\ud800"}}),
        ("c1", {"op": "meta", "meta": {"data": {"k\ud800": "\ud800"}}}),
    ],
    ids=["cid", "dev", "text-dev", "name", "data"],
)
def test_half_an_emoji_anywhere_does_not_stop_the_board_from_being_saved(tmp_path, cid, op):
    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            assert "rejected" not in await send_op(ws, cid, op)
            await send_op(ws, "c2", {"op": "add", "strokes": [stroke("s")]})
            hub.save_all()
            saved = [one["id"] for one in payload(board_file(tmp_path))["strokes"]]
            assert saved == [one["id"] for one in op.get("strokes", [])] + ["s"]
            await ws.close()
        async with serve(tmp_path) as (client, hub):
            assert [one["id"] for one in await hub.strokes("q")] == saved
            assert "\ud800" not in json.dumps(hub.board_meta("q"), ensure_ascii=False)

    run(main())


def test_what_cannot_be_encoded_is_replaced_when_saving_and_logged(tmp_path, caplog):
    """校验漏掉的：换掉那个字符，别的照存，日志里说一声。"""
    store = FileStorage(tmp_path / "data")
    meta = models.new_board_meta("q", {})
    store.write_file({**meta, "name": "半\ud800个"}, [stroke("s")], None, ["c1", "\udfff"])
    saved = payload(store.board_path("q"))
    assert saved["meta"]["name"] == "半\ufffd个" and [one["id"] for one in saved["strokes"]] == ["s"]
    store.kv.set("名字", "\ud800")
    store.close()
    assert sum("写不成 UTF-8" in record.getMessage() for record in caplog.records) == 3  # 内容、编号、小数据
    again = FileStorage(tmp_path / "data")
    assert again.kv.get("名字") == "\ufffd"
    again.close()


# ------------------------------------------------- 重连时问哪些收过


@pytest.mark.parametrize("board", ["q", "other"])
def test_a_page_is_told_the_same_as_when_it_sends_again(tmp_path, board):
    """收过之后白板从内存里释放，文件换成了没有这一笔的旧版：``applied`` 里不能说收过，不然页面就不发了，
    这一笔就没了。重连时打开的是不是那块白板都一样。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            other, _ = await hello(client, "other", {}, client_id="pad-two")
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c0", {"op": "add", "strokes": [stroke("before")]})
            hub.save_all()
            older = board_file(tmp_path).read_bytes()
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await ws.close()
            await hub.flush()
            hub.forget("q")
            board_file(tmp_path).write_bytes(older)
            ws, init = await hello(client, board, None, pending=["c0", "c1"])
            assert init["applied"] == ["c0"]
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]}, board="q")
            assert [one["id"] for one in await hub.strokes("q")] == ["before", "s"]
            await ws.close()
            await other.close()

    run(main())


def test_a_board_that_cannot_be_read_does_not_stop_another_from_opening(tmp_path, monkeypatch):
    """问到的编号在另一块白板上，那块读不出来：不说收过，要打开的这块照常打开。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await ws.close()
            await hub.flush()
            hub.forget("q")
            read = hub.storage.read_file

            def broken(board_id):
                if board_id == "q":
                    raise RuntimeError("读的时候出错")
                return read(board_id)

            monkeypatch.setattr(hub.storage, "read_file", broken)
            ws, init = await hello(client, "other", {}, pending=["c1"])
            assert (init["t"], init["applied"]) == ("init", [])
            await ws.close()

    run(main())


def test_a_long_list_of_ids_does_not_push_out_what_others_claimed(tmp_path):
    """一条消息里问几万个编号：收过的照样如实回答，没收过的不说收过，别人说好由自己发的还算数。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            old, _ = await hello(client, "q", {})
            await send_op(old, "c1", {"op": "add", "strokes": [stroke("s")]})
            new, _ = await hello(client, "q", None, pending=["mine"])
            many = [f"x-{index}" for index in range(30_000)]
            greedy, init = await hello(client, "q", None, client_id="pad-two", pending=[*many, "c1"])
            assert init["applied"] == ["c1"]
            ack = await send_op(old, "mine", {"op": "add", "strokes": [stroke("late")]})
            assert ack["rejected"] == "stale"
            ack = await send_op(greedy, many[-1], {"op": "add", "strokes": [stroke("last")]})
            assert "rejected" not in ack
            assert [one["id"] for one in await hub.strokes("q")] == ["s", "last"]
            for ws in (old, new, greedy):
                await ws.close()

    run(main())


def test_remembering_an_id_costs_the_same_when_the_list_is_full(tmp_path):
    hub = Hub(FileStorage(tmp_path / "data"))
    took = []
    for book in (hub._applied, hub._claimed, hub_module.BoardRuntime(models.new_board_meta("q", {}), []).cids):
        started = time.process_time()
        for index in range(300_000):
            hub._note(book, f"x-{index}")
        took.append(round(time.process_time() - started, 2))
        assert len(book) == hub_module.APPLIED_HISTORY and next(reversed(book)) == "x-299999"
    assert max(took) < 0.6, took
    hub.storage.close()
