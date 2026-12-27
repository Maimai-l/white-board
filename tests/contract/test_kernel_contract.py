"""同步内核的契约（接口见 seams.py，来由见 docs/backlog/034-decoupling.md 的接缝表）。

``xfail(strict=True)`` 的是现在的实现还没做到的，理由里写着归哪一条。修好以后那条会变成 XPASS，
也就是红的：把标记去掉，它就从此守着这条契约。
"""

from __future__ import annotations

import asyncio
import copy
import shutil
import time

import ink
import pytest
from ink import CLEAR, add, by_id, mask, remove, rename, restore, stroke, tag, text, update
from seams import Events

B = "b1"
VALUES = "034 同步内核「只传值，不给活对象」：交出去的就是内存里那一份（第 11 条）"


def todo(reason, raises=AssertionError):
    return pytest.mark.xfail(strict=True, reason=reason, raises=raises)


def run(scenario):
    return asyncio.run(asyncio.wait_for(scenario, 30))


async def content(kernel, board=B):
    snap = await kernel.snapshot(board)
    return copy.deepcopy((snap.meta["name"], snap.strokes))


async def ids(kernel, board=B):
    return [one["id"] for one in (await kernel.snapshot(board)).strokes]


async def opened(adapter, root, *strokes, **options):
    kernel = adapter.open_kernel(root, **options)
    await kernel.open(B, {})
    if strokes:
        await kernel.apply(B, "setup", add(*(copy.deepcopy(one) for one in strokes)))
    return kernel


# ------------------------------------------------------------ 打开、应用、补发

EVERY_KIND = [
    add(stroke("c", 30), text("t", "买牛奶")),
    update(stroke("a", 100)),
    mask("b", [5, 0, 0, 20, 0]),
    tag({"id": "a", "grp": "g1"}, {"id": "b", "grp": "g1", "lock": 1}),
    tag({"id": "b", "lock": None}),
    remove("c"),
    restore(stroke("c", 30, n=2)),
    rename("线性代数"),
]


def test_a_board_that_does_not_exist_is_only_made_when_asked(adapter, tmp_path):
    async def scenario():
        kernel = adapter.open_kernel(tmp_path)
        assert await kernel.open("nope") is None and await kernel.boards() == {}
        made = await kernel.open(B, {"name": "一", "canvas": {"mode": "fixed", "width": 800, "height": 600}})
        assert made.meta["name"] == "一" and made.strokes == []
        again = await kernel.open(B, {"name": "二"})
        assert again.meta["name"] == "一" and list(await kernel.boards()) == [B]
        await kernel.close()

    run(scenario())


def test_every_kind_of_op_gets_the_next_seq_and_can_be_caught_up(adapter, tmp_path):
    """从第 n 步的快照出发，补上 n 之后的操作，得到的和现在一样；每一步都试。"""

    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), stroke("b", 10))
        start = await kernel.snapshot(B)
        for i, op in enumerate(EVERY_KIND):
            receipt = await kernel.apply(B, f"c{i}", op)
            assert (receipt.status, receipt.seq, receipt.op["seq"]) == ("applied", start.seq + i + 1, receipt.seq)
        now = await kernel.snapshot(B)
        for behind in range(len(EVERY_KIND) + 1):
            missed = await kernel.ops_since(B, start.epoch, start.seq + behind)
            assert [op["seq"] for op in missed] == list(range(start.seq + behind + 1, now.seq + 1))
        assert [one["id"] for one in now.strokes] == ["a", "b", "c", "t"]
        assert by_id(now.strokes)["a"]["p"] == stroke("a", 100)["p"]
        assert by_id(now.strokes)["b"]["m"] == [[5.0, 0.0, 0.0, 20.0, 0.0]]
        assert now.meta["name"] == "线性代数"
        await kernel.close()

    run(scenario())


def test_what_cannot_be_caught_up_says_so(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        now = await kernel.snapshot(B)
        assert await kernel.ops_since(B, now.epoch, now.seq) == []
        assert await kernel.ops_since(B, now.epoch, now.seq + 1) is None
        assert await kernel.ops_since(B, "other-epoch", now.seq) is None
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        after = await again.open(B)
        # 重开之后序号从头数：不能拿旧的序号当成接得上
        assert after.epoch != now.epoch and await again.ops_since(B, now.epoch, 0) is None
        await again.close()

    run(scenario())


def test_history_that_ran_out_is_not_passed_off_as_complete(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        start = await kernel.snapshot(B)
        for i in range(4100):
            await kernel.apply(B, f"c{i}", update(stroke("a", i + 1)))
        missed = await kernel.ops_since(B, start.epoch, start.seq)
        assert missed is None or [op["seq"] for op in missed] == list(range(start.seq + 1, start.seq + 4101))
        await kernel.close()

    run(scenario())


def test_ops_sent_at_the_same_time_are_put_in_one_order(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path)
        events = Events.of(kernel)
        receipts = await asyncio.gather(*(kernel.apply(B, f"c{i}", add(stroke(f"s{i}", i))) for i in range(40)))
        assert sorted(receipt.seq for receipt in receipts) == list(range(1, 41))
        assert [op["seq"] for _board, op in events.named("changed")] == list(range(1, 41))
        in_order = [receipt.op["strokes"][0]["id"] for receipt in sorted(receipts, key=lambda one: one.seq)]
        assert await ids(kernel) == in_order
        await kernel.close()

    run(scenario())


def test_ops_on_a_board_that_is_gone_are_refused_and_make_nothing(adapter, tmp_path):
    async def scenario():
        kernel = adapter.open_kernel(tmp_path)
        receipt = await kernel.apply("gone", "c1", add(stroke("a")))
        assert receipt.status == "rejected" and receipt.reason
        assert await kernel.boards() == {} and await kernel.snapshot("gone") is None
        await kernel.close()

    run(scenario())


def test_a_board_that_did_not_read_in_full_is_never_written_over(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a", points=200))
        await kernel.close()
        (path,) = [path for path in tmp_path.rglob("*") if path.is_file() and path.stem == B]
        path.write_bytes(path.read_bytes()[:-40])
        broken = path.read_bytes()
        again = adapter.open_kernel(tmp_path)
        snap = await again.open(B)
        assert snap.locked
        assert (await again.apply(B, "c1", add(stroke("b")))).status == "rejected"
        await again.close()
        assert path.read_bytes() == broken

    run(scenario())


# ------------------------------------------------------------ 同一个 cid 只生效一次

# (名字, 重发的操作, 两次之间别人做的)。重发的那次不该再改变任何东西
RESENT = [
    ("add", add(stroke("new")), remove("new")),
    ("restore", restore(stroke("new", n=7)), remove("new")),
    ("update", update(stroke("a", 100)), update(stroke("a", 200))),
    ("mask", mask("a", [5, 0, 0, 20, 0]), mask("a", [5, 0, 0, 20, 0, 40, 0])),
    ("tag", tag({"id": "a", "grp": "g1"}), tag({"id": "a", "grp": None})),
    ("remove", remove("a"), restore(stroke("a", n=0))),
    ("clear", CLEAR, add(stroke("theirs"))),
    ("meta", rename("我的"), rename("别人的")),
]


@pytest.mark.parametrize("name, op", [(name, op) for name, op, _between in RESENT])
def test_the_same_op_sent_twice_in_a_row_changes_nothing_more(adapter, tmp_path, name, op):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), stroke("b"))
        first = await kernel.apply(B, "mine", copy.deepcopy(op))
        before = await content(kernel)
        second = await kernel.apply(B, "mine", copy.deepcopy(op))
        assert first.status == "applied"
        # 重发是正常的，不能当成拒绝：客户端会以为没写上
        assert second.status != "rejected"
        assert await content(kernel) == before and (await kernel.snapshot(B)).seq == first.seq
        await kernel.close()

    run(scenario())


@pytest.mark.parametrize("name, op, between", RESENT)
def test_an_op_resent_later_does_not_undo_what_others_did_since(adapter, tmp_path, name, op, between):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), stroke("b"))
        await kernel.apply(B, "mine", copy.deepcopy(op))
        assert (await kernel.apply(B, "theirs", copy.deepcopy(between))).status == "applied"
        before = await content(kernel)
        await kernel.apply(B, "mine", copy.deepcopy(op))
        after = await content(kernel)
        await kernel.close()
        assert after == before

    run(scenario())


def test_a_cid_is_still_known_after_the_program_restarts(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        await kernel.apply(B, "mine", CLEAR)
        await kernel.apply(B, "theirs", add(stroke("theirs")))
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        await again.open(B)
        await again.apply(B, "mine", CLEAR)
        left = await ids(again)
        await again.close()
        assert left == ["theirs"]

    run(scenario())


# ------------------------------------------------------------ 整条接受或整条拒绝

BAD = stroke("bad")
BAD["p"] = [0.0, float("nan"), 1.0]


def at(where):
    """写在很远的地方的一笔。"""
    return {**stroke("far"), "p": [where, 0.0, 1.0, where, 9.0, 1.0]}


async def all_or_nothing(kernel, op, landed):
    """``landed(strokes)``：操作里的每一笔是不是都生效了。"""
    before = await content(kernel)
    receipt = await kernel.apply(B, "one", op)
    after = await content(kernel)
    await kernel.close()
    if receipt.status == "rejected":
        assert after == before
    else:
        assert landed(by_id(after[1])), "说收下了，其实只收了一部分"


@pytest.mark.parametrize(
    "op",
    [
        add(BAD),
        update({**BAD, "id": "a"}),
        {"op": "add"},
        {"op": "nonsense"},
        "不是操作",
        {"op": "meta", "meta": {"name": "新名字", "layers": [{"src": "http://elsewhere/x.png", "width": 5}]}},
        {"op": "meta", "meta": {"name": "新名字", "data": "不是对象"}},
        add(at(1e19)),
        add(at(-2e15)),
        update({**at(1e19), "id": "a"}),
        add({**text("far", "远"), "p": [1e19, 0, 0, 1e19, 9, 0]}),
        add({**stroke("rubbed"), "m": [[5, 0, 0, 1e19, 0]]}),
        mask("a", [5, 0, 0, 1e19, 0]),
        {"op": "mask", "masks": [{"id": "a", "m": [[5, 0, 0, 9, 9]]}, {"id": "a", "m": [[5, 0]]}]},
        {"op": "mask", "masks": [{"id": "a", "m": [[5, 0, 0, 9, 9], [-1, 0, 0, 9, 9]]}]},
        {"op": "tag"},
        tag({"id": "a", "grp": 5}),
        tag({"id": "a", "grp": "g1"}, {"id": "a", "lock": "yes"}),
        tag({"id": "a", "grp": "g1"}, {"grp": "g1"}),
    ],
)
def test_an_invalid_op_is_refused_and_changes_nothing(adapter, tmp_path, op):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        before = await content(kernel)
        receipt = await kernel.apply(B, "one", op)
        assert receipt.status == "rejected" and receipt.reason and receipt.op is None
        assert await content(kernel) == before
        await kernel.close()

    run(scenario())


def test_only_a_tag_changes_the_group_and_the_lock(adapter, tmp_path):
    """挪动、改字、擦、删了又撤销都不动它们，也不会带回更早的；重开以后还在。"""

    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), text("t", "字"))
        await kernel.apply(B, "c1", tag({"id": "a", "grp": "g1"}, {"id": "t", "grp": "g1", "lock": 1}, {"id": "no"}))
        await kernel.apply(B, "c2", update(stroke("a", 100, grp="old", lock=1), text("t", "改过的字")))
        now = by_id((await content(kernel))[1])
        assert now["a"]["p"][0] == 100 and (now["a"].get("grp"), now["a"].get("lock")) == ("g1", None)
        assert now["t"]["x"] == "改过的字" and (now["t"].get("grp"), now["t"].get("lock")) == ("g1", 1)
        # 旧版本的页面不认识这两项：撤销放回来的没有它们；没跟上别人取消分组的那台，放回来的还带着
        await kernel.apply(B, "c3", tag({"id": "a", "grp": None}))
        await kernel.apply(B, "c4", remove("a", "t"))
        await kernel.apply(B, "c5", restore(stroke("a", 100, n=0, grp="g1"), {**text("t", "改过的字"), "n": 1}))
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        now = by_id((await again.open(B)).strokes)
        await again.close()
        assert "grp" not in now["a"] and (now["t"]["grp"], now["t"]["lock"]) == ("g1", 1)

    run(scenario())


# 以后的版本才有的一种
CHART = {**stroke("chart"), "tool": "chart", "w": 400.5, "rows": [[1, None], {"甲": False}], "empty": []}


def test_what_this_version_does_not_know_keeps_every_field(adapter, tmp_path):
    """更早的页面挪它、撤销清空时，发来的没有它自己的字段：照原来的补，不存成钢笔。"""

    async def scenario():
        kernel = await opened(adapter, tmp_path, CHART)
        old = {key: value for key, value in stroke("chart", 100).items() if key != "tool"}
        await kernel.apply(B, "c1", update({**old, "tool": "chart"}))
        moved = {**CHART, "p": old["p"]}
        found = by_id((await content(kernel))[1])["chart"]
        assert {key: found.get(key) for key in moved} == moved
        await kernel.apply(B, "c2", CLEAR)
        await kernel.apply(B, "c3", restore({**old, "tool": "chart", "n": 0}))
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        found = by_id((await again.open(B)).strokes)["chart"]
        assert {key: found.get(key) for key in moved} == moved
        # 没有原来那份，补不出来
        receipt = await again.apply(B, "c4", restore({**old, "id": "other", "tool": "chart", "n": 1}))
        assert receipt.status == "rejected"
        await again.close()

    run(scenario())


def test_line_spacing_and_half_an_emoji(adapter, tmp_path):
    async def scenario():
        box = {**text("t", "半个\ud83d表情"), "lh": 42.5}
        kernel = await opened(adapter, tmp_path, box, {**text("wide", "字"), "lh": 30000})
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        found = by_id((await again.open(B)).strokes)
        await again.close()
        assert (found["t"]["x"], found["t"]["lh"]) == ("半个\ufffd表情", 42.5) and "lh" not in found["wide"]

    run(scenario())


def test_ink_very_far_away_is_kept_exactly(adapter, tmp_path):
    """上限只挡到不了的地方：再远一点，页面分不清相邻的格子会卡死，文件也读不回来（033 的 B5）。"""

    async def scenario():
        kernel = await opened(adapter, tmp_path, at(1e15), {**at(-123456789.125), "id": "near"})
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        strokes = by_id((await again.open(B)).strokes)
        await again.close()
        assert strokes["far"]["p"][0] == 1e15 and strokes["near"]["p"][0] == -123456789.125

    run(scenario())


@pytest.mark.parametrize(
    "op, landed",
    [
        (add(stroke("new"), BAD), lambda strokes: {"new", "bad"} <= set(strokes)),
        (restore(stroke("new", n=5), {**BAD, "n": 6}), lambda strokes: {"new", "bad"} <= set(strokes)),
        (update(stroke("a", 100), {**BAD, "id": "b"}), lambda strokes: strokes["b"]["p"] == BAD["p"]),
        (update(stroke("a", 100), text("b", "字" * 200_001)), lambda strokes: "x" in strokes["b"]),
    ],
    ids=["add", "restore", "update", "text-too-long"],
)
def test_one_bad_stroke_in_an_op_is_not_dropped_on_the_quiet(adapter, tmp_path, op, landed):
    async def scenario():
        await all_or_nothing(await opened(adapter, tmp_path, stroke("a"), stroke("b")), op, landed)

    run(scenario())


MANY = [stroke(f"s{i}", i) for i in range(5001)]


@pytest.mark.parametrize("kind", ["add", "update", "mask", "remove"])
def test_an_op_on_thousands_of_strokes_is_not_cut_short(adapter, tmp_path, kind):
    async def scenario():
        kernel = await opened(adapter, tmp_path)
        if kind != "add":
            for start in range(0, len(MANY), 1000):
                await kernel.apply(B, f"fill{start}", add(*MANY[start : start + 1000]))
        op, landed = {
            "add": (add(*MANY), lambda strokes: len(strokes) == len(MANY)),
            "update": (
                update(*({**one, "color": "#ff0000"} for one in MANY)),
                lambda strokes: all(one["color"] == "#ff0000" for one in strokes.values()),
            ),
            "mask": (
                {"op": "mask", "masks": [{"id": one["id"], "m": [[5, 0, 0, 9, 9]]} for one in MANY]},
                lambda strokes: all(one.get("m") for one in strokes.values()),
            ),
            "remove": (remove(*(one["id"] for one in MANY)), lambda strokes: not strokes),
        }[kind]
        await all_or_nothing(kernel, op, landed)

    run(scenario())


# ------------------------------------------------------------ 已收到和已存盘分开


def test_what_was_flushed_is_there_after_a_power_cut(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), stroke("b", 10))
        for i, op in enumerate(EVERY_KIND):
            await kernel.apply(B, f"c{i}", op)
        assert await kernel.flush() == {}
        before = await content(kernel)
        await kernel.crash()
        again = adapter.open_kernel(tmp_path)
        await again.open(B)
        assert await content(again) == before
        assert (await again.boards())[B]["name"] == before[0]
        # 接着写：新的一笔在最上面，不和已有的层叠序号撞
        await again.apply(B, "next", add(stroke("top")))
        assert (await ids(again))[-1] == "top"
        await again.close()

    run(scenario())


def test_receiving_is_not_reported_as_saving(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path)
        events = Events.of(kernel)
        receipt = await kernel.apply(B, "c1", add(stroke("a")))
        assert receipt.status == "applied" and events.saved_seq(B) < receipt.seq
        assert await kernel.flush() == {}
        assert events.saved_seq(B) == receipt.seq
        await kernel.close()

    run(scenario())


def test_saved_is_only_said_for_what_is_on_the_disk_at_that_moment(adapter, tmp_path):
    """一边写一边自动保存：每次说「存到第 n 步」时把目录复制一份，那一份里前 n 步都在。"""
    data, copies = tmp_path / "data", []

    async def scenario():
        kernel = await opened(adapter, data, autosave=0.001)

        def saved(_board, seq):
            if len(copies) < 8:
                copies.append((seq, shutil.copytree(data, tmp_path / f"copy{len(copies)}")))

        kernel.on("saved", saved)
        sent, give_up = 0, time.monotonic() + 20  # 按时间等，不按笔数：慢的磁盘上写完三千笔也存不了八次
        while len(copies) < 8 and time.monotonic() < give_up:
            sent += 1
            await kernel.apply(B, f"c{sent}", add(stroke(f"s{sent}", sent)))
            await asyncio.sleep(0.001)
        await kernel.close()
        assert len(copies) == 8, "自动保存一直没有发生"
        for seq, copied in copies:
            old = adapter.open_kernel(copied)
            await old.open(B)
            assert {f"s{i}" for i in range(1, seq + 1)} <= set(await ids(old))
            await old.close()

    run(scenario())


def test_a_full_disk_is_reported_and_nothing_is_lost(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a", points=2000))
        assert await kernel.flush() == {}
        events = Events.of(kernel)
        with ink.full_disk():
            receipt = await kernel.apply(B, "c1", add(stroke("b", points=2000)))
            assert list(await kernel.flush()) == [B]
            assert events.saved_seq(B) < receipt.seq
            # 存不下的时候照样能写
            assert (await kernel.apply(B, "c2", add(stroke("c")))).status == "applied"
        assert await kernel.flush() == {}
        assert events.saved_seq(B) == receipt.seq + 1
        await kernel.crash()
        again = adapter.open_kernel(tmp_path)
        await again.open(B)
        assert await ids(again) == ["a", "b", "c"]
        await again.close()

    run(scenario())


def test_autosave_tries_again_once_the_disk_has_room(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, autosave=0.005)
        events = Events.of(kernel)
        with ink.full_disk():
            receipt = await kernel.apply(B, "c1", add(stroke("a", points=2000)))
            assert list(await kernel.flush()) == [B] and events.saved_seq(B) < receipt.seq
        while events.saved_seq(B) < receipt.seq:
            await asyncio.sleep(0.002)
        await kernel.crash()
        again = adapter.open_kernel(tmp_path)
        await again.open(B)
        assert await ids(again) == ["a"]
        await again.close()

    run(scenario())


def test_a_save_that_failed_is_announced(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path)
        events = Events.of(kernel)
        with ink.full_disk():
            await kernel.apply(B, "c1", add(stroke("a", points=2000)))
            await kernel.flush()
        await kernel.close()
        assert [board for board, _reason in events.named("failed")] == [B]

    run(scenario())


# ------------------------------------------------------------ 只传值


def scribble(value):
    """把收到的东西改得面目全非：要是活对象，内核里的也跟着变。"""
    for item in list(value.values()) if isinstance(value, dict) else list(value):
        if isinstance(item, (dict, list)):
            scribble(item)
    value.clear()


# 内核里的跟着变了：对不上，或者连它自己都读不下去（少了编号）
SPOILED = (AssertionError, KeyError)


@pytest.mark.parametrize(
    "given",
    [
        "op",
        pytest.param("receipt", marks=todo(VALUES, SPOILED)),
        pytest.param("snapshot", marks=todo(VALUES, SPOILED)),
        pytest.param("ops_since", marks=todo(VALUES, SPOILED)),
        pytest.param("changed", marks=todo(VALUES, SPOILED)),
        pytest.param("edit_meta", marks=todo(VALUES, SPOILED)),
        "boards",
    ],
)
def test_nothing_handed_over_is_the_kernels_own_copy(adapter, tmp_path, given):
    async def scenario():
        kernel = adapter.open_kernel(tmp_path)
        await kernel.open(B, {"data": {"tags": ["数学"]}})
        events = Events.of(kernel)
        op = add(stroke("a", m=[[5, 0, 0, 20, 0]]), text("t", "买牛奶"))
        receipt = await kernel.apply(B, "c1", op)
        now = await kernel.snapshot(B)
        before = copy.deepcopy((now.meta, now.strokes))
        if given == "op":
            scribble(op)
        elif given == "receipt":
            scribble(receipt.op)
        elif given == "snapshot":
            scribble(now.meta)
            scribble(now.strokes)
        elif given == "ops_since":
            scribble(await kernel.ops_since(B, now.epoch, 0))
        elif given == "changed":
            scribble(events.named("changed")[0][1])
        elif given == "boards":
            scribble(await kernel.boards())
        else:
            meta = await kernel.edit_meta(B, {"data": {"done": True}})
            before = (copy.deepcopy(meta), before[1])
            scribble(meta)
        after = await kernel.snapshot(B)
        assert (after.meta, after.strokes) == before
        await kernel.close()

    run(scenario())


@todo(VALUES)
def test_an_op_in_the_history_stays_as_it_was_sent(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path)
        epoch = (await kernel.snapshot(B)).epoch
        await kernel.apply(B, "c1", add(stroke("a")))
        sent = copy.deepcopy(await kernel.ops_since(B, epoch, 0))
        await kernel.apply(B, "c2", mask("a", [5, 0, 0, 20, 0]))
        later = await kernel.ops_since(B, epoch, 0)
        assert later[:1] == sent
        await kernel.close()

    run(scenario())


# ------------------------------------------------------------ 改元数据、整块替换


def test_editing_meta_merges_data_and_leaves_the_rest(adapter, tmp_path):
    async def scenario():
        kernel = adapter.open_kernel(tmp_path)
        canvas = {"mode": "fixed", "width": 800.0, "height": 600.0}
        await kernel.open(B, {"name": "一", "canvas": canvas, "data": {"folder": "数学", "done": True}})
        await kernel.apply(B, "c1", add(stroke("a")))
        events = Events.of(kernel)
        meta = await kernel.edit_meta(
            B, {"name": "二", "data": {"done": None, "page": 3}, "canvas": {"mode": "infinite"}}
        )
        assert (meta["name"], meta["data"], meta["canvas"]) == ("二", {"folder": "数学", "page": 3}, canvas)
        assert [op["op"] for _board, op in events.named("changed")] == ["meta"]
        assert await kernel.edit_meta(B, {"name": 5}) is None
        assert await kernel.edit_meta("gone", {"name": "x"}) is None
        assert (await kernel.boards())[B]["name"] == "二"
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        snap = await again.open(B)
        assert (snap.meta["name"], snap.meta["canvas"], len(snap.strokes)) == ("二", canvas, 1)
        await again.close()

    run(scenario())


@pytest.mark.parametrize("quiet", [False, True])
def test_the_list_and_the_board_agree_after_a_power_cut(adapter, tmp_path, quiet):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        await kernel.flush()
        await kernel.edit_meta(B, {"name": "新名字", "data": {"folder": "数学"}}, quiet=quiet)
        await kernel.crash()
        again = adapter.open_kernel(tmp_path)
        listed = (await again.boards())[B]
        inside = (await again.open(B)).meta
        await again.close()
        assert (listed["name"], listed["data"]) == (inside["name"], inside["data"])
        assert (inside["name"], inside["data"]) == ("新名字", {"folder": "数学"})

    run(scenario())


def test_replacing_a_board_starts_a_new_epoch(adapter, tmp_path):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"), stroke("b"))
        old = await kernel.snapshot(B)
        canvas = {"mode": "fixed", "width": 800.0, "height": 600.0}
        assert await kernel.replace(B, {**old.meta, "canvas": canvas}, [stroke("b", 500, n=1), stroke("c", n=4)])
        new = await kernel.snapshot(B)
        assert new.epoch != old.epoch and await kernel.ops_since(B, old.epoch, old.seq) is None
        assert new.meta["canvas"] == canvas
        assert [(one["id"], one["n"], one["p"][0]) for one in new.strokes] == [("b", 1, 500.0), ("c", 4, 0.0)]
        assert (await kernel.apply(B, "c1", add(stroke("d")))).op["strokes"][0]["n"] > 4
        before = await content(kernel)
        await kernel.close()
        again = adapter.open_kernel(tmp_path)
        await again.open(B)
        assert await content(again) == before
        await again.close()

    run(scenario())


@pytest.mark.parametrize(
    "bad",
    [{"canvas": {"mode": "fixed", "width": -1, "height": 5}}, {"stroke": BAD}],
    ids=["canvas", "stroke"],
)
def test_replacing_with_something_invalid_changes_nothing(adapter, tmp_path, bad):
    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        now = await kernel.snapshot(B)
        before = await content(kernel)
        strokes = [stroke("a", 100, n=0)] + ([bad["stroke"]] if "stroke" in bad else [])
        meta = {**now.meta, **({"canvas": bad["canvas"]} if "canvas" in bad else {})}
        done = await kernel.replace(B, meta, strokes)
        after = await content(kernel)
        await kernel.close()
        assert done is None and after == before

    run(scenario())


@pytest.mark.parametrize("way", ["edit_meta", "op"])
def test_renaming_while_a_save_is_going_on_is_saved_right_after(adapter, tmp_path, way):
    """上一次保存还没写完时又改了名字：写完接着就存，不等自动保存。那之前断电的话，改的名字就没了。"""

    async def renamed_halfway(root):
        kernel = await opened(adapter, root, stroke("a", points=60_000))  # 存一次要一会儿
        events = Events.of(kernel)
        for name in ("一", "二", "三"):
            if way == "op":
                assert (await kernel.apply(B, name, rename(name))).status == "applied"
            else:
                assert await kernel.edit_meta(B, {"name": name})
            if events.named("saved"):  # 机器忙，改完名字之前就存完了：没有测到存到一半时改名
                await kernel.close()
                return False
        last = (await kernel.snapshot(B)).seq
        while events.saved_seq(B) < last:
            await asyncio.sleep(0.002)
        await kernel.crash()
        again = adapter.open_kernel(root)
        assert (await again.open(B)).meta["name"] == "三"
        await again.close()
        return True

    async def scenario():
        for attempt in range(10):
            root = tmp_path / str(attempt)
            root.mkdir()
            if await renamed_halfway(root):
                return
        raise AssertionError("十次都存得太快，没有测到存到一半时改名")

    run(scenario())


def test_a_board_replaced_whole_is_on_the_disk_without_waiting(adapter, tmp_path):
    """文档板插了一页、马上断电：重开后页和挪过的笔迹都在，不等自动保存。"""

    async def scenario():
        kernel = await opened(adapter, tmp_path, stroke("a"))
        assert await kernel.flush() == {}
        canvas = {"mode": "fixed", "width": 800.0, "height": 1224.0}
        now = await kernel.snapshot(B)
        assert await kernel.replace(B, {**now.meta, "canvas": canvas}, [stroke("a", 500, n=0)])
        await kernel.crash()
        again = adapter.open_kernel(tmp_path)
        after = await again.open(B)
        await again.close()
        assert after.meta["canvas"] == canvas and [one["p"][0] for one in after.strokes] == [500.0]

    run(scenario())
