"""两台设备改了同一个文字框（inksync.textmerge）、同一个操作到了两次（Hub._seen）。

规则见 docs/protocol.zh-CN.md「合并文字框」；页面上的样子在 tests/e2e/test_offline_text.py。
"""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path

import pytest
from helpers import hello, receive, send_op, serve, stroke

from inksync import hub as hub_module
from inksync import models, textmerge

VECTORS = Path(__file__).parent / "fixtures" / "textmerge.json"
OLD = "买牛奶"


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 60))  # 等的那条消息一直不来时算失败，不卡住


def text(words, box=(10, 20, 210, 60), stroke_id="x", **fields):
    x0, y0, x1, y1 = box
    one = {"id": stroke_id, "tool": "text", "color": "#000000", "w": 1.0, "p": [x0, y0, 0.0, x1, y1, 0.0], "dev": ""}
    return {**one, "x": words, "fs": 18.0, **fields}


def merge(base, cur, mine):
    return textmerge.merge_text(text(base), text(cur), text(mine))[0]


@pytest.mark.parametrize(
    "base, cur, mine, want",
    [
        # 032 里定的例子
        (OLD, "买两盒牛奶", "买牛奶和鸡蛋", "买两盒牛奶和鸡蛋"),
        (OLD, "买两盒牛奶", "买三盒牛奶", "买两盒三盒牛奶"),
        # 只有一边改了
        (OLD, OLD, "买鸡蛋", "买鸡蛋"),
        (OLD, "买鸡蛋", OLD, "买鸡蛋"),
        # 改得一样；一段是另一段的开头（回执丢了重发）
        (OLD, "买两盒牛奶", "买两盒牛奶", "买两盒牛奶"),
        (OLD, "买牛奶第一", "买牛奶第一第二", "买牛奶第一第二"),
        (OLD, "买牛奶第一第二", "买牛奶第一", "买牛奶第一第二"),
        # 整个改写：两边的都在，各自连着
        (OLD, "去超市", "第一第二", "去超市第一第二"),
        ("一二三", "甲一乙三丙", "123", "甲乙丙123"),
        # 删掉的不回来，写在删掉的那段中间的留下
        ("一二三四", "一四", "一二新三四", "一新四"),
        ("", "", "字", "字"),
        ("👨‍👩‍👧好", "👨‍👩‍👧很好", "👨‍👩‍👧好啊", "👨‍👩‍👧很好啊"),
    ],
)
def test_words(base, cur, mine, want):
    assert merge(base, cur, mine) == want


def test_bold_follows_its_words():
    base = text("一二三", b=[0, 1])
    words, bold = textmerge.merge_text(base, text("新一二三", b=[0, 2]), text("一二三四", b=[2, 4]))
    assert (words, bold) == ("新一二三四", [0, 1, 3, 5])
    # 表情在网页里占两个位置
    words, bold = textmerge.merge_text(text("😀一二", b=[2, 3]), text("😀一二三", b=[2, 3]), text("😀😀一二", b=[4, 5]))
    assert (words, bold) == ("😀😀一二三", [4, 5])


def test_each_field_on_its_own():
    base = text(OLD, br=[2])
    cur = {**text("买两盒牛奶", box=(100, 20, 300, 60)), "n": 4, "color": "#ff0000"}
    mine = text(OLD, box=(10, 20, 250, 60), fs=30.0, b=[0, 1])
    got = textmerge.merge_box(base, cur, mine)
    assert got == {**text("买两盒牛奶", box=(100, 20, 340, 60), fs=30.0, b=[0, 1]), "n": 4, "color": "#ff0000"}
    # 位置是一项：两台拖到两个地方，用后到的那个地方，不会横着用这台的、竖着用那台的
    down, right = text(OLD, box=(10, 200, 210, 240)), text(OLD, box=(300, 20, 500, 60))
    assert textmerge.merge_box(text(OLD), right, down)["p"] == down["p"]
    # 自动换行的位置：和谁排得一样用谁的，都不一样就不带
    assert textmerge.merge_box(base, base, text("买鸡蛋", br=[1]))["br"] == [1]
    assert textmerge.merge_box(base, text("买两盒牛奶", br=[3]), base)["br"] == [3]
    assert "br" not in textmerge.merge_box(base, text("买两盒牛奶", br=[3]), text("买牛奶啊", br=[3]))


def test_line_spacing_is_a_part_of_its_own():
    """一台接着写、另一台换了颜色：行距留着；两边都没碰行距时，后到的那份不带它也不会把它弄丢。"""
    ruled = text(OLD, lh=25.5)
    got = textmerge.merge_box(ruled, {**ruled, "color": "#ff0000"}, text("买牛奶\n和鸡蛋", lh=25.5))
    assert got == {**ruled, "color": "#ff0000", "x": "买牛奶\n和鸡蛋"}
    old_page = textmerge.merge_box(text(OLD), ruled, text("买鸡蛋"))  # 旧页面看不见行距：改之前、改之后都没有
    assert old_page["lh"] == 25.5 and old_page["x"] == "买鸡蛋"
    assert "lh" not in textmerge.merge_box(ruled, ruled, text(OLD))
    assert not textmerge.same_box(ruled, text(OLD)) and textmerge.same_box(ruled, text(OLD, lh=25.50001))


def test_a_very_different_text_keeps_every_word(monkeypatch):
    monkeypatch.setattr(textmerge, "MAX_EDITS", 5)
    base, cur, mine = "头一二三四五六尾", "头甲乙丙丁戊己尾", "头子丑寅卯辰巳尾"
    assert merge(base, cur, mine) == "头甲乙丙丁戊己子丑寅卯辰巳尾"


def cases():
    """随机的三份框；同样的种子每次一样。"""
    rng = random.Random(33)
    for _ in range(120):
        letters = rng.choice(["ab", "一二三四", "a😀\n字"])

        def words(most):
            return "".join(rng.choice(letters) for _ in range(rng.randint(0, most)))

        def edited(box):
            one = {**box, "p": list(box["p"])}
            for _ in range(rng.randint(0, 3)):
                chars = list(one["x"])
                at = rng.randint(0, len(chars))
                chars[at : at + rng.randint(0, 3)] = words(4)
                one["x"] = "".join(chars)
            size = len(one["x"].encode("utf-16-le")) // 2
            one.pop("b", None)
            if size and rng.random() < 0.5:
                start = rng.randrange(size)
                one["b"] = [start, rng.randint(start + 1, size)]
            if rng.random() < 0.3:
                one["p"] = [v + rng.choice([0, 0, 16]) for v in one["p"][:2]] + [0.0, *one["p"][3:]]
            if rng.random() < 0.3:
                one["fs"] = rng.choice([18.0, 24.0])
            if rng.random() < 0.3:
                one["color"] = rng.choice(["#000000", "#ff0000"])
            if rng.random() < 0.3:
                one["lh"] = rng.choice([25.5, 40.0, None])
                if one["lh"] is None:
                    del one["lh"]
            return one

        base = edited(text(words(8), box=(0, 0, 400, 400)))
        yield base, edited(base), edited(base)
    # 真的走过的样子：先校验（粗体按 UTF-16 数，半个表情换成「�」），再合并
    half = "\ud83d"
    for boxes in (
        (("a😀字", [1, 3]), ("a😀😀字", [1, 5]), ("a😀字和", [3, 5])),
        (("😀😀", [2, 4]), ("😀甲😀", [2, 5]), ("乙😀😀", [3, 5])),
        ((f"字{half}尾", [1, 2]), (f"字{half}尾一", [1, 2]), (f"字{half}二尾", [1, 3])),
        (("字😀尾", None), ("字尾", [0, 2]), ("字😀😀尾", [1, 5])),
        (("一二", [0, 2]), (f"一{half}二", [0, 3]), ("一😀二", [0, 4])),
    ):
        yield tuple(models.sanitize_stroke(text(x, **({"b": bold} if bold else {}))) for x, bold in boxes)


def test_the_page_merges_the_same_way():
    """网页那份实现（tests/js/textmerge.test.mjs）也照这份数据检查。算法改了之后重新生成：
    ``python packages/inksync/tests/test_textmerge.py``。"""
    saved = json.loads(VECTORS.read_text("utf-8"))
    made = [[*case, textmerge.merge_box(*case)] for case in cases()]
    assert made == saved
    for *_, merged in made:
        assert models.sanitize_stroke(merged).get("b", []) == merged.get("b", []), "合出来的粗体位置不对"


@pytest.mark.parametrize("seed", range(20))
def test_nothing_written_is_lost_and_nothing_deleted_returns(seed):
    """每个字都不一样，一眼能对账：两边写的都在，任何一边删掉的都不在，两边各自的先后不变。"""
    rng = random.Random(seed)
    pool = iter(range(0x4E00, 0x9000))
    fresh = lambda most: "".join(chr(next(pool)) for _ in range(rng.randint(0, most)))  # noqa: E731

    def edit(words):
        for _ in range(rng.randint(0, 4)):
            at = rng.randint(0, len(words))
            words = words[:at] + fresh(3) + words[at + rng.randint(0, 3) :]
        return words

    for _ in range(50):
        base = fresh(12)
        cur, mine = edit(base), edit(base)
        got = merge(base, cur, mine)
        want = {c for c in base if c in cur and c in mine} | (set(cur) | set(mine)) - set(base)
        assert set(got) == want and len(got) == len(want)
        for side in (cur, mine):
            kept = [c for c in side if c in want]
            assert [c for c in got if c in side] == kept
        assert merge(cur, got, cur) == got and merge(mine, got, mine) == got


# ----------------------------------------------------------------- 经过服务端


async def edit_box(ws, cid, one, base, board=None):
    message = {"t": "op", "cid": cid, "op": {"op": "update", "strokes": [one]}, "base": {"x": base}}
    await ws.send_json({**message, "board": board} if board else message)
    return await receive(ws, "ack")


def test_both_edits_end_up_in_one_box(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            a, _ = await hello(client, "q", {}, client_id="pad-aaa")
            b, _ = await hello(client, "q", {}, client_id="pad-bbb")
            await send_op(a, "a1", {"op": "add", "strokes": [text(OLD), stroke("s")]})
            ack = await edit_box(a, "a2", text("买两盒牛奶"), text(OLD))
            assert "boxes" not in ack  # 和发出去的一样，不用告诉
            ack = await edit_box(b, "b1", text("买牛奶和鸡蛋"), text(OLD))
            assert ack["boxes"]["x"]["x"] == ack["op"]["strokes"][0]["x"] == "买两盒牛奶和鸡蛋"
            got = await receive(a, "op")
            assert got["op"] == ack["op"]
            # 只挪了框，字已经是别人改过的：结果是现在的字、新的位置
            ack = await edit_box(b, "b2", text("买牛奶和鸡蛋", box=(50, 50, 250, 90)), text("买牛奶和鸡蛋"))
            assert ack["boxes"]["x"]["p"][0] == 50 and ack["boxes"]["x"]["x"] == "买两盒牛奶和鸡蛋"
            # 什么都没改：不广播，但告诉它现在的样子
            ack = await edit_box(b, "b3", text(OLD), text(OLD))
            assert "op" not in ack and ack["boxes"]["x"]["x"] == "买两盒牛奶和鸡蛋"
            assert len(await hub.strokes("q")) == 2
            await a.close()
            await b.close()

    run(main())


def test_deleting_and_editing_at_the_same_time(tmp_path):
    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})

            async def words():
                return [(s["x"], s["n"]) for s in await hub.strokes("q")]

            async def remove(cid, base):
                await ws.send_json({"t": "op", "cid": cid, "op": {"op": "remove", "ids": ["x", "s"]}, "base": base})
                return await receive(ws, "ack")

            await send_op(ws, "c1", {"op": "add", "strokes": [text(OLD)]})
            await send_op(ws, "c2", {"op": "add", "strokes": [stroke("s")]})
            # 删的时候不知道别人改过：框留下，同一条里别的照删
            await edit_box(ws, "c3", text("买两盒牛奶"), text(OLD))
            ack = await remove("c4", {"x": text(OLD)})
            assert ack["op"]["ids"] == ["s"] and ack["boxes"]["x"]["x"] == "买两盒牛奶"
            assert await words() == [("买两盒牛奶", 0)]
            # 知道的（存盘时坐标取整不算改过）：删掉
            assert "boxes" not in await remove("c5", {"x": text("买两盒牛奶", box=(10.05, 20, 210, 60))})
            assert await words() == []
            # 改的时候不知道别人删了：框回来，还在原来那一层；没真改的不回来
            ack = await edit_box(ws, "c6", text(OLD, n=0), text(OLD))
            assert ack["boxes"] == {"x": None} and await words() == []
            await send_op(ws, "c7", {"op": "add", "strokes": [text("上面的", stroke_id="y")]})
            ack = await edit_box(ws, "c8", text(OLD, box=(90, 20, 290, 60), n=0), text(OLD))
            assert "boxes" not in ack and ack["op"]["op"] == "add"
            assert await words() == [(OLD, 0), ("上面的", 2)]
            await ws.close()

    run(main())


@pytest.mark.parametrize("base", [None, "x", [], {}, {"x": None}, {"x": stroke("x")}, {"x": text(OLD, stroke_id="y")}])
def test_an_old_page_or_a_malformed_base_changes_nothing(tmp_path, base):
    """旧页面不带 base，照以前的规矩：后送到的算数，框没了就不管。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, init = await hello(client, "q", {})
            assert "applied" not in init
            await send_op(ws, "c1", {"op": "add", "strokes": [text("买两盒牛奶")]})
            for index, one in enumerate((text("买牛奶和鸡蛋"), text("没有的", stroke_id="gone"))):
                op = {"op": "update", "strokes": [one]}
                await ws.send_json({"t": "op", "cid": f"u{index}", "op": op, "base": base})
                ack = await receive(ws, "ack")
                assert "rejected" not in ack and "boxes" not in ack
            assert [s["x"] for s in await hub.strokes("q")] == ["买牛奶和鸡蛋"]
            await ws.close()

    run(main())


def test_words_that_no_longer_fit_stay_on_the_device(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "MAX_TEXT_CHARS", 6)

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [text(OLD)]})
            await edit_box(ws, "c2", text("买两盒牛奶"), text(OLD))
            ack = await edit_box(ws, "c3", text("买牛奶鸡蛋"), text(OLD))
            assert ack["rejected"] == "error"
            assert [s["x"] for s in await hub.strokes("q")] == ["买两盒牛奶"]
            await ws.close()

    run(main())


def test_the_same_operation_twice_counts_once(tmp_path):
    """回执没到、或者换白板时客户端重发：同一个编号只做一次，不管中间发生了什么。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            a, _ = await hello(client, "q", {}, client_id="pad-aaa", pending=[])
            b, _ = await hello(client, "q", {}, client_id="pad-bbb", pending=[])
            await send_op(b, "b0", {"op": "clear"})  # 本来就是空的，也算做过
            await send_op(a, "a1", {"op": "add", "strokes": [stroke("mine")]})
            await send_op(b, "b1", {"op": "remove", "ids": ["mine"]})
            await send_op(b, "b2", {"op": "add", "strokes": [stroke("new")]})
            for cid, op in (("b0", {"op": "clear"}), ("a1", {"op": "add", "strokes": [stroke("mine")]})):
                ack = await send_op(b, cid, op)
                assert "rejected" not in ack and "op" not in ack
                assert ack["seq"] == 0, "重发的回执不能说「到这一步都有了」：别人的改动可能还在路上"
            assert [s["id"] for s in await hub.strokes("q")] == ["new"]
            # 没收下的不算，改好了还能再来
            assert (await send_op(a, "a2", {"op": "add", "strokes": "坏的"}))["rejected"] == "invalid"
            assert "op" in await send_op(a, "a2", {"op": "add", "strokes": [stroke("again")]})
            await a.close()
            await b.close()

    run(main())


def test_an_old_page_may_send_its_queue_twice_on_one_connection(tmp_path):
    """1.3 和更早的页面（不带 pending）白板内容没传到就开始发，传到后把整个队列按顺序再发一遍：第二遍算数。
    换了连接就不行，那是回执丢了。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c0", {"op": "add", "strokes": [stroke("s", 0)]})
            ws, _ = await hello(client, "q", None)
            first, second = ({"op": "update", "strokes": [stroke("s", x)]} for x in (100, 200))
            for cid, op in (("c2", second), ("c1", first), ("c2", second)):
                assert "op" in await send_op(ws, cid, op)
            assert [s["p"][0] for s in await hub.strokes("q")] == [200]
            ws, _ = await hello(client, "q", None)
            assert "op" not in await send_op(ws, "c1", first)
            assert [s["p"][0] for s in await hub.strokes("q")] == [200]

    run(main())


def test_an_edit_split_in_two_reaches_its_sender_whole(tmp_path):
    """一起挪两个框，其中一个别人改过、一个别人删了：服务端做成两个操作。发来的那台按 seq 一个不缺。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            ws, _ = await hello(client, "q", {}, pending=[])
            await send_op(ws, "c1", {"op": "add", "strokes": [text(OLD), text(OLD, stroke_id="y")]})
            await send_op(ws, "c2", {"op": "remove", "ids": ["y"]})
            moved = {"box": (90, 20, 290, 60)}
            op = {"op": "update", "strokes": [text(OLD, **moved), text(OLD, stroke_id="y", **moved)]}
            await ws.send_json(
                {"t": "op", "cid": "c3", "op": op, "base": {"x": text(OLD), "y": text(OLD, stroke_id="y")}}
            )
            first, ack = await ws.receive_json(), await ws.receive_json()
            assert (first["t"], first["op"]["op"], first["op"]["seq"], first["src"]) == ("op", "update", 3, "pad-one")
            assert (ack["t"], ack["op"]["op"], ack["seq"]) == ("ack", "add", 4) and "boxes" not in ack
            assert [s["p"][0] for s in await hub.strokes("q")] == [90, 90]
            await ws.close()

    run(main())


def test_a_reconnecting_client_learns_what_was_applied(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_module, "APPLIED_HISTORY", 4)

    async def main():
        async with serve(tmp_path) as (client, _hub):
            ws, _ = await hello(client, "q", {})
            await send_op(ws, "c1", {"op": "add", "strokes": [stroke("s")]})
            await send_op(ws, "c2", {"op": "nonsense"})  # 不收的不算
            await ws.close()
            ws, init = await hello(client, "q", None, pending=["c1", "c2", "new", 7, None])
            assert init["applied"] == ["c1"] and init["server"]["run"]
            # 同一条连接上换白板也一样；并进来的几步跟着算收过，只认自己的：这个客户端编的，或者说过由它来发的
            covers = ["pad-one-3", "new", "someone-else", 7]
            await ws.send_json({"t": "op", "cid": "c5", "op": {"op": "clear"}, "covers": covers})
            pending = ["pad-one-3", "new", "someone-else", "c5", "c6"]
            await ws.send_json({"t": "open", "board": "q", "pending": pending})
            assert (await receive(ws, "init"))["applied"] == ["pad-one-3", "new", "c5"]
            # 只记最近的
            for index in range(4):
                await send_op(ws, f"d{index}", {"op": "add", "strokes": [stroke(f"t{index}")]})
            await ws.close()
            ws, init = await hello(client, "q", None, pending=["c1", "d0", "d3"])
            assert init["applied"] == ["d0", "d3"]
            await ws.close()

    run(main())


def test_an_old_connection_cannot_undo_what_came_after(tmp_path):
    """断网时写进旧连接的，过一会儿才到：客户端已经在新连接上重发，旧的那份不算；旧连接送到的别的改动，
    新连接也收得到。"""

    async def main():
        async with serve(tmp_path) as (client, hub):
            old, _ = await hello(client, "q", {})
            await send_op(old, "c1", {"op": "add", "strokes": [text(OLD)]})
            new, init = await hello(client, "q", None, pending=["c2", "c3"])
            assert init["applied"] == []
            assert (await edit_box(old, "c2", text("第一"), text(OLD)))["rejected"] == "stale"
            assert [s["x"] for s in await hub.strokes("q")] == [OLD]
            await edit_box(new, "c3", text("第一第二"), text(OLD))
            await edit_box(old, "c3", text("第一第二"), text(OLD))
            assert [s["x"] for s in await hub.strokes("q")] == ["第一第二"]
            await send_op(old, "c9", {"op": "add", "strokes": [stroke("s")]})
            assert (await receive(new, "op"))["op"]["strokes"][0]["id"] == "s"
            await old.close()
            await new.close()

    run(main())


if __name__ == "__main__":
    VECTORS.parent.mkdir(exist_ok=True)
    rows = [json.dumps([*case, textmerge.merge_box(*case)], ensure_ascii=False) for case in cases()]
    VECTORS.write_text("[\n" + ",\n".join(rows) + "\n]\n", "utf-8")
