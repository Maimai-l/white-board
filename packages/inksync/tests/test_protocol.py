"""协议 v2：握手、新建、打开、操作、回执、只读、规则、切换白板。"""

from __future__ import annotations

import asyncio

from helpers import hello, local, receive, remote, send_op, serve, stroke

from inksync import DefaultPolicy

FIXED = {
    "name": "第 3 题",
    "canvas": {"mode": "fixed", "width": 800, "height": 1200},
    "background": {"pattern": "blank", "paper": "#FFFFFF"},
    "layers": [{"src": "/static/q3.png", "x": 0, "y": 0, "width": 800}],
    "data": {"paper": "9709", "question": 3},
}


def run(coro):
    return asyncio.run(coro)


def test_hello_creates_the_board_and_returns_a_snapshot(tmp_path):
    async def main():
        async with serve(tmp_path, info=lambda r: {"app": "qb"}) as (client, hub):
            ws, init = await hello(client, "q-3", FIXED)
            assert init["t"] == "init" and init["v"] == 2
            assert init["server"]["name"] == "inksync" and init["server"]["protocol"] == 2
            assert init["info"] == {"app": "qb"}
            board = init["board"]
            assert board["id"] == "q-3" and board["name"] == "第 3 题"
            assert board["canvas"] == {"mode": "fixed", "width": 800, "height": 1200}
            assert board["background"] == {"pattern": "blank", "paper": "#ffffff"}
            assert board["layers"] == [{"src": "/static/q3.png", "x": 0, "y": 0, "width": 800}]
            assert board["data"] == {"paper": "9709", "question": 3}
            assert init["caps"] == {"write": True, "clear": True, "meta": True, "unlock": True}
            assert init["strokes"] == [] and init["seq"] == 0
            assert hub.board_meta("q-3")["name"] == "第 3 题"
            await ws.close()

    run(main())


def test_missing_board_without_create_is_refused(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, reply = await hello(client, "nope", None)
            assert reply == {"t": "error", "reason": "board"}
            await ws.close()

    run(main())


def test_invalid_create_and_ids_are_refused(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            for board, create, reason in (
                ("a:b", {}, "board"),
                ("x" * 65, {}, "board"),
                ("ok", {"canvas": {"mode": "fixed", "width": 10}}, "create"),
                ("ok", {"layers": [{"src": "https://evil.example/x.png", "x": 0, "y": 0, "width": 5}]}, "create"),
                ("ok", {"layers": [{"src": "/a/../b.png", "x": 0, "y": 0, "width": 5}]}, "create"),
                ("ok", {"data": {"big": "x" * 20000}}, "create"),
                ("ok", "text", "create"),
            ):
                ws, reply = await hello(client, board, create)
                assert reply == {"t": "error", "reason": reason}, (board, create)
                await ws.close()
            assert hub.count() == 0

    run(main())


def test_an_existing_board_is_not_changed_by_create(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, first = await hello(client, "q", {"name": "原名"})
            await ws.close()
            ws, again = await hello(client, "q", {"name": "新名", "canvas": {"mode": "column", "width": 500}})
            assert again["board"]["name"] == "原名" and again["board"]["canvas"] == {"mode": "infinite"}
            await ws.close()

    run(main())


def test_ops_are_acked_broadcast_and_resynced(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            a, init = await hello(client, "q", {}, client_id="pad-aaa")
            b, _ = await hello(client, "q", {}, client_id="pad-bbb")
            other, _ = await hello(client, "r", {}, client_id="pad-ccc")
            ack = await send_op(a, "c1", {"op": "add", "strokes": [stroke("s1")]})
            assert ack["board"] == "q" and ack["seq"] == 1 and ack["op"]["strokes"][0]["n"] == 0
            got = await receive(b, "op")
            assert got["board"] == "q" and got["src"] == "pad-aaa"
            assert await receive(other, "op", timeout=0.3) is None

            await a.send_json({"t": "live", "id": "s2", "phase": "b", "tool": "pen", "color": "#000000", "w": 3})
            assert (await receive(b, "live"))["src"] == "pad-aaa"
            assert await receive(other, "live", timeout=0.3) is None

            # 重复的 add：回执不带 op，也不算被拒绝
            again = await send_op(a, "c1", {"op": "add", "strokes": [stroke("s1")]})
            assert "op" not in again and "rejected" not in again

            await b.close()
            c, sync = await hello(client, "q", {}, client_id="pad-bbb", since=0, epoch=init["epoch"])
            assert sync["t"] == "sync" and [op["strokes"][0]["id"] for op in sync["ops"]] == ["s1"]
            for ws in (a, c, other):
                await ws.close()

    run(main())


def test_the_look_of_a_pen_stroke_reaches_other_devices(tmp_path):
    """笔画的 ``tip`` 原样发给别的设备；写坏的不留。"""

    async def main():
        async with serve(tmp_path) as (client, _hub):
            a, _ = await hello(client, "q", {}, client_id="pad-aaa")
            b, _ = await hello(client, "q", {}, client_id="pad-bbb")
            given = [7, 5, 4, 15, 8, None, 0, 3, 16, True, "7", 6.0]
            strokes = [{**stroke(f"s{i}"), "tip": tip} for i, tip in enumerate(given)]
            strokes.append({**stroke("m"), "tool": "marker", "tip": 12})
            await send_op(a, "c1", {"op": "add", "strokes": strokes})
            got = (await receive(b, "op"))["op"]["strokes"]
            assert [one.get("tip") for one in got] == [7, 5, 4, 15, 8] + [None] * 7 + [12]
            await a.close()
            await b.close()

    run(main())


def test_invalid_ops_are_rejected_with_a_reason(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            assert (await send_op(ws, "c1", {"op": "add", "strokes": [{"id": "bad"}]}))["rejected"] == "invalid"
            assert (await send_op(ws, "c2", {"op": "unknown"}))["rejected"] == "invalid"
            assert (await send_op(ws, "c3", "text"))["rejected"] == "invalid"
            ok = await send_op(ws, "c4", {"op": "meta", "meta": {"layers": [{"src": "http://x/y", "width": 3}]}})
            assert ok["rejected"] == "invalid"
            await ws.close()

    run(main())


def test_ops_carry_their_board_across_open(tmp_path):
    """切换白板之前没送达的操作，带着自己的 board 照样落到原来那块。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q1", {})
            await ws.send_json({"t": "open", "board": "q2", "create": {"name": "第 2 题"}})
            opened = await receive(ws, "init")
            assert opened["board"]["id"] == "q2"
            ack = await send_op(ws, "c1", {"op": "add", "strokes": [stroke("old")]}, board="q1")
            assert ack["board"] == "q1" and ack["op"]
            ack = await send_op(ws, "c2", {"op": "add", "strokes": [stroke("new")]})
            assert ack["board"] == "q2"
            assert [s["id"] for s in await hub.strokes("q1")] == ["old"]
            assert [s["id"] for s in await hub.strokes("q2")] == ["new"]
            await ws.close()

    run(main())


def test_readonly_connections_cannot_write(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            writer, _ = await hello(client, "q", {}, client_id="pad-writer")
            viewer, init = await hello(client, "q", {}, client_id="pad-viewer", readonly=True)
            assert init["readonly"] is True and init["caps"]["write"] is False
            ack = await send_op(viewer, "c1", {"op": "add", "strokes": [stroke("s1")]})
            assert ack["rejected"] == "denied"
            await viewer.send_json({"t": "live", "id": "s1", "phase": "b"})
            assert await receive(writer, "live", timeout=0.3) is None
            await send_op(writer, "w1", {"op": "add", "strokes": [stroke("w1")]})
            assert (await receive(viewer, "op"))["op"]["strokes"][0]["id"] == "w1"
            for ws in (writer, viewer):
                await ws.close()

    run(main())


class PerUser(DefaultPolicy):
    protected_data_keys = frozenset({"score"})

    def can_open(self, who, board_id, meta):
        return who.local or (who.id is not None and board_id.startswith(f"u{who.id}-"))

    def can_create(self, who, board_id, spec):
        return self.can_open(who, board_id, None)

    def can_edit_meta(self, who, meta, patch):
        return True


def test_policy_decides_open_create_and_protected_data(tmp_path):
    async def main():
        async with serve(tmp_path, policy=PerUser(), authenticate=remote("42")) as (client, hub):
            ws, reply = await hello(client, "u7-q1", {})
            assert reply == {"t": "error", "reason": "denied"}
            await ws.close()
            ws, init = await hello(client, "u42-q1", {"data": {"score": 0}})
            assert init["t"] == "init" and init["caps"]["meta"] is True and init["caps"]["unlock"] is False
            # 受保护的键只能由服务端修改
            ack = await send_op(ws, "c1", {"op": "meta", "meta": {"data": {"score": 10}}})
            assert ack["rejected"] == "denied"
            ok = await send_op(ws, "c2", {"op": "meta", "meta": {"data": {"note": "看过"}}})
            assert ok["op"]["meta"]["data"] == {"score": 0, "note": "看过"}
            # 服务端修改不受限制，连接收到 meta 操作
            meta = await hub.edit_meta("u42-q1", {"data": {"score": 7, "note": None}})
            assert meta["data"] == {"score": 7}
            got = await receive(ws, "op")
            assert got["op"]["op"] == "meta" and got["op"]["meta"]["data"] == {"score": 7}
            # 没有权限的白板也不能靠 op 的 board 字段写进去
            await hub.create_board("u7-q2", {})
            ack = await send_op(ws, "c3", {"op": "add", "strokes": [stroke("s")]}, board="u7-q2")
            assert ack["rejected"] == "denied"
            await ws.close()

    run(main())


def test_an_operation_on_many_strokes_is_applied_whole(tmp_path):
    """一条操作里有多少笔就算多少笔：清空后撤销、挪一大片、删除，都不许截断。旧页面不会自己分批。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            many = [stroke(f"s{i}") for i in range(6000)]
            for cid, kind in (("c1", "add"), ("c2", "restore")):
                ack = await send_op(ws, cid, {"op": kind, "strokes": many})
                assert "rejected" not in ack and len(ack["op"]["strokes"]) == 6000
                if kind == "add":
                    await send_op(ws, "clear", {"op": "clear"})
            moved = [{**one, "p": [v + 1 for v in one["p"]]} for one in many]
            assert len((await send_op(ws, "c3", {"op": "update", "strokes": moved}))["op"]["strokes"]) == 6000
            masks = [{"id": one["id"], "m": [[2, 0, 0, 5, 5]]} for one in many]
            assert len((await send_op(ws, "c4", {"op": "mask", "masks": masks}))["op"]["masks"]) == 6000
            assert len(await hub.strokes("q")) == 6000
            await send_op(ws, "c5", {"op": "remove", "ids": [one["id"] for one in many]})
            assert await hub.strokes("q") == []
            await ws.close()

    run(main())


class Follower(DefaultPolicy):
    """只能打开 ``now`` 那一块；``late`` 是换走之后还收不收。"""

    def __init__(self, late):
        self.now, self.late = "q1", late

    def can_open(self, who, board_id, meta):
        return board_id == self.now

    def can_deliver_late(self, who, board_id, meta):
        return self.late


def test_late_ink_is_refused_unless_the_policy_takes_it(tmp_path):
    """换走之后才送到的笔迹：默认的规则不收，嵌入的站点升级之后不会多放行什么。"""
    assert DefaultPolicy().can_deliver_late(None, "q1", {}) is False

    async def main(late):
        policy = Follower(late)
        async with serve(tmp_path / str(late), policy=policy) as (client, hub):
            ws, _ = await hello(client, "q1", {})
            await hub.create_board("q2", {})
            policy.now = "q2"
            ack = await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]}, board="q1")
            # 正显示的那块按规则不许再打开了，但它就是这条连接当前的白板
            assert "rejected" not in ack
            await ws.send_json({"t": "open", "board": "q2"})
            await receive(ws, "init")
            ack = await send_op(ws, "c2", {"op": "add", "strokes": [stroke("t")]}, board="q1")
            assert ack.get("rejected") == (None if late else "denied")
            assert [s["id"] for s in await hub.strokes("q1")] == (["s", "t"] if late else ["s"])
            await ws.close()

    run(main(False))
    run(main(True))


def test_a_read_only_connection_cannot_deliver_late(tmp_path):
    async def main():
        policy = Follower(True)
        async with serve(tmp_path, policy=policy) as (client, hub):
            ws, init = await hello(client, "q1", {}, readonly=True)
            await hub.create_board("q2", {})
            policy.now = "q2"
            await ws.send_json({"t": "open", "board": "q2", "readonly": True})
            await receive(ws, "init")
            msg = {"t": "op", "cid": "c1", "board": "q1", "epoch": init["epoch"]}
            await ws.send_json({**msg, "op": {"op": "add", "strokes": [stroke("s")]}})
            assert (await receive(ws, "ack"))["rejected"] == "denied"
            await ws.close()

    run(main())


def test_default_policy_limits_remote_meta_and_creation_rate(tmp_path):
    class Tight(DefaultPolicy):
        def create_limit(self, who):
            return None if who.local else (2, 60.0)

    async def main():
        async with serve(tmp_path, policy=Tight(), authenticate=remote()) as (client, _hub):
            for index in (1, 2):
                ws, init = await hello(client, f"q{index}", {})
                assert init["caps"] == {"write": True, "clear": True, "meta": False, "unlock": False}
                await ws.close()
            ws, reply = await hello(client, "q3", {})
            assert reply == {"t": "error", "reason": "rate"}
            await ws.close()
            ws, init = await hello(client, "q1", {})  # 已有的照样能打开
            assert init["t"] == "init"
            ack = await send_op(ws, "c1", {"op": "meta", "meta": {"name": "改名"}})
            assert ack["rejected"] == "denied"
            await ws.close()

    run(main())


def test_version_and_space_errors(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws = await client.ws_connect("/ws")
            await ws.send_json({"t": "hello", "v": 3, "client": "pad-one", "board": "q"})
            assert await ws.receive_json() == {"t": "error", "reason": "version", "supported": [2]}
            await ws.close()
            ws = await client.ws_connect("/ws")
            await ws.send_json({"t": "hello", "client": "pad-one", "board": "q"})  # 1.0.x
            assert (await ws.receive_json())["reason"] == "version"
            await ws.close()
            ws, reply = await hello(client, "q", {}, space="other")
            assert reply == {"t": "error", "reason": "space"}
            await ws.close()

    run(main())


def test_delete_tells_viewers_and_later_ops_are_rejected(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            assert await hub.delete_board("q")
            assert (await receive(ws, "deleted"))["board"] == "q"
            ack = await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            assert ack["rejected"] == "deleted"
            await hub.flush()
            assert not (tmp_path / "data" / "boards" / "q.wbz").exists()
            await ws.close()

    run(main())


def test_ping_and_extension_messages(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            seen = []

            async def echo(conn, msg):
                seen.append(msg["x"])
                await conn.send({"t": "qb.echo", "x": msg["x"]})

            hub.register("qb.echo", echo)
            ws, _ = await hello(client, "q", {})
            await ws.send_json({"t": "ping", "ts": 5})
            assert (await receive(ws, "pong"))["ts"] == 5
            await ws.send_json({"t": "qb.echo", "x": 1})
            assert (await receive(ws, "qb.echo"))["x"] == 1 and seen == [1]
            await ws.send_json({"t": "unknown"})
            await ws.close()

    run(main())


def test_events_fire(tmp_path):
    async def main():
        async with serve(tmp_path, autosave=0.05) as (client, hub):
            events = []
            hub.on("created", lambda b, m: events.append(("created", b)))
            hub.on("changed", lambda b, m, op: events.append(("changed", b, op["op"])))
            hub.on("saved", lambda b, m: events.append(("saved", b)))
            hub.on("deleted", lambda b, m: events.append(("deleted", b)))
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            for _ in range(50):
                if ("saved", "q") in events:
                    break
                await asyncio.sleep(0.05)
            await hub.delete_board("q")
            assert events[0] == ("created", "q") and ("changed", "q", "add") in events
            assert ("saved", "q") in events and events[-1] == ("deleted", "q")
            await ws.close()

    run(main())


def test_caps_follow_refresh(tmp_path):
    class Switchable(DefaultPolicy):
        writable = True

        def can_write(self, who, meta):
            return self.writable

    async def main():
        policy = Switchable()
        async with serve(tmp_path, policy=policy, authenticate=remote()) as (client, hub):
            ws, init = await hello(client, "q", {})
            assert init["caps"]["write"] is True
            policy.writable = False
            await hub.refresh()
            assert (await receive(ws, "caps"))["caps"]["write"] is False
            assert (await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]}))["rejected"] == "denied"
            await ws.close()

    run(main())


def test_local_helper_is_used_by_default(tmp_path):
    assert local(None).local is True


def test_update_replaces_strokes_in_place_and_is_safe_to_repeat(tmp_path):
    """update：拿新的整笔数据换掉已有的笔画（套索移动、缩放用它），保留原来的顺序 n。
    给的是结果不是增量，重发一遍（例如重连后）不会挪两次。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            a, init = await hello(client, "q", {}, client_id="pad-aaa")
            b, _ = await hello(client, "q", {}, client_id="pad-bbb")
            await send_op(a, "c1", {"op": "add", "strokes": [stroke("s1"), stroke("s2", x=50)]})
            await receive(b, "op")

            moved = dict(stroke("s1", x=200), w=6.0)
            ack = await send_op(a, "c2", {"op": "update", "strokes": [moved, stroke("missing", x=9)]})
            assert ack["op"]["op"] == "update"
            assert [s["id"] for s in ack["op"]["strokes"]] == ["s1"]  # 不存在的 id 不管
            assert ack["op"]["strokes"][0]["n"] == 0  # 顺序不变
            got = await receive(b, "op")
            assert got["op"]["strokes"][0]["p"][0] == 200 and got["op"]["strokes"][0]["w"] == 6.0

            again = await send_op(a, "c3", {"op": "update", "strokes": [moved]})
            assert "op" not in again and "rejected" not in again  # 没变化：不记录也不算拒绝

            bad = await send_op(a, "c4", {"op": "update", "strokes": [{"id": "s1", "p": "x"}]})
            assert bad.get("rejected") == "invalid"

            stored = {s["id"]: s for s in await hub.strokes("q")}
            assert stored["s1"]["p"][0] == 200 and stored["s2"]["p"][0] == 50
            assert [s["id"] for s in await hub.strokes("q")] == ["s1", "s2"]  # 层叠顺序没变

            await b.close()
            c, sync = await hello(client, "q", {}, client_id="pad-bbb", since=0, epoch=init["epoch"])
            assert [op["op"] for op in sync["ops"]] == ["add", "update"]
            for ws in (a, c):
                await ws.close()

    run(main())


def test_every_connection_gets_acks_and_ops_in_the_order_they_were_applied(tmp_path):
    """两台同时改一个东西：后一步的回执不能赶在前一步的广播前面，不然那台设备停在前一步的样子上。"""

    async def main():
        async with serve(tmp_path) as (client, _hub):
            names = ["pad-aaa", "pad-bbb", "pad-ccc"]
            pads = [(await hello(client, "q", {}, client_id=name))[0] for name in names]
            await send_op(pads[0], "c0", {"op": "add", "strokes": [stroke("s1")]})
            for ws in pads[1:]:
                assert await receive(ws, "op")
            rounds = 30
            for i in range(rounds):
                for ws, name in zip(pads, names):
                    moved = {**stroke("s1"), "w": 1 + i + names.index(name) / 10}  # 每次都不一样，不然不算改动
                    await ws.send_json({"t": "op", "cid": f"{name}-{i}", "op": {"op": "update", "strokes": [moved]}})
            for ws in pads:
                seen = []
                while len(seen) < rounds * len(pads):
                    msg = await ws.receive_json(timeout=5)
                    if msg["t"] == "ack":
                        seen.append(msg["seq"])
                    elif msg["t"] == "op":
                        seen.append(msg["op"]["seq"])
                assert seen == sorted(seen)
                await ws.close()

    run(main())


def test_a_device_that_stopped_reading_does_not_hold_up_the_others(tmp_path):
    """iPad 睡着了，发给它的东西堆着：Mac 照常写，心跳照常有回应，另一台照常收到。"""

    async def main():
        async with serve(tmp_path) as (client, _hub):
            asleep, _ = await hello(client, "q", {}, client_id="pad-asleep")
            mac, _ = await hello(client, "q", {}, client_id="mac-one")
            other, _ = await hello(client, "q", {}, client_id="pad-other")
            # asleep 从这里起一条也不读。这些加起来装满它的收发缓冲
            chunk, count = "x" * 1_000_000, 24

            async def write():
                for i in range(count):
                    await mac.send_json({"t": "live", "i": i, "fill": chunk})
                await mac.send_json({"t": "ping", "ts": 7})

            async def read():
                got = 0
                while got < count:
                    got += (await other.receive_json())["t"] == "live"

            await asyncio.wait_for(asyncio.gather(write(), read()), 8)
            assert (await receive(mac, "pong", timeout=3))["ts"] == 7
            assert (await send_op(mac, "c1", {"op": "add", "strokes": [stroke("s1")]}))["seq"] == 1
            assert (await receive(other, "op", timeout=3))["op"]["seq"] == 1

            # 醒了，连接还在：堆着的一条不少，顺序不变
            seen = []
            while True:
                message = await asyncio.wait_for(asleep.receive_json(), 5)
                if message["t"] == "live":
                    seen.append(message["i"])
                elif message["t"] == "op":
                    break
            assert seen == list(range(count)) and message["op"]["seq"] == 1

    run(main())
