"""几台设备、一个真的服务端和中间会出毛病的网络。

一次试验是一串步骤，每一步是一个元组 ``(名字, 哪台, 数, 数)``，只含数字，所以可以照原样重放：
:func:`plan` 由种子生成一串，:func:`play` 执行并检查，:func:`shrink` 失败时去掉用不着的步骤。

消息真的走 WebSocket，但什么时候发、什么时候让设备看到由步骤决定：每发一条都等服务端处理完
（发一个 ping 等 pong），所以同一串步骤每次的先后都一样。只有 ``burst`` 是几台一起发，先后由
服务端定。
"""

from __future__ import annotations

import asyncio
import copy
import os
import random
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Set, Tuple

import aiohttp

import ink
from device import Device, apply

BOARD = "b1"
WAIT = 10.0
DEVICES = 3
VISITOR = {"t": "hello", "v": 2, "client": "visitor", "board": BOARD, "since": 0, "epoch": None}
Step = Tuple[Any, ...]


class Broken(AssertionError):
    """一条规则不成立。"""


class Link:
    """一条连接。``inbox`` 是已经到了这台机器、设备还没看的消息。"""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse):
        self.ws = ws
        self.inbox: Deque[Dict[str, Any]] = deque()
        self.acks: Dict[str, Dict[str, Any]] = {}
        self._pongs: Dict[int, asyncio.Event] = {}
        self._pings = 0
        self.first = asyncio.Event()
        self.wrong = ""
        self.early: List[Tuple[int, int]] = []  # 回执说到了哪一步，而这条连接才收到哪一步
        self._seq = 0
        self._reader = asyncio.ensure_future(self._read())

    async def _read(self) -> None:
        async for frame in self.ws:
            msg = frame.json()
            if msg["t"] == "pong":
                self._pongs[msg["ts"]].set()
                continue
            self._in_order(msg)
            if msg["t"] == "ack":
                self.acks[msg["cid"]] = msg
            self.inbox.append(msg)
            self.first.set()

    def _in_order(self, msg: Dict[str, Any]) -> None:
        """每条连接收到的 seq 一个接一个，不缺、不重、不倒过来（docs/protocol.md「Order」）。"""
        if msg["t"] in ("init", "sync", "switch"):
            self._seq = msg["seq"]
        elif msg.get("op"):
            if msg["op"]["seq"] != self._seq + 1:
                self.wrong = self.wrong or f"该收到第 {self._seq + 1} 步，收到第 {msg['op']['seq']} 步"
            self._seq = msg["op"]["seq"]
        elif msg["t"] == "ack" and not msg.get("rejected") and msg["seq"] > self._seq:
            self.early.append((msg["seq"], self._seq))

    async def settle(self) -> None:
        """在这之前发给服务端的都处理完了，服务端在这之前发来的都到了。"""
        self._pings += 1
        answered = self._pongs[self._pings] = asyncio.Event()
        await self.ws.send_json({"t": "ping", "ts": self._pings})
        await asyncio.wait_for(answered.wait(), WAIT)
        if self.wrong:
            raise Broken(self.wrong)

    async def cut(self) -> None:
        """断线：两头都没有道别。"""
        transport = self.ws.get_extra_info("socket") and self.ws._response.connection.transport
        if transport is not None:
            transport.abort()
        await self.gone()

    async def gone(self) -> None:
        self._reader.cancel()
        await asyncio.gather(self._reader, return_exceptions=True)
        await self.ws.close()


class Reference:
    """照协议写的标准答案：每个 cid 只做一次。服务端的内容应该和它一模一样。"""

    def __init__(self) -> None:
        self.name = ""
        self.strokes: Dict[str, Dict[str, Any]] = {}
        self.gone: Dict[str, Any] = {}  # 删掉的那几样当时的分组和锁定；服务端重开之后不记得了
        self.done: Set[str] = set()

    def apply(self, cid: str, op: Dict[str, Any]) -> None:
        if cid in self.done:
            return
        self.done.add(cid)
        if op["op"] == "meta":
            self.name = op["meta"]["name"]
        else:
            apply(self.strokes, op, self.gone)

    def view(self) -> Dict[str, Any]:
        return {"name": self.name, "strokes": copy.deepcopy(self.strokes)}


def differs(one: Dict[str, Any], other: Dict[str, Any], ignore: str = "") -> str:
    """两份内容哪里不一样；一样时是空的。``ignore``：笔画的这一项不比。"""
    found = [] if one["name"] == other["name"] else [f"名字 {one['name']!r} / {other['name']!r}"]
    for stroke_id in sorted({*one["strokes"], *other["strokes"]}):
        left, right = one["strokes"].get(stroke_id), other["strokes"].get(stroke_id)
        if left is None or right is None:
            found.append(f"{stroke_id} 只有{'后' if left is None else '前'}者有")
        elif left != right:
            keys = sorted(key for key in {*left, *right} - {ignore} if left.get(key) != right.get(key))
            if not keys:
                continue
            found.append(f"{stroke_id} 的 {[(key, left.get(key), right.get(key)) for key in keys]}")
    return "；".join(found)


class World:
    def __init__(self, server: Any, http: aiohttp.ClientSession, make_device: Callable[[str, str], Any], exact: bool):
        self.server, self.http = server, http
        self.devices = [make_device(f"dev{i}", BOARD) for i in range(DEVICES)]
        self.links: List[Optional[Link]] = [None] * DEVICES
        self.ghosts: List[Tuple[Link, Deque[Dict[str, Any]]]] = []  # 设备已经不要了、还没断的旧连接
        self.exact = exact  # 和标准答案比；为 False 时只看「都一样、没丢」
        self.reference = Reference()
        self.saved = copy.deepcopy(self.reference)
        self.owed: Set[str] = set()  # 收到过回执、之后没有人删的笔画：一笔都不能少
        self.owed_saved: Set[str] = set()
        self.since: List[Tuple[Set[str], Reference, Set[str]]] = []  # 说存好了之后，每做一条是什么样
        self.unwatched: Set[str] = set()  # 测试自己直接发出去的 cid，这里不知道服务端做没做

    # ------------------------------------------------------------ 连接

    async def _link(self, hello: Dict[str, Any]) -> Link:
        link = Link(await self.http.ws_connect(self.server.url, max_msg_size=0))
        await link.ws.send_json(hello)
        await asyncio.wait_for(link.first.wait(), WAIT)
        await link.settle()
        return link

    async def create(self) -> None:
        await (await self._link({**VISITOR, "create": {}})).cut()

    async def join(self, who: int) -> None:
        if self.links[who] is None:
            self.links[who] = await self._link(self.devices[who].hello())

    async def settle(self) -> None:
        for link in self.links:
            if link is not None:
                await link.settle()

    async def cut(self, who: int, lose_acks: bool) -> None:
        """断线。没发的留在待发队列里。``lose_acks``：已经到了的消息也没来得及看，回执就这么丢了。"""
        link = self.links[who]
        if link is None:
            return
        if not lose_acks:
            self.recv(who, len(link.inbox))
        self.links[who] = None
        self.devices[who].dropped()
        await link.cut()

    async def stall(self, who: int) -> None:
        """设备觉得断了，另起一条；旧的那条其实没断，路上的消息过后才到（Wi-Fi 卡了一阵）。"""
        link = self.links[who]
        if link is None:
            return
        self.recv(who, len(link.inbox))
        self.ghosts.append((link, self.devices[who].wire))
        self.links[who] = None
        self.devices[who].dropped()
        await self.join(who)

    async def late(self) -> None:
        """旧连接上的消息这时候才到。"""
        for link, wire in self.ghosts:
            await self._deliver(link, wire, len(wire), old=True)
            await link.cut()
        self.ghosts = []
        await self.settle()

    # ------------------------------------------------------------ 收发

    async def _deliver(
        self, link: Link, wire: Deque[Dict[str, Any]], count: int, old: bool = False
    ) -> List[Dict[str, Any]]:
        sent = [wire.popleft() for _ in range(min(count, len(wire)))]
        for msg in sent:
            await link.ws.send_json(msg)
            await link.settle()
            self._count_in(link, [msg], old)
        return sent

    def _count_in(self, link: Link, sent: List[Dict[str, Any]], old: bool = False) -> None:
        """服务端做完了这几条：标准答案也做一遍。``sent`` 按服务端做的先后排。``old``：从旧连接上来的。"""
        for msg in sent:
            ack = link.acks.get(msg["cid"])
            if ack is None:
                raise Broken(f"{msg['cid']} 没有回执")
            if old and ack.get("rejected") == "stale":  # 没有做：设备会在新的连接上重发
                continue
            if ack.get("rejected"):
                raise Broken(f"{msg['cid']} 没有收下：{ack['rejected']}")
            self.reference.done.update(msg.get("covers") or [])
            again = msg["cid"] in self.reference.done
            self.reference.apply(msg["cid"], msg["op"])
            op = msg["op"]
            if op["op"] in ("add", "restore"):
                # 重发的、旧连接上迟到的，第一次到的时候已经算过，之后可能有人删了
                self.owed |= set() if again else {stroke["id"] for stroke in op["strokes"]}
            elif op["op"] == "remove":
                self.owed -= set(op["ids"])
            elif op["op"] == "clear":
                self.owed = set()
            done = {msg["cid"], *(msg.get("covers") or [])}
            self.since.append((done, copy.deepcopy(self.reference), set(self.owed)))

    async def send(self, who: int, count: int) -> None:
        link = self.links[who]
        if link is not None and await self._deliver(link, self.devices[who].wire, count):
            await self.settle()

    def recv(self, who: int, count: int) -> None:
        link, device = self.links[who], self.devices[who]
        for _ in range(min(count, len(link.inbox)) if link else 0):
            waiting = {item["cid"] for item in device.outbox}
            device.receive(link.inbox.popleft())
            left = {cid for item in device.outbox for cid in (item["cid"], *(item.get("covers") or []))}
            lost = waiting - left - self.reference.done - self.unwatched
            if lost:
                raise Broken(f"{device.name} 不再发 {sorted(lost)} 了，服务端却没有收过")

    async def burst(self) -> None:
        """几台一起发，先后由服务端定。先后从回执里的 seq 看出来。"""
        jobs = [(link, list(device.wire)) for link, device in zip(self.links, self.devices) if link and device.wire]

        async def one(link: Link, batch: List[Dict[str, Any]]) -> None:
            for msg in batch:
                await link.ws.send_json(msg)
            await link.settle()

        await asyncio.gather(*(one(link, batch) for link, batch in jobs))
        for device in self.devices:
            if device.joined:
                device.wire.clear()
        changed = []
        for link, batch in jobs:
            seq = 0
            for i, msg in enumerate(batch):
                ack = link.acks[msg["cid"]]
                seq = ack["seq"] or seq  # 没有改动的 seq 是 0：排在自己前一条的后面，对内容没有影响
                changed.append(((seq, "op" not in ack), i, link, msg))
        for _seq, _i, link, msg in sorted(changed, key=lambda one: one[:2]):
            self._count_in(link, [msg])
        await self.settle()

    # ------------------------------------------------------------ 服务端

    async def restart(self, crash: bool, lose_acks: bool) -> None:
        for who in range(len(self.devices)):
            await self.cut(who, lose_acks)
        for link, _wire in self.ghosts:
            await link.cut()
        self.ghosts = []
        if crash:
            await self.server.crash()
        else:
            await self.server.stop()
            self._all_saved()
        await self.server.start()
        if crash:
            await self._what_is_left()
        self.reference.gone = {}

    async def _what_is_left(self) -> None:
        """断电重开之后：说存好了的都要在，之后的可能随内存一起没了（033 的 A13）。改名会马上存一次，连着在它之前的，
        所以剩下的是存好之后做到某一条为止。做到哪条问服务端：它记得哪些编号做过，内容对不对由最后的检查看。"""
        cids = sorted(set().union(*(done for done, _, _ in self.since)))
        link = await self._link({**VISITOR, "pending": cids})
        known = set(link.inbox[0]["applied"])
        await link.cut()
        self.reference, self.owed = self.saved, self.owed_saved
        for done, reference, owed in self.since:
            if not done <= known:
                break
            self.reference, self.owed = reference, owed
        self.reference.done |= known
        self._all_saved()

    async def save(self, full: bool = False) -> None:
        if full:
            with ink.full_disk():
                done = await self.server.save()
        else:
            done = await self.server.save()
            if not done:
                raise Broken("磁盘好好的，却没存上")
        if done:  # 磁盘满时，很小的一块还是写得下
            self._all_saved()

    def _all_saved(self) -> None:
        self.saved, self.owed_saved = copy.deepcopy(self.reference), set(self.owed)
        self.since = []

    # ------------------------------------------------------------ 设备上的动作

    def act(self, who: int, kind: str, pick: int, size: int) -> None:
        device = self.devices[who]
        strokes = device.strokes()
        chosen = [strokes[(pick + i) % len(strokes)] for i in range(min(size % 3 + 1, len(strokes)))] if strokes else []
        if kind == "draw":
            device.add([ink.stroke(device.new_id(), pick % 50 * 10) for _ in range(size % 3 + 1)])
        elif kind == "type":
            device.add([ink.text(device.new_id(), f"第 {pick} 句", pick % 50 * 10)])
        elif kind == "move" and chosen:
            for one in chosen:
                for i in range(0, len(one["p"]), 3):
                    one["p"][i] += float(size % 7 + 1)
                if one["tool"] == "text":
                    one["x"] += f"、{device.name} 改过"
            device.update(chosen)
        elif kind == "bite" and chosen and chosen[0]["tool"] != "text":
            chains = [*chosen[0].get("m", []), [5.0, 0.0, 0.0, float(size % 9 + 1), 0.0]]
            device.mask(chosen[0]["id"], chains[-3:])
        elif kind == "group" and chosen:
            device.tag([{"id": one["id"], "grp": f"g{pick % 3}" if pick % 4 else None} for one in chosen])
        elif kind == "lock" and chosen:
            device.tag([{"id": one["id"], "lock": 1 if pick % 2 else None} for one in chosen])
        elif kind == "erase" and chosen:
            device.remove([one["id"] for one in chosen])
        elif kind == "undo":
            device.undo()
        elif kind == "rename":
            device.rename(f"{device.name} 起的名字 {pick}")
        elif kind == "clear" and strokes:
            device.clear()

    # ------------------------------------------------------------ 执行和检查

    async def do(self, step: Step) -> None:
        kind, who, a, b = (*step, 0, 0, 0)[:4]
        who %= len(self.devices)
        if kind == "send":
            await self.send(who, a)
        elif kind == "recv":
            self.recv(who, a)
        elif kind == "join":
            await self.join(who)
        elif kind == "enter":  # 连上，白板马上就到
            await self.join(who)
            self.recv(who, 1)
        elif kind == "cut":
            await self.cut(who, lose_acks=False)
        elif kind == "cut-unheard":
            await self.cut(who, lose_acks=True)
        elif kind == "stall":
            await self.stall(who)
        elif kind == "late":
            await self.late()
        elif kind == "burst":
            await self.burst()
        elif kind == "save":
            await self.save()
        elif kind == "save-full":
            await self.save(full=True)
        elif kind == "restart":
            await self.restart(crash=False, lose_acks=False)
        elif kind == "restart-unheard":
            await self.restart(crash=False, lose_acks=True)
        elif kind == "crash":
            await self.restart(crash=True, lose_acks=False)
        else:
            self.act(who, kind, a, b)

    async def calm(self) -> None:
        """网络好了：都连上，该发的发完，该看的看完。"""
        await self.late()
        for _ in range(20):
            for who, device in enumerate(self.devices):
                await self.join(who)
                await self.send(who, len(device.wire))
            for who, link in enumerate(self.links):
                self.recv(who, len(link.inbox))
            if not any(device.outbox or device.wire for device in self.devices):
                break
        else:
            raise Broken("网络好了很久，还有没送到的")

    async def look(self) -> Dict[str, Any]:
        """一台没来过的设备打开这块白板看到的。"""
        link = await self._link(VISITOR)
        msg = link.inbox[0]
        await link.cut()
        assert msg["t"] == "init" and not msg["locked"], msg["t"]
        return {"name": msg["board"]["name"], "strokes": ink.by_id(msg["strokes"])}

    async def check(self) -> None:
        await self.calm()
        server = await self.look()
        for device in self.devices:
            wrong = differs(device.view(), server)
            if wrong:
                raise Broken(f"{device.name} 和服务端不一样（设备 / 服务端）：{wrong}")
        missing = self.owed - set(server["strokes"])
        if missing:
            raise Broken(f"收到过回执、没有人删，却没了：{sorted(missing)}")
        if self.exact:
            # 层叠序号的数字由实现定（重开之后从哪接着数），设备之间一样就行，先后由契约测试管
            wrong = differs(server, self.reference.view(), ignore="n")
            if wrong:
                raise Broken(f"服务端和每条只做一次的结果不一样（服务端 / 应该）：{wrong}")
        await self.restart(crash=False, lose_acks=False)
        wrong = differs(await self.look(), server)
        if wrong:
            raise Broken(f"重开之后变了（重开后 / 之前）：{wrong}")

    async def close(self) -> None:
        for link in [*self.links, *(link for link, _wire in self.ghosts)]:
            if link is not None:
                await link.cut()


# ------------------------------------------------------------ 生成、执行、缩短

# 每种动作出现的分量。断线分两种：``cut`` 是消息没送到；``cut-unheard`` 是送到了、回执没回来
EVERYDAY = {
    "draw": 14,
    "type": 4,
    "move": 9,
    "bite": 6,
    "group": 5,
    "lock": 3,
    "erase": 5,
    "undo": 5,
    "clear": 1,
    "rename": 2,
    "send": 22,
    "recv": 22,
    "join": 9,
    "cut": 4,
    "stall": 2,
    "late": 2,
    "burst": 3,
    "save": 2,
    "save-full": 1,
    "restart": 1,
    "crash": 1,
}


def plan(seed: int, length: int, weights: Dict[str, int]) -> List[Step]:
    dice = random.Random(seed)
    kinds, shares = list(weights), list(weights.values())
    steps: List[Step] = [("join", who) for who in range(DEVICES)] + [("recv", who, 1) for who in range(DEVICES)]
    for _ in range(length):
        kind = dice.choices(kinds, shares)[0]
        many = dice.choice((1, 1, 2, 3, 9)) if kind in ("send", "recv") else dice.randrange(1000)
        steps.append((kind, dice.randrange(DEVICES), many, dice.randrange(1000)))
    return steps


async def _play(make: Callable[[Path], Any], steps: Sequence[Step], root: Path, make_device: Any, exact: bool) -> None:
    server = make(root)
    await server.start()
    async with aiohttp.ClientSession() as http:
        world = World(server, http, make_device, exact)
        try:
            await world.create()
            for step in steps:
                await world.do(step)
            await world.check()
        finally:
            await world.close()
            await server.stop()


def play(make: Callable[[Path], Any], steps: Sequence[Step], make_device: Any = Device, exact: bool = True) -> Any:
    """照步骤走一遍。规则都成立返回 None，否则返回哪条不成立。

    ``make``：给一个目录，起服务端；``make_device``：给名字和白板，做一台设备。"""
    with tempfile.TemporaryDirectory(prefix="wb-fault-") as folder:
        try:
            asyncio.run(asyncio.wait_for(_play(make, steps, Path(folder), make_device, exact), 120))
        except AssertionError as exc:
            return str(exc) or repr(exc)
    return None


def shrink(steps: Sequence[Step], fails: Callable[[Sequence[Step]], Optional[str]]) -> List[Step]:
    """去掉用不着的步骤，剩下的照样失败。先成段地去，再一步一步去；到时间就停。"""
    seconds = float(os.environ.get("WB_FAULT_SHRINK", 20))
    left, size, until = list(steps), max(1, len(steps) // 2), time.monotonic() + seconds
    while time.monotonic() < until:
        at, shorter = 0, False
        while at < len(left) and time.monotonic() < until:
            candidate = left[:at] + left[at + size :]
            if fails(candidate):
                left, shorter = candidate, True
            else:
                at += size
        if size == 1 and not shorter:
            break
        size = max(1, size // 2)
    return left


def explain(seed: int, steps: Sequence[Step], fails: Callable[[Sequence[Step]], Optional[str]], why: str) -> str:
    """失败时给人看的：种子、最短的步骤、怎样重放。"""
    short = shrink(steps, fails)
    listed = "\n".join(f"    {step!r}," for step in short)
    return (
        f"种子 {seed}：{why}\n缩短到 {len(short)} 步（原来 {len(steps)} 步），结果：{fails(short)}\n"
        f"重放：把下面这段交给 tests/fault/test_random_sessions.py 的 replay()\n[\n{listed}\n]"
    )
