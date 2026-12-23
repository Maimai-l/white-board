"""三台设备在会断的网络上随便写，最后大家必须一样，确认过的一笔不少。

每一轮由种子定（world.py 的 ``plan``）：三台设备写、挪、擦、撤销、改名，消息分几次才到，随时断线、几台一起发，
服务端存盘、磁盘满、重开、断电。最后网络好了，检查：

1. 每台设备和服务端一样，重开服务端之后还一样（磁盘上的也一样）；
2. 收到过回执、没有人删的笔画都在；断电时只算说过存好了的；
3. 服务端的内容等于「每条操作只做一次」的标准答案。

多跑几轮：``WB_FAULT_ROUNDS=5000 python -m pytest tests/fault/test_random_sessions.py``，从哪个种子开始用
``WB_FAULT_SEED``。失败时打印种子和缩到最短的步骤，照着用 :func:`replay` 重放。

服务端已知的毛病由下面 ``xfail(strict=True)`` 的守着，步骤是缩短过的。修好一条，就把它的动作加进
world.py 的 ``EVERYDAY``，步骤移到 ``FOUND``。
"""

from __future__ import annotations

import asyncio
import os

import aiohttp
import pytest
import world
from device import Device
from world import EVERYDAY

ROUNDS = int(os.environ.get("WB_FAULT_ROUNDS", 80))
FIRST = int(os.environ.get("WB_FAULT_SEED", 0))
LENGTH = 80


def replay(backend, steps, make_device=Device, exact=True):
    """照失败时打印的步骤走一遍，规则不成立就失败。"""
    why = world.play(backend.Server, steps, make_device, exact)
    assert why is None, why


def many(backend, weights, make_device=Device, exact=True, rounds=ROUNDS):
    for seed in range(FIRST, FIRST + rounds):
        steps = world.plan(seed, LENGTH, weights)

        def fails(some):
            return world.play(backend.Server, some, make_device, exact)

        why = fails(steps)
        assert why is None, world.explain(seed, steps, fails, why)


def test_everyone_ends_up_with_the_same_board(backend):
    """回执都收得到时，三条规则全部成立。"""
    many(backend, EVERYDAY)


def test_lost_acks_make_no_difference_while_the_server_keeps_running(backend):
    """回执丢了、操作会重发时，三条规则照样成立：同一条操作只做一次。"""
    running = {kind: share for kind, share in EVERYDAY.items() if kind not in ("restart", "crash")}
    many(backend, {**running, "cut-unheard": 4})


def test_nothing_acknowledged_is_lost_when_acks_are_lost(backend):
    """服务端又重开过、不记得做过哪些时，前两条照样成立。第三条见下面的 xfail。"""
    many(backend, {**EVERYDAY, "cut-unheard": 4, "restart-unheard": 1}, exact=False)


def test_resending_is_harmless_when_nobody_else_writes(backend):
    """一台设备自己写、挪、擦，回执老是丢：重发多少次，结果都和只做一次一样。"""
    alone = {"draw": 14, "type": 4, "move": 9, "bite": 6, "send": 22, "recv": 15, "join": 15, "cut-unheard": 8}
    for seed in range(FIRST, FIRST + ROUNDS // 4):
        steps = [(kind, 0, *rest) for kind, _who, *rest in world.plan(seed, LENGTH, alone)]
        replay(backend, steps)


# ------------------------------------------------------------ 出过的毛病，最短的步骤

FOUND = {
    "clear-resent": (
        [("enter", 0), ("enter", 1), ("draw", 0), ("send", 0, 1), ("clear", 0), ("send", 0, 1), ("draw", 1)]
        + [("send", 1, 1), ("cut-unheard", 0)]
    ),
    "drawing-resent-after-it-was-erased": (
        [("enter", 0), ("enter", 1), ("draw", 0), ("send", 0, 1), ("recv", 1, 1), ("erase", 1), ("send", 1, 1)]
        + [("cut-unheard", 0)]
    ),
    "clear-arrives-late": (
        [("enter", 0), ("draw", 0), ("send", 0, 1), ("recv", 0, 1), ("clear", 0), ("stall", 0), ("recv", 0, 1)]
        + [("send", 0, 1), ("recv", 0, 1), ("draw", 0), ("send", 0, 1), ("recv", 0, 1), ("late",)]
    ),
    "drawing-arrives-late-after-undo": (
        [("enter", 0), ("draw", 0), ("stall", 0), ("recv", 0, 1), ("undo", 0), ("send", 0, 2), ("late",)]
    ),
}


@pytest.mark.parametrize("steps", FOUND.values(), ids=FOUND)
def test_problems_found_before_in_the_fewest_steps(backend, steps):
    replay(backend, steps)


@pytest.mark.xfail(
    strict=True,
    reason="033 的 A9 剩下的：做过哪些 cid 只在内存里，服务端重开后重发的又做一遍（034 第 11 条）",
    raises=AssertionError,
)
def test_a_clear_resent_after_a_restart_is_done_only_once(backend):
    steps = [("enter", 0), ("enter", 1), ("draw", 0), ("send", 0, 1), ("clear", 0), ("send", 0, 1), ("draw", 1)]
    replay(backend, [*steps, ("send", 1, 1), ("recv", 1, 9), ("restart-unheard",)])


@pytest.mark.xfail(strict=True, reason="033 的 C7：没有改动的回执抢在别人的改动前面发出去", raises=AssertionError)
def test_an_ack_never_runs_ahead_of_the_ops_it_counts(backend, tmp_path):
    """回执里的 seq 说「到这一步你都有了」，设备拿它当下次补发的起点。它先到、那一步还在路上时断线，
    那一步就再也补不来了。要两台设备的消息同一刻到，所以多试几次。"""

    async def scenario():
        server = backend.Server(tmp_path)
        await server.start()
        async with aiohttp.ClientSession() as http:
            devices = world.World(server, http, Device, exact=True)
            await devices.create()
            for who in (0, 1):
                await devices.do(("enter", who))
            for i in range(300):
                await devices.do(("draw", i % 2))
                # 清空一块空白板、删掉已经没有的笔画这一类：合法，但没有可改的
                devices.devices[1 - i % 2].remove([])
                await devices.burst()
            early = [early for link in devices.links if link for early in link.early]
            await devices.close()
        await server.stop()
        assert not early, f"{len(early)} 次回执走在前面，例如 {early[:3]}"

    asyncio.run(scenario())
