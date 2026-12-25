"""一台设备。两种，用法一样，world.py 不分：

* :class:`Device` 照 docs/protocol.md 该有的样子写：服务端确认过的内容，加上自己还没收到回执的操作。
  用它跑出来的不一致都是服务端的问题；
* :class:`PageDevice` 是真的页面代码（pad.js、net.js、boardstate.js），在 node 里跑（page_device.mjs），
  只把画布和浏览器换成假的。

都不碰网络：要发的放进 ``wire``，收到的由 ``receive`` 送进来，什么时候送、送到哪断由 world.py 决定。
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

import ink
from tests.node_here import node_path

Message = Dict[str, Any]
Stroke = Dict[str, Any]


MARKS = ("grp", "lock")


def _mark(stroke: Stroke, marks: Dict[str, Any]) -> None:
    for key in MARKS:
        if key in marks:
            stroke.pop(key, None)
            if marks[key]:
                stroke[key] = marks[key]


def marks_of(stroke: Stroke) -> Dict[str, Any]:
    return {key: stroke.get(key) for key in MARKS}


def apply(strokes: Dict[str, Stroke], op: Message, gone: Optional[Dict[str, Any]] = None) -> None:
    """把一个操作做在本地内容上（编号 → 笔画）。``gone``：删掉的那几样当时的分组和锁定，放回来时照它的。"""
    op, kind = copy.deepcopy(op), op["op"]
    if kind in ("add", "restore"):
        for stroke in op["strokes"]:
            stroke.setdefault("n", max((one["n"] for one in strokes.values()), default=-1) + 1)
            if gone and stroke["id"] in gone and stroke["id"] not in strokes:
                _mark(stroke, gone.pop(stroke["id"]))
            strokes.setdefault(stroke["id"], stroke)
    elif kind == "update":
        for stroke in op["strokes"]:
            if stroke["id"] in strokes:
                old = strokes[stroke["id"]]
                strokes[stroke["id"]] = {**stroke, "n": old["n"]}
                _mark(strokes[stroke["id"]], marks_of(old))
    elif kind == "tag":
        for entry in op["tags"]:
            if entry["id"] in strokes:
                _mark(strokes[entry["id"]], entry)
    elif kind == "remove":
        for stroke_id in op["ids"]:
            old = strokes.pop(stroke_id, None)
            if gone is not None and old is not None:
                gone[stroke_id] = marks_of(old)
    elif kind == "mask":
        for entry in op["masks"]:
            if entry["id"] in strokes:
                strokes[entry["id"]].pop("m", None)
                if entry["m"]:
                    strokes[entry["id"]]["m"] = entry["m"]
    elif kind == "clear":
        if gone is not None:
            gone.update({key: marks_of(one) for key, one in strokes.items()})
        strokes.clear()


class Device:
    def __init__(self, name: str, board: str):
        self.name, self.board = name, board
        self.outbox: List[Dict[str, Any]] = []  # 还没收到回执的操作 {cid, op}，按顺序
        self.wire: Deque[Message] = deque()  # 要发的，还没真的发出去
        self.joined = False
        self._confirmed: Dict[str, Stroke] = {}  # 服务端给的
        self._name = ""
        self._undo: List[Message] = []
        self._last_seq, self._epoch = 0, None
        self._count = 0

    # ------------------------------------------------------------ 看得到的内容

    def strokes(self) -> List[Stroke]:
        shown = copy.deepcopy(self._confirmed)
        for item in self.outbox:
            apply(shown, item["op"])
        return sorted(shown.values(), key=lambda one: one["n"])

    def view(self) -> Dict[str, Any]:
        names = [item["op"]["meta"]["name"] for item in self.outbox if item["op"]["op"] == "meta"]
        return {"name": [self._name, *names][-1], "strokes": ink.by_id(self.strokes())}

    # ------------------------------------------------------------ 本机的改动

    def new_id(self) -> str:
        self._count += 1
        return f"{self.name}-{self._count}"

    def _act(self, op: Message, back: Optional[Message] = None) -> None:
        item = {"cid": f"cid-{self.new_id()}", "op": copy.deepcopy(op)}
        if back is not None:
            self._undo.append(copy.deepcopy(back))
        self.outbox.append(item)
        if self.joined:
            self._send(item)

    def _send(self, item: Dict[str, Any]) -> None:
        self.wire.append({"t": "op", "cid": item["cid"], "board": self.board, "op": copy.deepcopy(item["op"])})

    def add(self, strokes: List[Stroke]) -> None:
        self._act(ink.add(*strokes), ink.remove(*(one["id"] for one in strokes)))

    def update(self, strokes: List[Stroke]) -> None:
        shown = ink.by_id(self.strokes())
        self._act(ink.update(*strokes), ink.update(*(shown[one["id"]] for one in strokes)))

    def remove(self, ids: List[str]) -> None:
        shown = ink.by_id(self.strokes())
        self._act(ink.remove(*ids), ink.restore(*(shown[one] for one in ids)))

    def mask(self, stroke_id: str, chains: List[List[float]]) -> None:
        self._act(ink.mask(stroke_id, *chains))

    def tag(self, tags: List[Dict[str, Any]]) -> None:
        shown = ink.by_id(self.strokes())
        back = [{"id": one["id"], **{key: shown[one["id"]].get(key) for key in MARKS if key in one}} for one in tags]
        self._act(ink.tag(*tags), ink.tag(*back))

    def clear(self) -> None:
        self._act(ink.CLEAR, ink.restore(*self.strokes()))

    def rename(self, name: str) -> None:
        self._act(ink.rename(name))

    def undo(self) -> None:
        if self._undo:
            self._act(self._undo.pop())

    # ------------------------------------------------------------ 连接

    def hello(self) -> Message:
        return {
            "t": "hello",
            "v": 2,
            "client": self.name,
            "board": self.board,
            "since": self._last_seq,
            "epoch": self._epoch,
            # 没收到回执的那些：服务端认得的在 applied 里告诉这台，不用重发。不支持的服务端不理会这一项
            "pending": [item["cid"] for item in self.outbox],
        }

    def dropped(self) -> None:
        self.joined = False
        self.wire = deque()

    def receive(self, msg: Message) -> None:
        kind = msg["t"]
        if kind in ("init", "sync", "switch"):
            done = set(msg.get("applied") or [])
            self.outbox = [item for item in self.outbox if item["cid"] not in done]
            if kind == "sync":
                for op in msg["ops"]:
                    apply(self._confirmed, op)
            else:
                self._confirmed = ink.by_id(copy.deepcopy(msg["strokes"]))
            self._name = msg["board"]["name"]
            self.joined, self._last_seq, self._epoch = True, msg["seq"], msg["epoch"]
            for item in self.outbox:
                self._send(item)
        elif kind in ("ack", "op"):
            if kind == "ack":
                self.outbox = [item for item in self.outbox if item["cid"] != msg["cid"]]
                self._last_seq = max(self._last_seq, msg["seq"])
            op = msg.get("op")
            if op:
                self._last_seq = op["seq"]
                apply(self._confirmed, op)
                if op["op"] == "meta":
                    self._name = op["meta"]["name"]


class Pages:
    """一个 node 进程，里面可以有很多台 :class:`PageDevice`。"""

    def __init__(self, folder: Path):
        root = Path(__file__).resolve().parents[2]
        web = shutil.copytree(root / "packages" / "inksync" / "inksync" / "web", folder / "web")
        # 服务端给页面生成的那一份（inksync/server.py 的 serve_sdk）
        (web / "version.js").write_text(
            'export const VERSION = ""; export const BUILD = ""; export const PROTOCOL = 2;'
        )
        (folder / "package.json").write_text('{"type": "module"}')
        script = shutil.copy(Path(__file__).with_name("page_device.mjs"), folder)
        node = node_path()
        assert node, "没有 node"
        self._process = subprocess.Popen([node, script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self._made = 0

    def device(self, name: str, board: str) -> "PageDevice":
        self._made += 1
        return PageDevice(self, f"{self._made}", name, board)

    def ask(self, key: str, call: str, *args: Any) -> Any:
        assert self._process.stdin and self._process.stdout
        self._process.stdin.write(json.dumps([key, call, args]) + "\n")
        self._process.stdin.flush()
        answer = json.loads(self._process.stdout.readline() or '{"error": "node 自己退出了"}')
        assert "error" not in answer, f"页面代码出错：{answer['error']}"
        return answer

    def close(self) -> None:
        self._process.kill()
        self._process.communicate()


class PageDevice:
    """和 :class:`Device` 一样用，做事的是页面代码。"""

    def __init__(self, pages: Pages, key: str, name: str, board: str):
        self._pages, self._key, self.name = pages, key, name
        self.outbox: List[Dict[str, Any]] = []
        self.wire: Deque[Message] = deque()
        self.joined = False
        self._count = 0
        self._shown: Dict[str, Any] = {}
        self._ask("create", name, board)

    def _ask(self, call: str, *args: Any) -> Any:
        answer = self._pages.ask(self._key, call, *args)
        self.outbox, self.joined, self._shown = answer["outbox"], answer["joined"], answer["shown"]
        self.wire.extend(answer["sent"])
        return answer["value"]

    def strokes(self) -> List[Stroke]:
        return copy.deepcopy(self._shown["strokes"])

    def view(self) -> Dict[str, Any]:
        return {"name": self._shown["name"], "strokes": ink.by_id(self.strokes())}

    def new_id(self) -> str:
        self._count += 1
        return f"{self.name}-{self._count}"

    def add(self, strokes: List[Stroke]) -> None:
        self._ask("add", strokes)

    def update(self, strokes: List[Stroke]) -> None:
        self._ask("update", strokes)

    def remove(self, ids: List[str]) -> None:
        self._ask("remove", ids)

    def mask(self, stroke_id: str, chains: List[List[float]]) -> None:
        self._ask("mask", stroke_id, chains)

    def tag(self, tags: List[Dict[str, Any]]) -> None:
        self._ask("tag", tags)

    def clear(self) -> None:
        self._ask("clear")

    def rename(self, name: str) -> None:
        self._ask("rename", name)

    def undo(self) -> None:
        self._ask("undo")

    def send_plain(self, op: Message) -> None:
        self._ask("sendPlain", op)

    def forget_epoch(self) -> None:
        self._ask("forgetEpoch")

    def hello(self) -> Message:
        return self._ask("hello")

    def dropped(self) -> None:
        self._ask("dropped")
        self.wire = deque()

    def receive(self, msg: Message) -> None:
        self._ask("receive", msg)
