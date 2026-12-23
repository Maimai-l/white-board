"""同步内核怎么合文字框（docs/backlog/032-independent-apps.md「文字框怎么合」，用户定的规则）。

几台设备看着同一个框，在互不知道的时候各改各的，陆续送到。``before`` 是那台设备改之前看到的样子。
结果都在原来那个框里，不另外变出一个框。
"""

from __future__ import annotations

import asyncio
import copy

import pytest
from ink import CLEAR, add, by_id, remove, stroke, text, update

B, T = "b1", "t"
WORDS = "买牛奶"
BOX = {**text(T, WORDS), "aw": 1}
MOVED = [50.0, 70.0, 0.0, 250.0, 110.0, 0.0]


def todo(what):
    return pytest.mark.xfail(strict=True, raises=AssertionError, reason=f"032「文字框怎么合」：{what}")


LAST_WINS = "现在整个框后送到的盖掉前一份（claude/lost-ink 在改）"
GONE = "现在框删了，不知道的那台接着写的字也没了（claude/lost-ink 在改）"


def caught_up(strokes, ops):
    """一直连着的设备：从开头的样子逐条照做，不看快照。"""
    strokes = copy.deepcopy(strokes)
    for op in ops:
        if op["op"] == "clear":
            strokes = {}
        elif op["op"] == "remove":
            for stroke_id in op["ids"]:
                strokes.pop(stroke_id, None)
        else:
            for one in op["strokes"]:
                if op["op"] == "add" or one["id"] in strokes:
                    strokes[one["id"]] = one
    return strokes


def after(adapter, root, *arrivals):
    """白板上有一个写着「买牛奶」的框，``arrivals`` 是陆续送到的操作 ``(操作, 改之前看到的框)``；
    同一个操作列两次就是回执丢了又重发，用同一个 cid。

    返回最后的笔画；顺便确认一直连着的设备、断电重开后看到的都和这个一样。"""

    async def scenario():
        kernel = adapter.open_kernel(root)
        await kernel.open(B, {})
        await kernel.apply(B, "setup", add(copy.deepcopy(BOX)))
        start = await kernel.snapshot(B)
        first = copy.deepcopy(by_id(start.strokes))
        for arrival in arrivals:
            op, before = arrival
            seen = None if before is None else {before["id"]: copy.deepcopy(before)}
            receipt = await kernel.apply(B, f"c{arrivals.index(arrival)}", copy.deepcopy(op), seen)
            assert receipt.status != "rejected"
        now = copy.deepcopy(by_id((await kernel.snapshot(B)).strokes))
        ops = await kernel.ops_since(B, start.epoch, start.seq)
        assert await kernel.flush() == {}
        await kernel.crash()
        again = adapter.open_kernel(root)
        reopened = by_id((await again.open(B)).strokes)
        await again.close()
        assert caught_up(first, ops) == now == reopened
        return now

    return asyncio.run(asyncio.wait_for(scenario(), 30))


def changed(**changes):
    """不知道别人改过的一台，把原来的框改成这样。"""
    return update({**BOX, **changes}), BOX


def in_the_box(strokes):
    """只有原来那一个框，里面的字。"""
    assert list(strokes) == [T]
    return strokes[T]["x"]


MORE, TWO, THREE = changed(x="买牛奶和鸡蛋"), changed(x="买两盒牛奶"), changed(x="买三盒牛奶")
MOVE = changed(p=MOVED)
both_orders = pytest.mark.parametrize("order", [1, -1], ids=["in-order", "swapped"])


def test_a_change_nobody_else_got_in_the_way_of_is_kept_as_it_is(adapter, tmp_path):
    first = {**BOX, "x": "买牛奶和鸡蛋"}
    now = after(adapter, tmp_path, (update(first), BOX), (update({**first, "x": "鸡蛋", "p": MOVED}), first))
    assert in_the_box(now) == "鸡蛋" and now[T]["p"] == MOVED


@todo(LAST_WINS)
@both_orders
def test_words_typed_in_different_places_are_all_kept(adapter, tmp_path, order):
    assert in_the_box(after(adapter, tmp_path, *[MORE, TWO][::order])) == "买两盒牛奶和鸡蛋"


@todo(LAST_WINS)
@both_orders
def test_words_typed_in_the_same_place_stand_side_by_side(adapter, tmp_path, order):
    words = in_the_box(after(adapter, tmp_path, *[TWO, THREE][::order]))
    assert words in ("买两盒三盒牛奶", "买三盒两盒牛奶")


@todo(LAST_WINS)
def test_what_three_devices_typed_is_all_kept(adapter, tmp_path):
    words = in_the_box(after(adapter, tmp_path, MORE, TWO, changed(x="今天买牛奶")))
    assert words == "今天买两盒牛奶和鸡蛋"


@todo(LAST_WINS)
@both_orders
def test_words_deleted_by_one_stay_deleted_while_the_other_types(adapter, tmp_path, order):
    assert in_the_box(after(adapter, tmp_path, *[changed(x="牛奶"), MORE][::order])) == "牛奶和鸡蛋"


@todo(LAST_WINS)
@both_orders
@pytest.mark.parametrize(
    "changes",
    [{"p": MOVED}, {"fs": 30.0}, {"color": "#ff0000"}, {"b": [0, 1]}],
    ids=["place", "size", "colour", "bold"],
)
def test_typing_and_another_kind_of_change_are_both_kept(adapter, tmp_path, changes, order):
    now = after(adapter, tmp_path, *[MORE, changed(**changes)][::order])
    assert in_the_box(now) == "买牛奶和鸡蛋"
    assert {key: now[T].get(key) for key in changes} == changes


@todo(LAST_WINS)
def test_place_size_and_colour_are_each_merged_on_their_own(adapter, tmp_path):
    now = after(adapter, tmp_path, MOVE, changed(fs=30.0), changed(color="#ff0000"))
    assert (now[T]["p"], now[T]["fs"], now[T]["color"]) == (MOVED, 30.0, "#ff0000")


@todo(LAST_WINS)
def test_an_edit_sent_again_is_not_merged_a_second_time(adapter, tmp_path):
    assert in_the_box(after(adapter, tmp_path, TWO, MORE, TWO)) == "买两盒牛奶和鸡蛋"


# ------------------------------------------------------------ 删除和修改撞上


@todo(GONE)
@pytest.mark.parametrize("gone", [remove(T), CLEAR], ids=["removed", "cleared"])
def test_a_box_edited_without_knowing_it_was_deleted_stays(adapter, tmp_path, gone):
    assert in_the_box(after(adapter, tmp_path, (gone, BOX), MORE)) == "买牛奶和鸡蛋"


@todo("现在删掉就没了，不管删的时候看没看到别人刚写的")
def test_a_box_deleted_without_knowing_it_was_edited_stays(adapter, tmp_path):
    assert in_the_box(after(adapter, tmp_path, MORE, (remove(T), BOX))) == "买牛奶和鸡蛋"


def test_a_box_deleted_after_seeing_the_edit_is_gone(adapter, tmp_path):
    edit, _ = MORE
    assert after(adapter, tmp_path, MORE, (remove(T), edit["strokes"][0])) == {}


def test_a_deleted_box_does_not_come_back_when_nobody_edited_it(adapter, tmp_path):
    """别的笔画照常，删掉的框不会跟着谁的操作回来。"""
    now = after(adapter, tmp_path, (remove(T), BOX), (add(stroke("later", n=1)), None))
    assert list(now) == ["later"]
