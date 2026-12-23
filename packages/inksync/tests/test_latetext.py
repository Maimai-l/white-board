"""断线时改的文字框（inksync.latetext）和没收到回执的操作（hello 的 pending）。

规则见 docs/protocol.zh-CN.md「断线时改的文字框」；页面上的样子在 tests/e2e/test_offline_text.py。
"""

from __future__ import annotations

import asyncio

import pytest
from helpers import hello, receive, send_op, serve, stroke

from inksync import hub as hub_module
from inksync import latetext

OLD = "买牛奶"
MINE = "买牛奶和鸡蛋"
THEIRS = "买两盒牛奶"


def run(coro):
    return asyncio.run(coro)


def text(words, box=(10, 20, 210, 60), stroke_id="x", **fields):
    x0, y0, x1, y1 = box
    one = {"id": stroke_id, "tool": "text", "color": "#000000", "w": 1.0, "p": [x0, y0, 0.0, x1, y1, 0.0], "dev": ""}
    return {**one, "x": words, "fs": 18.0, **fields}


def settle(now, mine, base=OLD, fork="c-1", canvas=None):
    strokes = {one["id"]: one for one in now}
    return latetext.settle(strokes, canvas, {"op": "update", "strokes": [mine]}, {"x": base}, fork)


def test_nobody_else_wrote():
    ops, forked = settle([text(OLD)], text(MINE))
    assert [op["op"] for op in ops] == ["update"] and ops[0]["strokes"][0]["x"] == MINE
    assert forked == []


def test_both_wrote_the_same_words():
    ops, forked = settle([text(MINE)], text(MINE, box=(50, 50, 250, 90)))
    assert [op["op"] for op in ops] == ["update"] and forked == []


def test_the_box_was_deleted():
    ops, forked = settle([], text(MINE, n=4))
    assert ops == [{"op": "add", "strokes": [text(MINE)]}] and forked == []
    # 只挪了框、没写字：删了就是删了
    assert settle([], text(OLD, box=(50, 50, 250, 90))) == ([], [])


def test_both_wrote():
    theirs = text(THEIRS, box=(300, 100, 460, 140), n=7)
    ops, forked = settle([theirs], text(MINE, n=7))
    (new,) = ops[0]["strokes"]
    assert ops[0]["op"] == "add" and new["x"] == MINE and "n" not in new
    # 紧挨在别人那个框下面，自己的大小不变
    assert new["p"] == [300, 140 + latetext.GAP, 0, 500, 180 + latetext.GAP, 0]
    assert forked == [{"from": "x", "to": new["id"], "kept": theirs}]


def test_the_new_box_has_the_same_id_every_time():
    """同一次离线改的后几步、重发的，都进同一个新框；另一台、另一次离线的是另一个。"""
    first, _ = settle([text(THEIRS)], text(MINE))
    (new,) = first[0]["strokes"]
    new["n"] = 9
    ops, forked = settle([text(THEIRS), new], text(MINE + "和糖"), base=MINE)
    assert ops == [{"op": "update", "strokes": [{**text(MINE + "和糖"), "id": new["id"], "p": new["p"]}]}]
    assert forked[0]["to"] == new["id"]
    # 原来的框后来被删了，接着改的照样进新框
    ops, forked = settle([new], text(MINE + "和糖"), base=MINE)
    assert ops[0]["op"] == "update" and forked == [{"from": "x", "to": new["id"], "kept": None}]
    assert settle([text(THEIRS)], text(MINE), fork="d-1")[0][0]["strokes"][0]["id"] != new["id"]


def test_moving_a_box_does_not_put_the_old_words_back():
    theirs = text(THEIRS)
    assert settle([theirs], text(OLD, box=(50, 50, 250, 90))) == ([], [{"from": "x", "to": None, "kept": theirs}])


def test_on_a_page_of_fixed_height_the_new_box_stays_on_the_page():
    canvas = {"mode": "fixed", "width": 800, "height": 600}
    above, _ = settle([text(THEIRS, box=(10, 540, 210, 580))], text(MINE), canvas=canvas)
    assert above[0]["strokes"][0]["p"][4] == 540 - latetext.GAP
    column = {"mode": "column", "width": 1000}
    below, _ = settle([text(THEIRS, box=(10, 540, 210, 580))], text(MINE), canvas=column)
    assert below[0]["strokes"][0]["p"][1] == 580 + latetext.GAP


def test_ink_and_bad_strokes_in_the_same_step_are_left_alone():
    ink = stroke("s")
    raw = {"op": "update", "strokes": [ink, "坏的", text(MINE)]}
    ops, _ = latetext.settle({"x": text(OLD)}, None, raw, {"x": OLD, "s": "不是文字框"}, "c")
    assert ops == [{"op": "update", "strokes": [ink, "坏的", text(MINE)]}]


# ----------------------------------------------------------------- 经过服务端


async def late_update(ws, cid, one, base, fork):
    message = {"t": "op", "cid": cid, "op": {"op": "update", "strokes": [one]}}
    await ws.send_json({**message, "late": {"base": base, "fork": fork}})
    return await receive(ws, "ack")


def test_both_boxes_reach_every_device_in_order(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            a, _ = await hello(client, "q", {}, client_id="pad-aaa")
            b, _ = await hello(client, "q", {}, client_id="pad-bbb")
            await send_op(a, "a1", {"op": "add", "strokes": [text(OLD), stroke("s")]})
            await send_op(a, "a2", {"op": "update", "strokes": [text(THEIRS)]})
            # 一步里既有普通的改动又有撞上的文字：分成两个操作，序号接着排
            moved = {**stroke("s"), "w": 9.0}
            both = {"op": "update", "strokes": [text(MINE), moved]}
            await b.send_json({"t": "op", "cid": "b1", "op": both, "late": {"base": {"x": OLD}, "fork": "b1"}})
            ack = await receive(b, "ack")
            (fork,) = ack["forked"]
            assert fork["kept"]["x"] == THEIRS and fork["stroke"]["x"] == MINE and fork["stroke"]["n"] == 2
            got = [await receive(a, "op"), await receive(a, "op")]
            assert [(m["op"]["op"], m["op"]["seq"]) for m in got] == [("update", 3), ("add", 4)]
            assert ack["seq"] == 4
            assert sorted(s.get("x", "") for s in await hub.strokes("q")) == sorted(["", THEIRS, MINE])
            # 同一步重发：不多出一个
            again = await late_update(b, "b1", text(MINE), {"x": OLD}, "b1")
            assert "rejected" not in again and len(await hub.strokes("q")) == 3
            await a.close()
            await b.close()

    run(main())


@pytest.mark.parametrize(
    "late", [None, "x", {}, {"base": [], "fork": "c"}, {"base": {"x": OLD}}, {"base": {"x": 3}, "fork": "c"}]
)
def test_an_old_page_or_a_malformed_note_changes_nothing(tmp_path, late):
    """旧页面不带 late，照以前的规矩：后送到的算数，框没了就不管。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, init = await hello(client, "q", {})
            assert "applied" not in init
            await send_op(ws, "c1", {"op": "add", "strokes": [text(THEIRS)]})
            for one in (text(MINE), text(MINE, stroke_id="gone")):
                await ws.send_json({"t": "op", "cid": "c2", "op": {"op": "update", "strokes": [one]}, "late": late})
                ack = await receive(ws, "ack")
                assert "rejected" not in ack and "forked" not in ack
            assert [s["x"] for s in await hub.strokes("q")] == [MINE]
            await ws.close()

    run(main())


def test_a_reconnecting_client_learns_what_was_applied(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_module, "APPLIED_HISTORY", 3)

    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await send_op(ws, "c2", {"op": "nonsense"})  # 不收的不算
            await send_op(ws, "c3", {"op": "remove", "ids": ["none"]})  # 什么都没改的也不算
            await ws.close()
            ws, init = await hello(client, "q", None, pending=["c1", "c2", "c3", "new", 7, None])
            assert init["applied"] == ["c1"]
            # 同一条连接上换白板也一样
            await ws.send_json({"t": "open", "board": "q", "pending": ["c1"]})
            assert (await receive(ws, "init"))["applied"] == ["c1"]
            # 只记最近的
            for index in range(3):
                await send_op(ws, f"d{index}", {"op": "add", "strokes": [stroke(f"t{index}")]})
            await ws.close()
            ws, init = await hello(client, "q", None, pending=["c1", "d0", "d2"])
            assert init["applied"] == ["d0", "d2"]
            await ws.close()

    run(main())
