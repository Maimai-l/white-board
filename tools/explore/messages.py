"""把合格的同步消息随机改坏了发给服务端：不能出没想到的错，发完白板还要读得回来、和内存里的一样。

    python tools/explore/messages.py [秒数，默认 40] [--seed 数]

没想到的错由 ``inksync.server.Session.safe_dispatch`` 接住，只记日志，所以平时看不出来；这里数的就是那些日志。
消息的种类从服务端登记的处理函数取，新加的自动在内；内容写在 ``BODIES``，没写的只带常见的几项。
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import random
import sys
import time
import traceback
from collections import Counter

import aiohttp
import server

STROKE = {"id": "s-1", "tool": "pen", "color": "#1b1b1f", "w": 3, "p": [10, 10, 0.5, 40, 60, 0.4, 80, 20, 0.8]}
MARK = {**STROKE, "id": "h-1", "tool": "highlighter", "w": 14}
TEXT = {
    "id": "t-1",
    "tool": "text",
    "color": "#1b1b1f",
    "x": "写字 abc",
    "p": [50, 50, 0],
    "size": 24,
    "box": [50, 50, 200, 40],
}
SHAPE = {**STROKE, "id": "g-1", "grp": "k2v9x0q4m1zt", "lock": 1}
OPS = [
    {"op": "add", "strokes": [STROKE, MARK]},
    {"op": "add", "strokes": [TEXT]},
    {"op": "add", "strokes": [SHAPE]},
    {"op": "restore", "strokes": [STROKE]},
    {"op": "update", "strokes": [{**TEXT, "x": "改过"}]},
    {"op": "remove", "ids": ["s-1"]},
    {"op": "mask", "masks": [{"id": "h-1", "m": [[5, 120, 40, 180, 40]]}]},
    {"op": "tag", "tags": [{"id": "g-1", "grp": None, "lock": None}]},
    {"op": "clear"},
    {"op": "meta", "meta": {"name": "练习", "background": {"pattern": "grid", "paper": "#ffffff"}, "folder": "数学"}},
]
BODIES = {
    "live": {"id": "s-1", "tool": "pen", "color": "#1b1b1f", "w": 3, "p": [1, 2, 0.5]},
    "ping": {"ts": 1},
    "newboard": {
        "name": "练习",
        "folder": "数学",
        "kind": "note",
        "background": {"pattern": "grid", "paper": "#ffffff"},
    },
    "open": {
        "create": {"name": "新的", "data": {"q": 1}, "created": 1700000000, "updated": 1700000000},
        "since": 3,
        "epoch": "e",
        "pending": 1,
    },
    "view": {"view": {"board": "", "x0": 0, "y0": 0, "x1": 100, "y1": 100}},
}
COMMON = {"id": "", "name": "练习", "to": "数学", "folder": "数学", "kind": "note", "ids": [""], "view": None}
NASTY = [
    None, True, False, 0, -1, 1.5, 1e308, -1e308, 10**400, 2**63, "", "x", "长" * 3000, "\x00", "\ud800", "../../etc",
    "NaN", "Infinity", [], {}, [[]], [None], [[[1]]], {"id": []}, {"a": {"b": {}}}, [1, 2], ["s-1"], [10**400, 0, 0], "s-1",
]  # fmt: skip


DESTRUCTIVE = {"delboard", "purge", "emptytrash"}  # 少发，不然白板一下就没了，后面的都发给了不存在的


def spots(value, path=()):
    """消息里每一处可以改的地方。"""
    if isinstance(value, dict):
        for key in value:
            yield (*path, key)
            yield from spots(value[key], (*path, key))
    elif isinstance(value, list):
        for index in range(len(value)):
            yield (*path, index)
            yield from spots(value[index], (*path, index))


def spoiled(message, rng):
    """改坏一到三处：换成别的东西、删掉、重复。``t`` 不动，不然服务端直接不理。"""
    message = copy.deepcopy(message)
    for _ in range(rng.randint(0, 3)):
        places = [path for path in spots(message) if path != ("t",)]
        if not places:
            break
        *parents, last = rng.choice(places)
        holder = message
        for key in parents:
            holder = holder[key]
        what = rng.random()
        if what < 0.75:
            holder[last] = copy.deepcopy(rng.choice(NASTY))
        elif what < 0.9:
            del holder[last]
        elif isinstance(holder, list):
            holder.extend(copy.deepcopy(holder[-3:]))
    return message


class Crashes(logging.Handler):
    """服务端接住的没想到的错，按出错的地方归类。"""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.count, self.first = Counter(), {}

    def emit(self, record):
        if not record.exc_info:
            return
        kind, exc, tb = record.exc_info
        where = traceback.extract_tb(tb)[-1]
        key = f"{kind.__name__}：{where.filename.split('/')[-1]}:{where.lineno} {where.name}"
        self.count[key] += 1
        self.first.setdefault(key, f"{str(exc)[:150]}\n    {record.getMessage()[:400]}")


async def send_all(address, boards, kinds, rng, until):
    sent = Counter()
    async with aiohttp.ClientSession() as http:
        while time.monotonic() < until:
            async with http.ws_connect(f"{address}/ws", max_msg_size=0) as ws:
                board = rng.choice(boards)
                await ws.send_json(
                    {"t": "hello", "v": 2, "client": f"c-{rng.randrange(10**6)}", "device": "ipad", "board": board}
                )
                for number in range(300):
                    kind = rng.choices(["op", *kinds], [30] + [0.05 if kind in DESTRUCTIVE else 1 for kind in kinds])[0]
                    if kind == "op":
                        body = {
                            "cid": f"{rng.randrange(10**9)}",
                            "board": board,
                            "op": rng.choice(OPS),
                            "epoch": "e",
                            "base": 1,
                        }
                    else:
                        body = BODIES.get(kind, {**COMMON, "id": rng.choice(boards), "board": rng.choice(boards)})
                    await ws.send_str(json.dumps(spoiled({"t": kind, **body}, rng)))
                    sent[kind] += 1
                    if number % 25 == 0:
                        while True:  # 收干净，不然两边的缓冲都满了
                            try:
                                message = await ws.receive(timeout=0.02)
                            except asyncio.TimeoutError:
                                break
                            if message.type is not aiohttp.WSMsgType.TEXT:
                                break
                    if ws.closed:
                        break
    return sent


def seen(stroke):
    """一笔里存盘不会改的部分。坐标和压感存成整数，会取整、会夹到能存的范围里，只比个数。"""
    return {**stroke, "p": len(stroke["p"])} if "p" in stroke else stroke


def unreadable(thread):
    """存盘再读回来，和内存里不一样的白板。"""
    core, wrong = thread.hub.core, []
    until = time.monotonic() + 30
    while core.conns:  # 断开之前收到的还在一条条处理
        assert time.monotonic() < until, "连接断开 30 秒后还有消息没处理完"
        time.sleep(0.05)
    thread.save_now()
    for board_id, runtime in list(core._runtimes.items()):
        try:
            strokes = core.storage.read_file(board_id).strokes
        except Exception as exc:  # noqa: BLE001 - 读不回来正是要找的
            wrong.append(f"{board_id}：读不回来：{exc!r}")
            continue
        mine, saved = ({one["id"]: seen(one) for one in some} for some in (runtime.stroke_list(), strokes))
        for id in mine.keys() | saved.keys():
            if mine.get(id) != saved.get(id):
                wrong.append(
                    f"{board_id} 的 {id}：存盘前 {str(mine.get(id))[:300]}\n    读回来 {str(saved.get(id))[:300]}"
                )
    return wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("seconds", nargs="?", type=int, default=40)
    parser.add_argument("--seed", type=int, default=random.randrange(10**6))
    options = parser.parse_args()
    crashes = Crashes()
    logging.getLogger().addHandler(crashes)
    logging.getLogger().setLevel(logging.ERROR)
    with server.running() as (address, boards, thread):
        kinds = ["live", "ping", "open", "unlock", *sorted(thread.hub.core._handlers)]
        rng = random.Random(options.seed)
        sent = asyncio.run(
            send_all(address, [*boards.values(), "compatboard01"], kinds, rng, time.monotonic() + options.seconds)
        )
        wrong = unreadable(thread)
    print(f"种子 {options.seed}，发了 {sum(sent.values())} 条：{dict(sent.most_common())}")
    for key, count in crashes.count.most_common():
        print(f"× {key}（{count} 次）\n    {crashes.first[key]}")
    for line in wrong:
        print(f"× {line}")
    if not crashes.count and not wrong:
        print("没有出错，白板都读得回来")
    return 1 if crashes.count or wrong else 0


if __name__ == "__main__":
    sys.exit(main())
