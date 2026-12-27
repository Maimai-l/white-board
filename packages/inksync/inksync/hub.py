"""一个空间的运行时：连接、内存中的白板、操作、广播、保存、释放和事件。

设计要点：

* **本地优先**。客户端先在本地画，再把操作发给服务端；服务端只负责编号、
  转发与持久化，不参与绘制判断，因此本地书写不会被网络拖慢。
* **单调序号**。每个被接受的操作拿到一个递增 ``seq``；客户端记住自己收到
  的最后一个 ``seq``，断线重连时带上它，服务端补发缺失的操作；缺口太大
  （超出历史窗口）则直接补发整块白板。
* **保存不阻塞同步**。事件循环线程中只复制内容，编码和写盘在工作线程中进行；
  用改动计数判断保存期间是否又有新改动（docs/design/inksync-redesign.zh-CN.md 4.3 节）。
* **每条连接同一时间显示一块白板**，可以切换；操作带着自己所属的白板，
  切换之前没送达的操作照样落到原来那块。

所有方法都在事件循环线程中调用。
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import hmac
import logging
import re
import secrets
import time
import zlib
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Awaitable, Callable, Deque, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from . import kinds, models, moves, textmerge
from .policy import DefaultPolicy, Policy, Principal, RateLimiter
from .storage import (
    APART,
    AWAY,
    BATCH_RE,
    MARK_RE,
    NEWER,
    OLDER,
    BoardFileError,
    FileStorage,
    Look,
)

log = logging.getLogger(__name__)

# 保留的操作历史条数，决定断线多久之后需要全量补齐。
OPS_HISTORY = 4000
AUTOSAVE_INTERVAL = 3.0
IDLE_UNLOAD = 120.0
# 一次保存这么多秒还没有结果，就当没存上告诉用户：网络盘、外置盘没有响应
SLOW_SAVE = 20.0
# 只读地开着的白板，文件看着能读、读出来还是不行：隔多久再试一次（秒）。读不全的新文件也隔这么久再比
RETRY_OUTSIDE = 10.0
# 开着的白板文件被别处换成旧的，内存里的最多写回去几次：同步盘一再放回旧的那份时，不封顶会没完没了地互相换。
# 到了次数就等下次改动、释放或退出时再写
WRITE_BACKS = 3
# 解锁时文件又变了，最多重读几次
READ_AGAIN = 3
# 一台设备收得慢时，别的设备最多等它这么久（秒）
SLOW_SEND = 1.0
# 书写类操作：换了白板之后才送到的也收（见 Hub._late_ink），清空和改元数据不收
INK_OPS = frozenset({"add", "restore", "update", "remove", "mask", "tag"})
# epoch 的签名密钥在 space.json 里的键（见 Hub.new_epoch）
EPOCH_KEY = "epoch_key"
# epoch 签发 30 天之后不再是「打开过这块白板」的凭据；签发超过一天的，再打开时换一个新的
EPOCH_TTL = 30 * 86400
EPOCH_RENEW = 86400
# 记住最近这么多个收下的操作编号，见 Hub._remember
APPLIED_HISTORY = 20000
# 操作编号的样子。会存进白板文件，所以只记得住这样的；别的样子照样做，只是重发时认不出来。和版本编号
# （storage.MARK_RE）一样的不记：文件里两种放在一起
CID_RE = re.compile(rf"(?!{MARK_RE.pattern}\Z)[!-~]{{1,128}}")
# 一条消息的 ``pending`` 里最多认领这么多个，见 Hub.open
MAX_CLAIMS = 5000
# 合并一条消息里的文字框最多比多少步（textmerge.Work）：前一个数以内直接合，约 10 毫秒；超过的拿到别的线程里
# 合，别的设备照常收发，最多约 2 秒。合的时候框又变了就重来，这么多次还不行就地用便宜的办法合
MERGE_STEPS = 20_000
MERGE_STEPS_ASIDE = 3_000_000
MERGE_ATTEMPTS = 3
# 元数据和全部笔画，换成什么样：:meth:`Hub.replace_board` 的后三样
Rebuild = Callable[
    [Dict[str, Any], List[Dict[str, Any]]],
    Tuple[Dict[str, Any], List[Dict[str, Any]], Optional[Tuple[float, float]]],
]


def _list(value: Any) -> List[Any]:
    """线上数据里本该是列表的字段：不是列表就当空的，不能让切片或遍历抛错。"""
    return value if isinstance(value, list) else []


def _copy_meta(meta: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(meta)
    for key in ("canvas", "background", "data"):
        if isinstance(out.get(key), dict):
            out[key] = dict(out[key])
    if isinstance(out.get("layers"), list):
        out["layers"] = [dict(layer) for layer in out["layers"]]
    return out


class Released(NamedTuple):
    """从内存里释放了的白板。再载入时文件还是那时的样子（``version`` 是内容的摘要）才接着用。"""

    epoch: str
    seq: int
    version: Optional[bytes]
    gone: Dict[str, Dict[str, Any]]
    unlocked: bool


class BoardRuntime:
    """一块白板在内存中的状态。

    ``problem`` 不为空时这块白板是**锁住的**：磁盘上的文件没能完整读出来
    （损坏、个别笔画解不开、或者是更新的版本写的）。锁住的白板照常显示读得出来
    的内容，但不接受笔画上的任何修改，自动保存也不写它——写回就会用残缺的内容
    盖掉原件。用户确认之后可以解锁（见 :meth:`Hub.unlock`），解锁前先备份原文件。
    """

    def __init__(
        self,
        meta: Dict[str, Any],
        strokes: List[Dict[str, Any]],
        problem: Optional[Dict[str, Any]] = None,
        epoch: Optional[str] = None,
        seq: int = 0,
        cids: Iterable[str] = (),
    ):
        self.meta = meta
        self.problem = problem
        # 每次服务进程把白板载入内存都换一个 epoch：重启后序号从头开始，旧客户端拿着
        # 重启前的序号来续传会被识别出来，改发整块白板。进程内释放后再载入沿用原来的。
        self.epoch = epoch or models.new_id()
        self.strokes: "OrderedDict[str, Dict[str, Any]]" = OrderedDict((s["id"], s) for s in strokes)
        self.seq = seq
        # 这份内容里已经算上的操作编号，旧的在前。和内容在同一次写盘里存下，见 Hub._remember
        self.cids: "OrderedDict[str, None]" = OrderedDict.fromkeys(cids)
        self.ops: Deque[Dict[str, Any]] = deque(maxlen=OPS_HISTORY)
        self.next_n = max((s.get("n", 0) for s in strokes), default=-1) + 1
        # 删掉、清空的里面，旧版本的页面不认识的那些：撤销时发来的可能缺字段，见 models.with_own_fields、with_needed
        self.gone: Dict[str, Dict[str, Any]] = {}
        # 删掉、清空的每一样，那一刻的分组和锁定：撤销放回来时照它的，发来的可能是更早的，旧版本的页面发来的根本没有
        self.gone_marks: Dict[str, Tuple[Any, ...]] = {}
        self.unlocked = False  # 选过「仍然编辑」
        self.version = 0  # 每次改动加一
        self.saved_version = 0  # 已写盘的版本
        self.saving: Optional[Future] = None
        self.saving_since = 0.0
        self.save_again = False  # 正在存的那份存完马上再存一次，见 Hub._save_soon
        self.last_used = time.monotonic()
        # 文件在别处被换掉，见 Hub._check_files：看过、不用再管的那份；一再换成旧的、先不写回去的那份
        self.accepted: Optional[Look] = None
        self.apart: Optional[Look] = None
        self.stranded = False  # 文件换成了认不出先后的一份，内存里的没能另存：退出就没了
        self.write_backs = 0
        self.retry_at = 0.0
        # 只读的白板：改元数据、重读、解除只读一次只做一样
        self.gate = asyncio.Lock()

    @property
    def locked(self) -> bool:
        return self.problem is not None

    @property
    def dirty(self) -> bool:
        return self.version > self.saved_version

    @property
    def at_risk(self) -> bool:
        """有内容只在内存里，现在退出就没了。"""
        return self.dirty or self.stranded

    def touch(self) -> None:
        self.last_used = time.monotonic()

    # 内容，和做操作时一起变的那些
    _CONTENT = ("meta", "strokes", "seq", "epoch", "ops", "next_n", "gone", "gone_marks", "version")

    def copy(self) -> "BoardRuntime":
        """内容一样的另一份，改它不影响这一份。"""
        out = BoardRuntime(_copy_meta(self.meta), [dict(one) for one in self.strokes.values()], self.problem)
        out.seq, out.epoch, out.next_n, out.version = self.seq, self.epoch, self.next_n, self.version
        out.ops, out.gone, out.gone_marks = self.ops.copy(), dict(self.gone), dict(self.gone_marks)
        return out

    def take(self, other: "BoardRuntime") -> None:
        """换成 ``other`` 的内容。"""
        for name in self._CONTENT:
            setattr(self, name, getattr(other, name))
        self.touch()

    def unsave(self) -> None:
        """文件里已经不是存进去的那份了：照没存过处理，下一次保存会写。"""
        self.saved_version = min(self.saved_version, self.version - 1)

    # ------------------------------------------------------------- 操作应用

    def _record(self, op: Dict[str, Any], touch: bool = True) -> Dict[str, Any]:
        self.seq += 1
        op["seq"] = self.seq
        self.ops.append(op)
        self.version += 1
        if touch:
            self.meta["updated"] = models.now()
        self.touch()
        return op

    def _forget_stroke(self, stroke: Dict[str, Any]) -> None:
        self.gone_marks[stroke["id"]] = tuple(stroke.get(key) for key in models.MARKS)
        if models.is_unknown(stroke) or kinds.of(stroke).needs:
            self.gone[stroke["id"]] = stroke

    def _completed(self, strokes: Any) -> Any:
        """收到的几笔里，旧版本的页面发来时缺了必填字段的，照板上（或者刚删掉的）那一份补齐。"""
        if not isinstance(strokes, list):
            return []
        return [
            models.with_needed(one, self.strokes.get(one["id"]) or self.gone.get(one["id"]))
            if isinstance(one, dict) and isinstance(one.get("id"), str)
            else one
            for one in strokes
        ]

    def _insert(self, stroke: Dict[str, Any], keep_order: bool) -> Dict[str, Any]:
        stroke = models.with_own_fields(stroke, self.gone.pop(stroke["id"], None))
        marks = self.gone_marks.pop(stroke["id"], None)
        if marks is not None:
            stroke = models.with_tag(stroke, dict(zip(models.MARKS, marks)))
        if keep_order and "n" in stroke:
            self.next_n = max(self.next_n, stroke["n"] + 1)
        else:
            stroke["n"] = self.next_n
            self.next_n += 1
        self.strokes[stroke["id"]] = stroke
        return stroke

    def apply(
        self,
        raw: Any,
        allow_src: Callable[[str], bool] = models.default_allow_src,
        validate_data: Optional[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = None,
        touch: bool = True,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """校验并应用一个操作：整条做，或者整条不做。一条里有多少笔不另外设上限（消息本身最多 8 MB）：
        以前只取前 2000 笔，多出来的不声不响就没了；有几笔不合法时也是，发来的设备一直显示着别人看不到的内容。

        返回 ``(规范化并带 seq 的操作, None)``；
        没有产生改动时返回 ``(None, None)``；不收时返回 ``(None, 原因)``，不合法是 ``"invalid"``。"""
        if not isinstance(raw, dict):
            return None, "invalid"
        if self.locked:
            return None, "locked"
        kind = raw.get("op")

        if kind in ("add", "restore"):
            given = self._completed(raw.get("strokes"))
            if any(map(models.lost_needed, given)):
                # 同下面的 lost_own_fields：应用重启过，不记得原来的了，页面自己留着
                log.warning("BoardRuntime.apply：发来的内容没有自己的字段，也没有原来的可补，不收")
                return None, "invalid" if len(given) > 1 else "error"
            strokes = models.incoming_strokes(given)
            if not strokes:
                return None, "invalid"
            for one, stroke in zip(given, strokes):
                if stroke["id"] in self.strokes or stroke["id"] in self.gone:
                    continue
                if models.lost_own_fields(one, stroke):
                    # 应用重启过，不记得原来的了。存成钢笔就再也找不回来；页面留着完整的那份（error 是「留着，
                    # 以后再试」）。和别的一起发来的先回 invalid，页面会拆成一笔一条再发
                    log.warning(
                        "BoardRuntime.apply：%s %s 没有自己的字段，也没有原来的可补，不收", one["tool"], stroke["id"]
                    )
                    return None, "invalid" if len(strokes) > 1 else "error"
            keep_order = kind == "restore"
            accepted: List[Dict[str, Any]] = []
            for stroke in strokes:
                if stroke["id"] in self.strokes:
                    continue  # 重复 id 直接忽略，重连重发时不会画两遍
                accepted.append(self._insert(stroke, keep_order))
            if not accepted:
                return None, None
            return self._record({"op": "add", "strokes": accepted}), None

        if kind == "update":
            # 用新的整笔数据换掉已有的笔画（套索移动、缩放）。给的是结果不是增量：同一个
            # update 再来一遍（重连重发、回执晚到）什么都不变，不会挪两次。顺序 n 不变。
            # 换的是整个字典，不原地改：工作线程里正在编码的副本不受影响。
            strokes = models.incoming_strokes(self._completed(raw.get("strokes")))
            if not strokes:
                return None, "invalid"
            changed = []
            for stroke in strokes:
                old = self.strokes.get(stroke["id"])
                if old is None:
                    continue
                stroke = models.with_marks_of(models.with_own_fields({**stroke, "n": old["n"]}, old), old)
                if stroke == old:
                    continue
                self.strokes[stroke["id"]] = stroke
                changed.append(stroke)
            if not changed:
                return None, None
            return self._record({"op": "update", "strokes": changed}), None

        if kind == "remove":
            ids = [i for i in models.sanitize_ids(raw.get("ids")) if i in self.strokes]
            if not ids:
                return None, None
            for stroke_id in ids:
                if stroke_id in self.strokes:  # 同一个编号可能写了两遍
                    self._forget_stroke(self.strokes.pop(stroke_id))
            return self._record({"op": "remove", "ids": ids}), None

        if kind == "mask":
            # 遮罩发的是全量而不是增量：遮罩本来就小，全量在断线重连、乱序到达
            # 的情况下都不会错，不用管顺序。遮罩整体赋值或删除，不原地修改列表，
            # 工作线程里正在编码的副本不受影响。
            masks = models.incoming_masks(raw.get("masks"))
            if masks is None:
                return None, "invalid"
            changed: List[Dict[str, Any]] = []
            for stroke_id, mask in masks:
                stroke = self.strokes.get(stroke_id)
                if stroke is None or not kinds.of(stroke).erasable:
                    continue  # 文字框、不认识的内容擦不掉：1.3.3 的页面还会发
                if mask == stroke.get("m", []):
                    continue
                if mask:
                    stroke["m"] = mask
                else:
                    stroke.pop("m", None)
                changed.append({"id": stroke["id"], "m": mask})
            if not changed:
                return None, None
            return self._record({"op": "mask", "masks": changed}), None

        if kind == "tag":
            tags = models.incoming_tags(raw.get("tags"))
            if tags is None:
                return None, "invalid"
            done = []
            for tag in tags:
                old = self.strokes.get(tag["id"])
                stroke = None if old is None else models.with_tag(old, tag)
                if stroke == old:
                    continue
                self.strokes[tag["id"]] = stroke
                done.append(tag)
            if not done:
                return None, None
            return self._record({"op": "tag", "tags": done}), None

        if kind == "clear":
            if not self.strokes:
                return None, None
            for stroke in self.strokes.values():
                self._forget_stroke(stroke)
            self.strokes.clear()
            return self._record({"op": "clear"}), None

        if kind == "meta":
            merged = models.apply_meta_patch(self.meta, raw.get("meta"), allow_src)
            if merged is None:
                return None, "invalid"
            if validate_data is not None and merged.get("data") != self.meta.get("data"):
                data = validate_data(merged["data"])
                if data is None:
                    return None, "invalid"
                merged["data"] = models.sanitize_data(data) or {}
            if merged == self.meta:
                return None, None
            self.meta = merged
            return self._record({"op": "meta", "meta": _copy_meta(merged)}, touch), None

        return None, "invalid"

    # --------------------------------------------------------------- 同步

    def ops_since(self, since: int) -> Optional[List[Dict[str, Any]]]:
        """返回 ``seq > since`` 的操作；历史不足以补齐时返回 None。"""
        if since == self.seq:
            return []
        if since > self.seq:
            return None
        if not self.ops or self.ops[0]["seq"] > since + 1:
            return None
        return [op for op in self.ops if op["seq"] > since]

    def stroke_list(self) -> List[Dict[str, Any]]:
        # 两台设备离线时发出的序号会相同，这时按 id 排，和 iPad 上的内核（item.rs 的 order）一样
        return sorted(self.strokes.values(), key=lambda s: (s.get("n", 0), s["id"]))


class Conn:
    """一条连接。``principal`` 在连接建立时确定；``board`` 是它当前显示的白板。

    ``ext`` 留给扩展保存自己的状态（例如白板应用记下「跟随当前白板」）。"""

    __slots__ = (
        "id",
        "ws",
        "principal",
        "request",
        "device",
        "board",
        "readonly",
        "caps",
        "legacy",
        "ext",
        "connected_at",
        "hub",
        "backlog",
        "opened",
        "asks",
        "sent",
    )

    def __init__(
        self,
        hub: "Hub",
        client_id: str,
        ws: Any,
        principal: Principal,
        request: Any = None,
        device: str = "",
        readonly: bool = False,
        legacy: bool = False,
    ):
        self.hub = hub
        self.backlog: Set["asyncio.Future[None]"] = set()  # 还没写出去、已经不再等的消息
        self.id = client_id
        self.ws = ws
        self.principal = principal
        self.asks = False  # 重连时会问哪些操作已经收过（``pending``）
        self.sent: Set[str] = set()  # 不会问的，在这条连接上送到过哪些，见 Hub._seen
        self.request = request
        self.device = device
        self.board: Optional[str] = None
        # 这条连接正当打开过的白板 → 当时的 epoch，见 Hub._late_ink
        self.opened: Dict[str, str] = {}
        self.readonly = readonly
        self.caps: Dict[str, bool] = {}
        self.legacy = legacy
        self.ext: Dict[str, Any] = {}
        self.connected_at = time.time()

    async def send(self, message: Dict[str, Any]) -> None:
        await self.hub.send(self, message)


Handler = Callable[[Conn, Dict[str, Any]], Awaitable[None]]


class Hub:
    """一个空间：见模块说明。"""

    def __init__(
        self,
        storage: FileStorage,
        policy: Optional[Policy] = None,
        autosave: float = AUTOSAVE_INTERVAL,
        idle_unload: float = IDLE_UNLOAD,
        accept_v1: bool = False,
    ):
        self.storage = storage
        self.policy = policy or DefaultPolicy()
        self.autosave = autosave
        self.idle_unload = idle_unload
        # 1.0.x 页面（hello 里没有 v）是否接受，见 docs/design/inksync-redesign.zh-CN.md 7.3 节
        self.accept_v1 = accept_v1
        self.name = ""
        self.conns: Dict[str, Conn] = {}
        self._runtimes: Dict[str, BoardRuntime] = {}
        self._retained: Dict[str, Released] = {}
        self._check: Optional[asyncio.Task] = None
        self._unsaved: Dict[str, str] = {}  # 没存上、还在内存里的白板和原因，见 _not_saved
        self._told: Optional[str] = None  # 上次告诉各设备的原因，None 是都存上了
        self._telling: Set[asyncio.Task] = set()
        self._loading: Dict[str, "asyncio.Future[Optional[BoardRuntime]]"] = {}
        self._deleted: set = set()
        # 临时白板：只在内存中，不写盘、不进索引，见 create_transient
        self._transient: set = set()
        self._io = ThreadPoolExecutor(max_workers=2, thread_name_prefix="inksync-io")
        self._handlers: Dict[str, Handler] = {}
        self._events: Dict[str, List[Callable[..., Any]]] = {}
        self._hello: Optional[Callable[[Conn, Dict[str, Any]], Awaitable[Optional[str]]]] = None
        self._encoder: Optional[Callable[[Conn, Dict[str, Any]], Optional[Dict[str, Any]]]] = None
        self._limiter = RateLimiter()
        self._task: Optional[asyncio.Task] = None
        self._epoch_key: Optional[bytes] = None
        # 这次运行的编号，随 hello 的应答发出去：客户端靠它知道服务端还记不记得以前收过什么
        self.run = models.new_id()
        # 收下的操作的 cid，旧的在前，见 _remember
        self._applied: "OrderedDict[str, str]" = OrderedDict()
        # 客户端重连时说「这几步还没有回执」：之后只认这条连接送来的，见 open
        self._claimed: "OrderedDict[str, Optional[Conn]]" = OrderedDict()

    # ------------------------------------------------------------ epoch

    def _key(self) -> bytes:
        """签 epoch 用的密钥：每个空间一把，第一次用时生成，存在 ``space.json`` 里，重启后还是它。"""
        if self._epoch_key is None:
            saved = self.storage.kv.get(EPOCH_KEY)
            if not isinstance(saved, str) or len(saved) < 32:
                saved = secrets.token_hex(32)
                try:
                    self.storage.kv.set(EPOCH_KEY, saved)
                except (OSError, ValueError) as exc:
                    log.warning("hub._key：密钥存不下，重启后认不出之前发的 epoch：%s", exc)
            self._epoch_key = saved.encode("utf-8")
        return self._epoch_key

    def _sign(self, board_id: str, nonce: str) -> str:
        return hmac.new(self._key(), f"{board_id}:{nonce}".encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:32]

    @staticmethod
    def _tag(meta: Dict[str, Any]) -> str:
        """这块白板的标记，由 id 和新建的时刻算出来：删掉之后用同一个 id 新建的是另一块，标记不同；重启、文件移走
        又放回来的还是它。"""
        return hashlib.sha256(f"{meta['id']}:{meta.get('created')!r}".encode("utf-8")).hexdigest()[:8]

    def _namesake(self, runtime: BoardRuntime, epoch: Any) -> bool:
        """``epoch`` 是不是另一块 id 相同、已经删掉的白板的。没有标记的（旧版本发的）、不是这里签发的不算。"""
        if not self._signed(runtime.meta["id"], epoch):
            return False
        parts = epoch.partition("-")[0].split(".")
        return len(parts) >= 3 and parts[2] != self._tag(runtime.meta)

    def new_epoch(self, meta: Dict[str, Any]) -> str:
        """新的 epoch：``<随机>.<签发时刻>.<白板的标记>-<签名>``，内容整块挪过的白板再加一段 ``.<版面>``
        （moves.py）。

        epoch 只随快照发给打开这块白板的连接，带着签名，所以它同时是「打开过这块白板」的凭据：
        服务端不用记住谁打开过什么，重启之后照样认得（:meth:`issued`）。"""
        nonce = f"{models.new_id()}.{int(time.time())}.{self._tag(meta)}"
        layout = moves.layout_of(meta)
        if layout != moves.START:
            nonce = f"{nonce}.{layout}"
        return f"{nonce}-{self._sign(meta['id'], nonce)}"

    def issued(self, board_id: str, epoch: Any) -> bool:
        """``epoch`` 是不是这个空间最近 30 天内为 ``board_id`` 发出去的（可以是重启之前、释放之前的）。"""
        return self._signed(board_id, epoch) and self._epoch_age(epoch) < EPOCH_TTL

    def _signed(self, board_id: str, epoch: Any) -> bool:
        if not isinstance(epoch, str) or len(epoch) > 128:
            return False
        nonce, _, signature = epoch.partition("-")
        expected = self._sign(board_id, nonce)
        return hmac.compare_digest(signature.encode("utf-8", "replace"), expected.encode("utf-8"))

    @staticmethod
    def _epoch_age(epoch: str) -> float:
        """签发了多久（秒）；看不出来的当成很久以前。"""
        stamp = epoch.partition("-")[0].split(".")[1:2]
        return time.time() - int(stamp[0]) if stamp and stamp[0].isdecimal() else float("inf")

    def recall(self, conn: Conn, board_id: Any, epoch: Any) -> None:
        """重连的 ``hello`` 带着上次那块白板和它的 epoch：对得上就记下这条连接打开过它。
        旧页面不会在操作里带 epoch，靠这里认。"""
        if isinstance(board_id, str) and self.issued(board_id, epoch):
            conn.opened.setdefault(board_id, epoch)

    # ------------------------------------------------------------ 扩展

    def on(self, event: str, callback: Callable[..., Any]) -> Callable[[], None]:
        """``created``、``saved``、``deleted``：``callback(board_id, meta)``；``failed``：``callback(board_id, reason)``，
        没存上，内容还在内存里、之后会再试，``reason`` 是 ``full``（磁盘满）或 ``error``，存上之前只说一次；``kept``：
        ``callback(board_id, meta)``，文件在别处改过，那一份另存成了这块新白板（在 ``created`` 之后）；
        ``changed``：``callback(board_id, meta, op)``；``attached``：``callback(conn)``，握手完成、
        连接登记之后（第一份快照发出之前）；``detached``：``callback(conn)``，连接断开时。
        返回取消订阅的函数。"""
        self._events.setdefault(event, []).append(callback)
        return lambda: self._events.get(event, []).remove(callback) if callback in self._events.get(event, []) else None

    def _emit(self, event: str, *args: Any) -> None:
        for callback in list(self._events.get(event, [])):
            try:
                callback(*args)
            except Exception:  # noqa: BLE001 - 使用者的回调出错不能影响同步
                log.exception("事件 %s 的回调出错", event)

    def register(self, name: str, handler: Handler) -> None:
        """注册一种扩展消息。``handler(conn, msg)`` 是协程函数。"""
        from .server import CORE_MESSAGES

        if name in CORE_MESSAGES:
            raise ValueError(f"{name} 是核心消息")
        self._handlers[name] = handler

    def handler(self, name: str) -> Optional[Handler]:
        return self._handlers.get(name)

    def set_hello(self, handler: Callable[[Conn, Dict[str, Any]], Awaitable[Optional[str]]]) -> None:
        """``hello`` 带 ``follow`` 或没有 ``board`` 时，由 ``handler(conn, msg)`` 决定打开哪块白板。"""
        self._hello = handler

    @property
    def hello_handler(self):
        return self._hello

    def set_encoder(self, encoder: Callable[[Conn, Dict[str, Any]], Optional[Dict[str, Any]]]) -> None:
        """发给每个连接的每条消息先经过 ``encoder(conn, msg)``；返回 None 表示不发。"""
        self._encoder = encoder

    # ------------------------------------------------------------ 查询

    def board_meta(self, board_id: str) -> Optional[Dict[str, Any]]:
        runtime = self._runtimes.get(board_id)
        if runtime is not None:
            return _copy_meta(runtime.meta)
        return self.storage.get_meta(board_id)

    def exists(self, board_id: str) -> bool:
        if board_id in self._transient:
            return True
        return board_id not in self._deleted and self.storage.exists(board_id)

    def is_transient(self, board_id: str) -> bool:
        return board_id in self._transient

    def list_boards(self, offset: int = 0, limit: Optional[int] = 100, prefix: str = "", order: Any = "updated"):
        return self.storage.list(offset=offset, limit=limit, prefix=prefix, order=order)

    def count(self, prefix: str = "") -> int:
        return self.storage.count(prefix)

    def connections(self) -> List[Conn]:
        return list(self.conns.values())

    def runtime(self, board_id: str) -> Optional[BoardRuntime]:
        """已经在内存中的白板；没有载入时返回 None。"""
        return self._runtimes.get(board_id)

    def is_loading(self, board_id: str) -> bool:
        """正在从磁盘读进来。"""
        return board_id in self._loading

    def loaded(self) -> List[str]:
        return list(self._runtimes)

    # ------------------------------------------------------------ 载入

    def _install(self, board_id: str, result) -> BoardRuntime:
        meta, strokes, problem = result
        cids = getattr(result, "cids", ())
        indexed = self.storage.get_meta(board_id)
        if indexed is not None and not self.storage.board_path(board_id).exists():
            meta = indexed  # 新建之后还没写过盘
        before = self._retained.pop(board_id, None)
        if before and before.unlocked and problem and self.storage.still_unlocked(board_id, before.version):
            log.info("hub._install：白板 %s 解除过只读，文件没有在别处改过，接着能写", board_id)
            problem = None
        if before and (before.version is None or before.version != self.storage.version_of(board_id)):
            log.info("hub._install：白板 %s 释放之后文件变了，连着旧内容的设备要整块重取", board_id)
            before = None
        epoch, seq = (before.epoch, before.seq) if before else (self.new_epoch({**meta, "id": board_id}), 0)
        runtime = BoardRuntime(meta, strokes, problem, epoch, seq, cids)
        if before:
            runtime.gone, runtime.unlocked = before.gone, before.unlocked
        self._runtimes[board_id] = runtime
        return runtime

    def board(self, board_id: str) -> BoardRuntime:
        """取内存中的白板，没有就在当前线程同步读入。扩展和测试用；协议处理用 :meth:`load`。"""
        runtime = self._runtimes.get(board_id)
        if runtime is None:
            runtime = self._install(board_id, self.storage.read_file(board_id))
        runtime.touch()
        return runtime

    async def load(self, board_id: str) -> Optional[BoardRuntime]:
        """取内存中的白板，没有就在工作线程中读入。白板不存在或已删除时返回 None。
        同一块白板同时只有一个载入任务。"""
        runtime = self._runtimes.get(board_id)
        if runtime is not None:
            runtime.touch()
            return runtime
        if not self.exists(board_id):
            return None
        pending = self._loading.get(board_id)
        if pending is not None:
            return await asyncio.shield(pending)
        loop = asyncio.get_running_loop()
        future: "asyncio.Future[Optional[BoardRuntime]]" = loop.create_future()
        self._loading[board_id] = future
        try:
            result = await loop.run_in_executor(self._io, self.storage.read_file, board_id)
            if board_id in self._deleted or not self.storage.exists(board_id):
                runtime = None
            else:
                runtime = self._runtimes.get(board_id) or self._install(board_id, result)
                runtime.touch()
            future.set_result(runtime)
            return runtime
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            self._loading.pop(board_id, None)
            if not future.done():
                future.cancel()
            elif future.exception() is not None:
                future.exception()  # 已取走，避免「从未取出的异常」警告

    async def strokes(self, board_id: str) -> Optional[List[Dict[str, Any]]]:
        """当前全部笔画的副本，按层叠顺序；白板不存在时返回 None。"""
        runtime = await self.load(board_id)
        if runtime is None:
            return None
        return [dict(s) for s in runtime.stroke_list()]

    # ------------------------------------------------------------ 新建、修改、删除

    async def create_board(
        self, board_id: Optional[str], spec: Optional[Dict[str, Any]] = None, meta: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """由服务端新建白板。``spec`` 与前端的 ``create`` 相同；已存在或不合法时抛 ValueError。

        ``meta`` 直接给出完整元数据（扩展用，例如白板应用的文档板）。"""
        if meta is None:
            if board_id is not None and not models.is_board_id(board_id):
                raise ValueError("白板 id 不合法")
            meta = models.new_board_meta(board_id, spec, self.policy.allow_src)
            if meta["data"]:
                data = self.policy.validate_data(meta["data"])
                if data is None:
                    raise ValueError("data 不合法")
                meta["data"] = models.sanitize_data(data) or {}
        else:
            meta = models.sanitize_meta(meta, self.policy.allow_src)
        board_id = meta["id"]
        if self.storage.exists(board_id) or board_id in self._transient:
            raise ValueError(f"白板 {board_id} 已存在")
        self._deleted.discard(board_id)
        self._retained.pop(board_id, None)
        loop = asyncio.get_running_loop()
        mtime = await loop.run_in_executor(self._io, self.storage.write_file, meta, [])
        self.storage.put_meta(meta, mtime)
        self._runtimes[board_id] = BoardRuntime(dict(meta), [], epoch=self.new_epoch(meta))
        log.info("新建白板 %s（空间 %r）", board_id, self.name)
        self._emit("created", board_id, _copy_meta(meta))
        return _copy_meta(meta)

    def create_transient(self, board_id: str, spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """新建一块临时白板：只在内存中，从不写盘，不进索引（``list_boards``、``count`` 中没有），
        也不会被释放。服务端重启或 :meth:`drop_transient` 之后就没有了。其余与普通白板相同：
        连接可以打开、书写、撤销，操作照常广播。已存在时抛 ValueError。"""
        if not models.is_board_id(board_id):
            raise ValueError("白板 id 不合法")
        if self.exists(board_id):
            raise ValueError(f"白板 {board_id} 已存在")
        meta = models.new_board_meta(board_id, spec, self.policy.allow_src)
        self._deleted.discard(board_id)
        self._retained.pop(board_id, None)
        self._transient.add(board_id)
        self._runtimes[board_id] = BoardRuntime(dict(meta), [], epoch=self.new_epoch(meta))
        log.info("新建临时白板 %s（空间 %r）", board_id, self.name)
        return _copy_meta(meta)

    def drop_transient(self, board_id: str) -> bool:
        """丢掉一块临时白板及其全部内容。之后针对它的操作被拒绝（``deleted``）。
        显示它的连接不会收到通知，由调用方决定把它们移到哪里。"""
        if board_id not in self._transient:
            return False
        self._transient.discard(board_id)
        self._runtimes.pop(board_id, None)
        log.info("丢弃临时白板 %s（空间 %r）", board_id, self.name)
        return True

    async def edit_meta(
        self, board_id: str, patch: Dict[str, Any], touch: bool = True, quiet: bool = False
    ) -> Optional[Dict[str, Any]]:
        """服务端修改元数据：不受规则限制，记入操作并发给显示这块白板的连接。

        ``touch`` 为 False 时不改 ``updated``（例如改名、归类这类整理动作）。
        ``quiet`` 为 True 时只改元数据、不记操作也不广播，由调用方自己通知（例如白板
        应用改名之后发整份白板列表）。
        返回新的元数据；白板不存在、patch 不合法或没有改动时返回 None。"""
        runtime = await self.load(board_id)
        while runtime is not None and runtime.locked:
            async with runtime.gate:
                if self._runtimes.get(board_id) is runtime and runtime.locked:
                    return await self._edit_locked(board_id, runtime, patch)
            runtime = await self.load(board_id)  # 等的这会儿文件读出来了，换了一份
        if runtime is None:
            return None
        if quiet:
            merged = models.apply_meta_patch(runtime.meta, patch, self.policy.allow_src)
            if merged is None or merged == runtime.meta:
                return None
            runtime.meta = merged
            runtime.version += 1
            if board_id not in self._transient:
                self.storage.put_meta(runtime.meta)
                self._save_soon(board_id, runtime)
            return _copy_meta(runtime.meta)
        op, _reason = runtime.apply({"op": "meta", "meta": patch}, self.policy.allow_src, touch=touch)
        if op is None:
            return None
        await self._after_op(board_id, runtime, op, source=None)
        return _copy_meta(runtime.meta)

    async def _edit_locked(self, board_id: str, runtime: BoardRuntime, patch: Dict[str, Any]) -> Optional[Dict]:
        """锁住的白板不接受操作，自动保存也不写它：只改文件里的元数据，笔画原样保留。写不进去就是没改成。"""
        merged = models.apply_meta_patch(runtime.meta, patch, self.policy.allow_src)
        if merged is None or merged == runtime.meta:
            return None
        loop = asyncio.get_running_loop()
        try:
            mtime = await loop.run_in_executor(self._io, self.storage.rewrite_meta, merged)
        except (OSError, ValueError, zlib.error) as exc:
            log.error("白板 %s 改元数据时写文件失败：%s", board_id, exc)
            return None
        if mtime is None:
            return None  # 文件不在，rewrite_meta 里记过日志
        runtime.meta = merged
        self.storage.put_meta(merged, mtime)
        return _copy_meta(merged)

    async def replace_board(
        self,
        board_id: str,
        meta: Dict[str, Any],
        strokes: List[Dict[str, Any]],
        moved: Optional[Tuple[float, float]] = None,
    ) -> Optional[Dict[str, Any]]:
        """服务端把一块白板的元数据（含 ``canvas``）和全部笔画整块换掉。

        给不能拆成普通操作的改动用，例如文档板插入或删除空白页：后面的页和上面的笔迹
        整体挪动，画布也跟着变高或变矮。笔画保留原来的 id 和顺序。换一个 epoch，断线
        重连的设备拿到的是整块白板而不是旧的差量；正在显示这块白板的连接马上收到整块
        快照（``reply="switch"``，同一块白板，视图不动）。锁住的白板不换。

        ``moved``：``(at, dy)``，中心在 ``at`` 下面的笔画这次都挪了 ``dy``。给了的话，断线的设备按原来的位置
        写的，送到时也跟着挪（moves.py）。
        返回新的元数据；白板不存在、锁住或者内容不合法时返回 None。"""
        runtime = await self.load(board_id)
        if runtime is None or runtime.locked or not self._rebuild(runtime, meta, strokes, moved):
            return None
        runtime.touch()
        await self._after_rebuild(board_id, runtime)
        return _copy_meta(runtime.meta)

    def _rebuild(
        self,
        runtime: BoardRuntime,
        meta: Dict[str, Any],
        strokes: List[Dict[str, Any]],
        moved: Optional[Tuple[float, float]],
    ) -> bool:
        """把 ``runtime`` 里的整块换掉，返回换了没有。只动内存里的这一份。"""
        board_id = runtime.meta["id"]
        clean = models.sanitize_meta({**meta, "id": board_id}, self.policy.allow_src)
        for key in ("canvas", "layers", "data"):
            if clean.get(key) != meta.get(key, clean.get(key)):
                log.warning("白板 %s 整块替换时 %s 不合法，不换", board_id, key)
                return False
        kept = []
        for stroke in strokes:
            fixed = models.sanitize_stroke(stroke)
            if fixed is None:
                log.warning("白板 %s 整块替换时笔画 %r 不合法，不换", board_id, stroke.get("id"))
                return False
            if "n" in stroke:
                fixed["n"] = stroke["n"]
            kept.append(fixed)
        if moved is not None:
            clean["moves"] = moves.record(runtime.meta, *moved)
        clean["updated"] = models.now()
        runtime.meta = clean
        runtime.strokes = OrderedDict((stroke["id"], stroke) for stroke in kept)
        runtime.next_n = max((stroke.get("n", 0) for stroke in kept), default=-1) + 1
        runtime.ops.clear()
        runtime.epoch = self.new_epoch(clean)
        runtime.version += 1
        return True

    async def _after_rebuild(self, board_id: str, runtime: BoardRuntime) -> None:
        if board_id not in self._transient:
            self.storage.put_meta(runtime.meta)
            self._save_soon(board_id, runtime)
        for conn in self.connections():
            if conn.board == board_id:
                await self.open(conn, board_id, reply="switch")

    async def delete_board(self, board_id: str) -> bool:
        """删除白板。显示它的连接收到 ``deleted``；之后针对它的操作只回执，不应用。"""
        if board_id in self._transient:
            meta = self.board_meta(board_id) or {"id": board_id}
            self.drop_transient(board_id)
            self._emit("deleted", board_id, meta)
            for conn in self.connections():
                if conn.board == board_id:
                    await conn.send({"t": "deleted", "board": board_id})
            return True
        if not self.storage.exists(board_id) or board_id in self._deleted:
            return False
        self._deleted.add(board_id)
        runtime = self._runtimes.get(board_id)
        if runtime is not None and runtime.saving is not None:
            try:
                await asyncio.wrap_future(runtime.saving)
            except Exception:  # noqa: BLE001, S110 - 忽略：保存失败已在 _save_done 里记过日志，照样删
                pass
        self._runtimes.pop(board_id, None)
        self._retained.pop(board_id, None)
        meta = self.storage.get_meta(board_id) or {"id": board_id}
        self.storage.drop(board_id)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._io, self.storage.delete_file, board_id)
        self._announce_copies()
        log.info("删除白板 %s（空间 %r）", board_id, self.name)
        self._emit("deleted", board_id, meta)
        for conn in self.connections():
            if conn.board == board_id:
                await conn.send({"t": "deleted", "board": board_id})
        return True

    def is_deleted(self, board_id: str) -> bool:
        return board_id in self._deleted

    async def import_file(self, path: Path) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        """把存储目录之外的 ``.wbz`` 复制成一块新白板，返回 ``(meta, 原元数据, 原 id)``。
        文件读不出来时抛 :class:`BoardFileError`。"""
        return await self.adopt(path, models.new_id())

    async def adopt(self, path: Path, board_id: str, cids: bool = False) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
        """同 :meth:`import_file`，新白板的编号由调用方给，那个编号现在没有白板。``cids``：文件里记着的操作编号
        也留下。"""
        self._deleted.discard(board_id)
        self._retained.pop(board_id, None)
        loop = asyncio.get_running_loop()
        copied = await loop.run_in_executor(self._io, self.storage.copy_in, path, board_id, cids)
        meta, mtime, raw_meta, old_id = copied
        self.storage.put_meta(meta, mtime)
        self._emit("created", board_id, _copy_meta(meta))
        return meta, raw_meta, old_id

    async def unlock(self, board_id: str) -> bool:
        """解锁一块读不全的白板：先把原文件备份，之后照常编辑、存盘。备份失败就不解锁。

        文件这会儿变了（多半是下载完了）就先重读：屏幕上还是没读全的那份，照它解锁、存盘，刚回来的内容就被
        换掉了。重读之后完整了的，不用再解锁。"""
        for _ in range(READ_AGAIN):
            runtime = await self.load(board_id)
            if runtime is None or not runtime.locked:
                break
            loop = asyncio.get_running_loop()
            if await loop.run_in_executor(self._io, self.storage.look, board_id, True) not in (None, AWAY):
                await self._reread(board_id, runtime)
                runtime = self._runtimes.get(board_id)
                if runtime is None or not runtime.locked:
                    return runtime is not None
            async with runtime.gate:
                if self._runtimes.get(board_id) is not runtime or not runtime.locked:
                    return False  # 等的这会儿文件读出来了，或者别的设备已经解锁
                try:
                    backup = await loop.run_in_executor(self._io, self.storage.backup_file, board_id)
                except OSError as exc:
                    log.error("白板 %s 解锁前备份失败，保持只读：%s", board_id, exc)
                    if exc.errno == errno.EBUSY:
                        continue  # 文件刚刚又变了
                    return False
                log.warning("白板 %s 已解锁（%s），原文件备份在 %s", board_id, runtime.problem.get("reason"), backup)
                runtime.problem = None
                runtime.unlocked = True
                # 配对的 iPad 送来过的，里面可能有没读出来的：不能再说那几批都在
                batches = [cid for cid in runtime.cids if BATCH_RE.fullmatch(cid)]
                for cid in batches:
                    del runtime.cids[cid]
            await self.broadcast_board(board_id, {"t": "locked", "board": board_id, "locked": None})
            return True
        return False

    def forget(self, board_id: str) -> None:
        """把一块白板从内存中移除（例如锁住的白板再次打开前重新读取）。有改动、或者文件里已经不是
        存进去的那份时不移除。"""
        runtime = self._runtimes.get(board_id)
        if runtime is None or runtime.saving is not None or board_id in self._transient:
            return
        if runtime.locked or (not runtime.dirty and self.storage.look(board_id) in (None, runtime.accepted)):
            self._runtimes.pop(board_id, None)

    # ------------------------------------------------------------ 连接与快照

    def caps(self, conn: Conn, meta: Dict[str, Any]) -> Dict[str, bool]:
        return self.policy.caps(conn.principal, meta, readonly=conn.readonly)

    def snapshot(
        self,
        conn: Conn,
        runtime: BoardRuntime,
        reply: str = "init",
        since: Any = None,
        epoch: Any = None,
        requested: Any = None,
    ) -> Dict[str, Any]:
        conn.caps = self.caps(conn, runtime.meta)
        common = {
            "board": _copy_meta(runtime.meta),
            "seq": runtime.seq,
            "epoch": runtime.epoch,
            "locked": runtime.problem,
            "caps": dict(conn.caps),
            "readonly": conn.readonly,
        }
        if runtime.meta["id"] in self._transient:
            common["transient"] = True
        if self.unsaved:
            common["unsaved"] = self.unsaved
        # 断线重连：白板没换、epoch 一致且历史够长时只补差量，避免整块白板重传。
        if (
            reply == "init"
            and requested == runtime.meta["id"]
            and epoch == runtime.epoch
            and isinstance(since, int)
            and not isinstance(since, bool)
            and since >= 0
        ):
            ops = runtime.ops_since(since)
            if ops is not None:
                return {"t": "sync", "ops": ops, **common}
        return {"t": reply, "strokes": runtime.stroke_list(), **common}

    async def open(
        self,
        conn: Conn,
        board_id: str,
        reply: str = "init",
        since: Any = None,
        epoch: Any = None,
        requested: Any = None,
        extra: Optional[Dict[str, Any]] = None,
        pending: Any = None,
    ) -> bool:
        """把连接移到 ``board_id`` 并发送快照。白板不存在时返回 False。

        ``pending``：客户端没收到回执的操作编号，其中应用过的在快照的 ``applied`` 里告诉它。其余的它会在
        这条连接上重发，从现在起只认这里送来的：断网时写进旧连接的可能过一会儿才到，已经过时了。"""
        others = await self._boards_of(pending, board_id)
        runtime = await self.load(board_id)
        if runtime is None:
            return False
        if board_id not in self._transient and self._epoch_age(runtime.epoch) > EPOCH_RENEW:
            runtime.epoch = self.new_epoch(runtime.meta)  # 白板开着很多天时，凭据的期限从最近一次打开算起
        conn.board = board_id
        conn.opened[board_id] = runtime.epoch
        message = self.snapshot(conn, runtime, reply, since, epoch, requested)
        if extra:
            message.update(extra)
        conn.asks = conn.asks or isinstance(pending, list)
        if isinstance(pending, list):
            message["applied"] = self._answer(conn, runtime, others, pending)
        sent = message.get("strokes") if message["t"] != "sync" else None
        log.info(
            "hub.open：连接 %s（%s）打开白板 %s：%s",
            conn.id,
            conn.device or "?",
            board_id,
            f"补发 {len(message.get('ops') or [])} 个操作"
            if sent is None
            else f"整块 {len(sent)} 笔，其中文字框 {sum(1 for s in sent if s.get('tool') == 'text')} 个",
        )
        await conn.send(message)
        return True

    async def admit(self, conn: Conn, board_id: str, create: Any) -> Optional[str]:
        """按规则检查能否打开（或新建）这块白板；需要时新建。允许时返回 None，否则返回原因。"""
        if not models.is_board_id(board_id):
            return "board"
        who = conn.principal
        if self.exists(board_id):
            meta = self.board_meta(board_id)
            return None if self.policy.can_open(who, board_id, meta) else "denied"
        if create is None:
            return "board"
        if not isinstance(create, dict):
            return "create"
        if not self.policy.can_create(who, board_id, create):
            return "denied"
        if not self._limiter.allow(RateLimiter.key(who), self.policy.create_limit(who)):
            log.warning("新建白板过于频繁：%s", RateLimiter.key(who))
            return "rate"
        try:
            await self.create_board(board_id, create)
        except ValueError as exc:
            log.warning("拒绝新建白板 %s：%s", board_id, exc)
            return "create"
        return None

    def attach(self, conn: Conn) -> None:
        old = self.conns.get(conn.id)
        self.conns[conn.id] = conn
        if old is not None and old is not conn:
            log.info("连接 %s 重新登记，旧连接不再接收广播", conn.id)
        self._emit("attached", conn)

    def detach(self, conn: Conn) -> None:
        # 同一个客户端 id 可能已经用新连接重新登记（iOS 唤醒后旧 socket 才断开），
        # 只有登记的还是自己时才注销，否则会把新连接从广播名单里摘掉。
        if self.conns.get(conn.id) is conn:
            self.conns.pop(conn.id, None)
        # 它说过由它来发的，记着不再归任何连接：更早的连接上晚到的那一份照样不收，等客户端重连再认领
        for cid, owner in self._claimed.items():
            if owner is conn:
                self._claimed[cid] = None
        self._emit("detached", conn)

    # ------------------------------------------------------------ 操作

    def _late_ink(self, conn: Conn, board_id: str, runtime: BoardRuntime, kind: Any, epoch: Any) -> bool:
        """这台设备现在不能打开 ``board_id``，还收不收它在上面写的（断线时写的、换白板那一刻还在路上的）。

        三条都要成立：规则允许（:meth:`Policy.can_deliver_late`）；是书写类操作；这台设备确实打开过
        这块白板。最后一条不看客户端自己报的 id，只认服务端给的凭据：这条连接上打开过，或者操作、
        ``hello`` 带着那时的 epoch。临时白板的 id 会重复用，要是现在这一块的 epoch。"""
        if kind not in INK_OPS or not self.policy.can_deliver_late(conn.principal, board_id, runtime.meta):
            return False
        opened = conn.opened.get(board_id)
        if board_id in self._transient:
            return runtime.epoch in (opened, epoch)
        return (opened is not None and not self._namesake(runtime, opened)) or self.issued(board_id, epoch)

    async def _reject(self, conn: Conn, ack: Dict[str, Any], kind: Any, reason: str) -> None:
        log.info("hub.handle_op：不收 %s 在白板 %s 上的 %s：%s", conn.id, ack["board"], kind, reason)
        await conn.send({**ack, "rejected": reason})

    @staticmethod
    def _note(book: "OrderedDict[str, Any]", cid: Any, value: Any = None) -> None:
        if not isinstance(cid, str) or not CID_RE.fullmatch(cid):
            return
        book.pop(cid, None)
        book[cid] = value
        batch = BATCH_RE.fullmatch(cid)
        if batch:  # 每个 iPad 只留最后一批
            same = f"sync.{batch[1]}."
            for one in [one for one in book if one.startswith(same) and one != cid]:
                del book[one]
        while len(book) > APPLIED_HISTORY:
            del book[next((one for one in book if not BATCH_RE.fullmatch(one)), next(iter(book)))]

    def _remember(self, conn: Conn, runtime: BoardRuntime, cid: Any, covers: Any = None) -> None:
        """记下收下的操作（没有改动的也算），同一个再到就不再做：重发新建会让期间被删的东西回来，重发清空会
        清掉别人后写的，打了又删的字会多出一份。``covers`` 是客户端并进这一条的那几步。

        记在白板上，和内容在同一次写盘里存下：两样要么都在，要么都不在，重启、断电之后说的都是实话。
        另外在内存里总的记一份，连同是哪块白板：客户端重连时问的可能是没载入的、已经删除的白板上的操作。"""
        mine = f"{conn.id}-"  # 只认自己的：这个客户端编的，或者连上时说过由它来发的
        for one in _list(covers)[:APPLIED_HISTORY]:
            if isinstance(one, str) and (one.startswith(mine) or self._claimed.get(one) is conn):
                self._note(self._applied, one, runtime.meta["id"])
                self._note(runtime.cids, one)
        self._note(self._applied, cid, runtime.meta["id"])
        self._note(runtime.cids, cid)
        runtime.version += 1  # 没有改动的也要存：重启之后再做一遍，说不定就有改动了

    def _has(self, runtime: Optional[BoardRuntime], cid: str) -> bool:
        """``cid`` 在 ``runtime`` 这块白板上收过了。以它自己记的为准：文件可能换成了别的一份，那份里没有这一条。
        白板已经不在了（None）才看总的那份。重连时的答复和重发时的判断都用它，不能一个说收过、一个说没有。"""
        return cid in (self._applied if runtime is None else runtime.cids)

    async def _boards_of(self, pending: Any, but: str) -> Dict[str, Optional[BoardRuntime]]:
        """``pending`` 里收过的几步在哪些白板上（``but`` 除外），都载入：要它们自己记的才说得准。"""
        cids = [cid for cid in _list(pending) if isinstance(cid, str) and cid in self._applied]
        boards: Dict[str, Optional[BoardRuntime]] = {}
        for board_id in {self._applied[cid] for cid in cids} - {but}:
            try:
                boards[board_id] = await self.load(board_id)
            except Exception:  # noqa: BLE001 - 不说收过：客户端重发时会知道出错了，内容留着
                log.exception("hub._boards_of：白板 %s 读不出来，说不清收过哪些", board_id)
        return boards

    def _answer(
        self, conn: Conn, runtime: BoardRuntime, others: Dict[str, Optional[BoardRuntime]], pending: List[Any]
    ) -> List[str]:
        """``pending`` 里哪些已经收过；其余的从现在起只认这条连接送来的。``others`` 见 :meth:`_boards_of`。

        没收过的只认领前 :data:`MAX_CLAIMS` 个：再多会把别人的挤掉。没认领的客户端照样会发，收过的也照样
        认得出来，只是断网时写进旧连接的那一份也还算数。"""
        applied, left = [], []
        for cid in pending:
            if not isinstance(cid, str):
                continue
            board_id = self._applied.get(cid)
            if self._has(runtime, cid) or (board_id in others and self._has(others[board_id], cid)):
                applied.append(cid)
            else:
                left.append(cid)
        for cid in left[:MAX_CLAIMS]:
            self._note(self._claimed, cid, conn)
        if len(left) > MAX_CLAIMS:
            log.warning("hub._answer：%s 一次列了 %d 个没收过的编号，只认领前 %d 个", conn.id, len(left), MAX_CLAIMS)
        return applied

    def _seen(self, conn: Conn, runtime: Optional[BoardRuntime], cid: Any) -> bool:
        """这一条收过了，见 :meth:`_has`。

        1.3 和更早的页面在白板内容传到之前就开始发，传到之后又把整个待发队列按顺序发一遍：同一条连接上的
        第二遍才是对的，照做。它们不带 ``pending``。"""
        return isinstance(cid, str) and self._has(runtime, cid) and cid not in conn.sent

    def _stale(self, conn: Conn, cid: Any) -> bool:
        """客户端已经换了连接，会在那边重发这一条；这一份在旧连接上来晚了，做了会盖掉那之后的。"""
        return isinstance(cid, str) and self._claimed.get(cid, conn) is not conn

    async def handle_op(
        self,
        conn: Conn,
        board_id: Optional[str],
        raw: Any,
        cid: Any,
        epoch: Any = None,
        base: Any = None,
        covers: Any = None,
    ) -> None:
        """一条 ``op`` 消息：按规则检查、应用、回执、广播。每条消息都回执且只回执一次。

        ``epoch``：操作所属的白板不是现在这块时，客户端在那块上收到的 epoch，见 :meth:`_late_ink`。
        ``base``：操作里的文字框改之前的样子 ``{编号: 文字框}``，见 :mod:`inksync.textmerge`。
        ``covers``：并进这一条的操作编号，见 :meth:`_remember`。"""
        merged = None
        for attempt in range(MERGE_ATTEMPTS + 1):
            heavy = await self._try_op(conn, board_id, raw, cid, epoch, base, covers, merged, attempt == MERGE_ATTEMPTS)
            if heavy is None:
                return
            log.info("hub.handle_op：%s 要合并的字很多，换个线程合（第 %d 次）", conn.id, attempt + 1)
            merged = heavy[0], await asyncio.to_thread(self._merge, *heavy, textmerge.Work(MERGE_STEPS_ASIDE))

    @staticmethod
    def _merge(strokes: Dict[str, Any], raw: Any, base: Any, work: textmerge.Work) -> Any:
        """:func:`textmerge.settle` 的结果；合起来太长时返回那个异常。"""
        try:
            return textmerge.settle(strokes, raw, base, work)
        except textmerge.TooLong as exc:
            return exc

    async def _try_op(
        self,
        conn: Conn,
        board_id: Optional[str],
        raw: Any,
        cid: Any,
        epoch: Any,
        base: Any,
        covers: Any,
        merged: Optional[Tuple[Dict[str, Any], Any]],
        last: bool,
    ) -> Optional[Tuple[Dict[str, Any], Any, Any]]:
        """做一次 :meth:`handle_op`。文字框太多、就地合要很久时什么都不做，返回那些框现在的样子、操作和 ``base``
        （换到了现在的版面上）；在别处合好之后
        用 ``merged``（``(当时的样子, 结果)``）再来，期间框没变就用这个结果。"""
        board_id = board_id if isinstance(board_id, str) else conn.board
        ack: Dict[str, Any] = {"t": "ack", "cid": cid, "board": board_id, "seq": 0}

        kind = raw.get("op") if isinstance(raw, dict) else None
        runtime = await self.load(board_id) if board_id is not None and self.exists(board_id) else None
        # 从这里到应用完没有 await：同一条不会在中间又到一次
        if self._seen(conn, runtime, cid):
            log.info("hub.handle_op：%s 重发的 %s 已经收过，不再做", conn.id, kind)
            await conn.send(ack)  # seq 留 0：别人的改动可能还在路上，报现在的 seq 设备会以为都收到了
            return None
        if self._stale(conn, cid):
            await self._reject(conn, ack, kind, "stale")
            return None
        if runtime is None:
            await self._reject(conn, ack, kind, "deleted")
            return None
        if board_id not in self._transient and self._namesake(runtime, epoch):
            await self._reject(conn, ack, kind, "deleted")
            return None
        if epoch != runtime.epoch and self._signed(board_id, epoch):
            moved = moves.since(runtime.meta, moves.layout_in(epoch))
            if moved:
                log.info("hub.handle_op：%s 的 %s 写在挪动 %d 次之前的版面上，跟着挪", conn.id, kind, len(moved))
                raw, base = moves.carry(raw, base, moved, runtime.strokes)
        who = conn.principal
        meta = runtime.meta

        denied = conn.readonly
        if not denied and board_id != conn.board and not self.policy.can_open(who, board_id, meta):
            denied = not self._late_ink(conn, board_id, runtime, kind, epoch)
        if not denied:
            if kind == "meta":
                patch = raw.get("meta")
                protected = self.policy.protected_data_keys
                touches = (
                    isinstance(patch, dict)
                    and isinstance(patch.get("data"), dict)
                    and any(key in protected for key in patch["data"])
                )
                denied = touches or not self.policy.can_edit_meta(who, meta, patch if isinstance(patch, dict) else {})
            elif kind == "clear":
                denied = not (self.policy.can_write(who, meta) and self.policy.can_clear(who, meta))
            else:
                denied = not self.policy.can_write(who, meta)
        if denied:
            await self._reject(conn, ack, kind, "denied")
            return None

        raws: List[Any] = [raw]
        sent: Dict[str, Any] = {}
        if isinstance(raw, dict) and not runtime.locked:
            now = {key: runtime.strokes.get(key) for key in textmerge.boxes_of(base)}
            if merged is not None and all(now[key] is merged[0].get(key) for key in now):
                result = merged[1]
            else:
                try:
                    result = self._merge(now, raw, base, textmerge.Work(MERGE_STEPS, strict=not last))
                except textmerge.TooHeavy:  # 忽略：不是出错，handle_op 换个线程合，那里记日志
                    return now, raw, base
            if isinstance(result, textmerge.TooLong):
                log.warning("hub.handle_op：文字框 %s 两边的字合起来太长，不收", result)
                await self._reject(conn, ack, kind, "error")
                return None
            raws, sent = result
            if len(raws) > 1 and any(models.incoming_strokes(one.get("strokes")) is None for one in raws):
                raws = [{}]  # 合并时拆成了两步：有一步不合法，另一步也不做
        ops = []
        reason = None
        for one in raws:
            op, reason = runtime.apply(one, self.policy.allow_src, self.policy.validate_data)
            if op is not None:
                ops.append(op)
        if not ops and reason is not None:
            await self._reject(conn, ack, kind, reason)
            return None
        self._remember(conn, runtime, cid, covers)
        if not conn.asks and isinstance(cid, str):
            conn.sent.add(cid)
        if ops:
            ack["seq"] = runtime.seq  # 没有改动的留 0：别人的改动可能还在路上，见上面
        # 这条连接现在看的不是那块白板：和别人的字合并出来的结果不告诉它，它自己发的照旧
        here = board_id == conn.board
        if ops and (here or not sent):
            ack["op"] = ops[-1]
        if here:
            boxes = {key: runtime.strokes.get(key) for key, one in sent.items() if self._differs(runtime, key, one)}
            if boxes:
                ack["boxes"] = boxes
        if not ops:
            await conn.send(ack)
            return None
        await self._after_ops(board_id, runtime, ops, source=conn, ack=ack)
        return None

    @staticmethod
    def _differs(runtime: BoardRuntime, stroke_id: str, sent: Optional[Dict[str, Any]]) -> bool:
        now = runtime.strokes.get(stroke_id)
        if sent is None or now is None:
            return sent is not now
        return not textmerge.same_box(sent, now)

    async def _after_op(
        self,
        board_id: str,
        runtime: BoardRuntime,
        op: Dict[str, Any],
        source: Optional[Conn],
        ack: Optional[Dict[str, Any]] = None,
    ) -> None:
        await self._after_ops(board_id, runtime, [op], source, ack)

    async def _after_ops(
        self,
        board_id: str,
        runtime: BoardRuntime,
        ops: List[Dict[str, Any]],
        source: Optional[Conn],
        ack: Optional[Dict[str, Any]] = None,
    ) -> None:
        # 回执和广播一次排好，从 apply 到这里中间不能有 await：每条连接收到的顺序就是 seq 的顺序。
        # 先等回执发完再广播的话，两台同时改一个东西时，后一步的回执会赶在前一步的广播前面，
        # 那台设备就停在前一步的样子上，和别的设备不一样
        src = source.id if source else ""
        messages = [{"t": "op", "op": op, "src": src, "board": board_id} for op in ops]
        # 按连接排除，不按设备：同一台设备重连后，旧连接里送到的改动新连接也要知道
        others = [c for c in self.connections() if c.board == board_id and c is not source]
        # 一次改动拆成几个操作时，最后一个在回执里，前面的也要给发来的设备：它按 seq 数，不能缺
        sends = [self.send(source, message) for message in messages[:-1]] if source and ack and "op" in ack else []
        sends += [self.send(source, ack)] if source and ack else []
        sending = asyncio.gather(*sends, *(self.send(c, message) for message in messages for c in others))
        if any(op["op"] == "meta" for op in ops) and board_id not in self._transient:
            self.storage.put_meta(runtime.meta)
            self._save_soon(board_id, runtime)
        await sending
        for op in ops:
            self._emit("changed", board_id, _copy_meta(runtime.meta), op)

    # ------------------------------------------------------------ 发送

    async def send(self, conn: Conn, message: Dict[str, Any]) -> None:
        if self._encoder is not None:
            try:
                message = self._encoder(conn, message)
            except Exception:  # noqa: BLE001 - 改写出错就原样发
                log.exception("改写消息出错")
            if message is None:
                return
        # 对方睡着了、网断了，写进去的东西堆满缓冲之后 send_json 会一直等，直到心跳发现它不在了（最多半分钟）。
        # 等它的往往是别的设备的消息循环：别人的改动、心跳都停在这里，看起来像 Mac 不在了。所以只等一小会儿，
        # 之后发给它的照样按顺序排着，不再等；连接断开时 aiohttp 会让排着的都结束
        writing = asyncio.ensure_future(self._write(conn, message))
        if not conn.backlog:
            done, _ = await asyncio.wait([writing], timeout=SLOW_SEND)
            if done:
                return
            log.info("%s 收得很慢，不再等它", conn.id)
        conn.backlog.add(writing)
        writing.add_done_callback(conn.backlog.discard)

    async def _write(self, conn: Conn, message: Dict[str, Any]) -> None:
        try:
            await conn.ws.send_json(message)
        except (ConnectionResetError, RuntimeError, ValueError) as exc:
            log.debug("发送失败 %s：%s", conn.id, exc)

    async def broadcast_board(self, board_id: str, message: Dict[str, Any], exclude: Optional[str] = None) -> None:
        """发给所有正在显示 ``board_id`` 的连接。"""
        targets = [c for c in self.connections() if c.id != exclude and c.board == board_id]
        if targets:
            await asyncio.gather(*(self.send(c, message) for c in targets))

    async def broadcast(
        self, message: Dict[str, Any], where: Optional[Callable[[Conn], bool]] = None, exclude: Optional[str] = None
    ) -> None:
        targets = [c for c in self.connections() if c.id != exclude and (where is None or where(c))]
        if targets:
            await asyncio.gather(*(self.send(c, message) for c in targets))

    # ------------------------------------------------------------ 权限变化

    async def refresh(self) -> None:
        """规则的判断依据变了：重新计算每个连接的 ``caps``，有变化就通知它。"""
        for conn in self.connections():
            if conn.board is None:
                continue
            meta = self.board_meta(conn.board)
            if meta is None:
                continue
            caps = self.caps(conn, meta)
            if caps != conn.caps:
                conn.caps = caps
                await conn.send({"t": "caps", "caps": dict(caps)})

    async def reauthenticate(self, authenticate: Callable[[Any], Principal]) -> List[Conn]:
        """按保存的请求重新计算每个连接的身份，返回身份有变化的连接，然后 :meth:`refresh`。"""
        changed = []
        for conn in self.connections():
            try:
                principal = authenticate(conn.request) if conn.request is not None else conn.principal
            except Exception:  # noqa: BLE001 - 算不出来就按匿名的其他设备处理
                log.exception("重新计算 %s 的身份出错", conn.id)
                principal = Principal(id=None, local=False, address=conn.principal.address)
            if principal != conn.principal:
                conn.principal = principal
                changed.append(conn)
        await self.refresh()
        return changed

    # ------------------------------------------------------------ 保存与释放

    def _copy_for_save(self, runtime: BoardRuntime) -> Tuple[int, Dict[str, Any], List[Dict[str, Any]], List[str]]:
        # 内容和收过的操作编号是同一刻的。浅复制每个笔画字典：点列在创建后不再修改，遮罩整体赋值或删除，
        # 所以复制之后事件循环线程上的改动不会影响工作线程里的这一份。
        return runtime.version, _copy_meta(runtime.meta), [dict(s) for s in runtime.stroke_list()], list(runtime.cids)

    def _start_save(self, board_id: str, runtime: BoardRuntime) -> None:
        runtime.save_again = False
        version, meta, strokes, cids = self._copy_for_save(runtime)
        deleted = self._deleted
        future = self._io.submit(self.storage.write_file, meta, strokes, lambda: board_id in deleted, cids)
        runtime.saving = future
        runtime.saving_since = time.monotonic()
        loop = asyncio.get_running_loop()

        def done(fut: Future) -> None:
            loop.call_soon_threadsafe(self._save_done, board_id, runtime, version, fut)

        future.add_done_callback(done)

    def _save_soon(self, board_id: str, runtime: BoardRuntime) -> None:
        """改了名字、文件夹、版面：不等自动保存，现在就开始存。重启以文件里的为准，那几秒里断电的话改的就没了。"""
        if runtime.saving is not None:
            runtime.save_again = True
            return
        try:
            self._start_save(board_id, runtime)
        except Exception as exc:  # noqa: BLE001 - 改动还在内存里，自动保存会再存
            log.exception("hub._save_soon：白板 %s 开始保存失败", board_id)
            self._not_saved(board_id, exc)

    def _save_done(self, board_id: str, runtime: BoardRuntime, version: int, fut: Future) -> None:
        if runtime.saving is fut:
            runtime.saving = None
        try:
            mtime = fut.result()
        except Exception as exc:  # noqa: BLE001 - 失败时已保存版本不变，下一轮重试
            log.exception("白板 %s 保存失败", board_id)
            self._not_saved(board_id, exc)
            self._announce_copies()  # 别处那份可能已经留好了，只是这一份没写成
            return
        if mtime is None or board_id in self._deleted:
            return
        runtime.saved_version = max(runtime.saved_version, version)
        runtime.stranded = False
        # 又写了新的、还没轮到存的，也算存得上了
        self._unsaved.pop(board_id, None)
        self._tell_unsaved()
        if self._runtimes.get(board_id) is runtime:
            self.storage.put_meta(runtime.meta, mtime)
            if runtime.save_again and runtime.saving is None and runtime.dirty:
                self._save_soon(board_id, runtime)
        self._emit("saved", board_id, _copy_meta(runtime.meta))
        self._announce_copies()

    def _not_saved(self, board_id: str, exc: BaseException) -> None:
        """一块没存上：告诉使用者和各设备。之后每一轮再试，存上之前不重复说。"""
        if board_id in self._deleted:
            return
        first = board_id not in self._unsaved
        reason = "full" if getattr(exc, "errno", None) in (errno.ENOSPC, errno.EDQUOT) else "error"
        self._unsaved[board_id] = reason
        if first:
            log.error("hub._not_saved：白板 %s 没有存上（%s），内容还在内存里，之后再试：%s", board_id, reason, exc)
            self._emit("failed", board_id, reason)
        self._tell_unsaved()

    @property
    def unsaved(self) -> Optional[str]:
        """没存上的原因，都存上了是 None。几块的原因不一样时说磁盘满：腾出地方才谈得上别的。"""
        if not self._unsaved:
            return None
        return "full" if "full" in self._unsaved.values() else "error"

    def _tell_unsaved(self) -> None:
        """没存上的又存上了、删掉了的不再算；和上次说的不一样时告诉每一台连着的设备。"""
        for board_id in list(self._unsaved):
            runtime = self._runtimes.get(board_id)
            if runtime is None or not runtime.at_risk or board_id in self._deleted:
                del self._unsaved[board_id]
        reason = self.unsaved
        if reason == self._told:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # 忽略：不在事件循环里（测试、命令行直接调 save_all），没有连着的设备
            return
        self._told = reason
        task = loop.create_task(self.broadcast({"t": "unsaved", "reason": reason}))
        self._telling.add(task)
        task.add_done_callback(self._telling.discard)

    def _announce_copies(self) -> None:
        """文件在别处改过、那一份另存成了新白板：告诉使用者，列表马上就能更新。"""
        for meta in self.storage.take_copies():
            self._emit("created", meta["id"], _copy_meta(meta))
            self._emit("kept", meta["id"], _copy_meta(meta))

    # ------------------------------------------------------------ 文件在别处变了

    async def _check_files(self, boards: Dict[str, BoardRuntime]) -> None:
        """看看载入着、没有改动的白板，文件是不是还是上次读写的那份（同步盘、恢复备份会换掉它）。

        只读地开着的：现在读得出来了就换上。照常开着的，看谁新谁旧（:meth:`FileStorage.compare`）：接着我们改的
        不动它；是旧的就把内存里的写回去；认不出先后的也不动它，内存里的另存成一块新白板。"""
        asked = [(board_id, runtime.locked) for board_id, runtime in boards.items()]
        loop = asyncio.get_running_loop()
        found = await loop.run_in_executor(self._io, lambda: [self.storage.look(*one) for one in asked])
        for (board_id, _), outside in zip(asked, found):
            runtime = boards[board_id]
            if outside in (None, runtime.accepted):
                runtime.stranded = False
            if outside in (None, AWAY, runtime.accepted) or time.monotonic() < runtime.retry_at:
                continue
            try:
                if runtime.locked:
                    await self._reread(board_id, runtime)
                elif outside != runtime.apart or self._unused(board_id, runtime):
                    await self._settle_outside(board_id, runtime, outside)
            except Exception:  # noqa: BLE001 - 一块出错不影响其余几块，下一轮再看
                log.exception("hub._check_files：白板 %s 的文件变了，没有处理成", board_id)

    def _clean(self, board_id: str, runtime: BoardRuntime) -> bool:
        """内存里的就是存好的那份，没有在存，也没有换成别的一份。"""
        return (
            self._runtimes.get(board_id) is runtime
            and not (runtime.dirty or runtime.locked)
            and runtime.saving is None
            and board_id not in self._deleted
        )

    async def _settle_outside(self, board_id: str, runtime: BoardRuntime, outside: Look) -> None:
        if not self._clean(board_id, runtime):
            return  # 有改动的，平常的保存会把别处那份另存
        version, meta, strokes, cids = self._copy_for_save(runtime)
        loop = asyncio.get_running_loop()
        order = await loop.run_in_executor(self._io, self.storage.compare, meta, strokes, cids)
        if not self._clean(board_id, runtime) or runtime.version != version:
            return
        if order is None:
            runtime.retry_at = time.monotonic() + RETRY_OUTSIDE  # 可能还没下载完
        elif order == NEWER:
            log.info("hub._settle_outside：白板 %s 的文件在别处接着改过，这里没有别的内容", board_id)
            runtime.accepted, runtime.stranded = outside, False
        elif order == APART:
            log.warning("hub._settle_outside：白板 %s 的文件换成了认不出先后的一份，内存里的另存", board_id)
            try:
                await loop.run_in_executor(self._io, self.storage.keep_ours, meta, strokes)
            except Exception as exc:
                runtime.stranded = True
                self._not_saved(board_id, exc)
                raise
            runtime.accepted, runtime.stranded = outside, False
            self._announce_copies()
        elif runtime.write_backs >= WRITE_BACKS and not self._unused(board_id, runtime):
            log.warning("hub._settle_outside：白板 %s 的文件一再换成旧的，先不写回去，释放或退出时再写", board_id)
            runtime.apart = outside
        else:
            log.warning("hub._settle_outside：白板 %s 的文件换成了旧的一份，把内存里的写回去", board_id)
            runtime.write_backs += 1
            runtime.unsave()
            self._start_save(board_id, runtime)

    async def _reread(self, board_id: str, runtime: BoardRuntime) -> None:
        """只读地开着的白板，文件和那时不一样了：重读一遍，读得出来的换上，发给正在看它的设备。"""
        async with runtime.gate:
            if self._runtimes.get(board_id) is not runtime or not runtime.locked:
                return
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(self._io, self.storage.read_file, board_id)
            if self._runtimes.get(board_id) is not runtime or board_id in self._deleted:
                return
            if result[2] is not None and not result[1] and not runtime.strokes:
                runtime.problem = result[2]
                runtime.retry_at = time.monotonic() + RETRY_OUTSIDE  # 还是什么都读不出来，页面不用动
                return
            fresh = self._install(board_id, result)
        log.warning(
            "hub._reread：白板 %s 的文件变了，重读：%s", board_id, fresh.problem["reason"] if fresh.locked else "读全了"
        )
        for conn in self.connections():
            if conn.board == board_id:
                await self.open(conn, board_id, reply="switch")
                if not fresh.locked:  # 只读期间没收下的操作，页面收到这一条会再发一次
                    await conn.send({"t": "locked", "board": board_id, "locked": None})

    def _unused(self, board_id: str, runtime: BoardRuntime) -> bool:
        return (
            time.monotonic() - runtime.last_used >= self.idle_unload
            and board_id not in self._loading
            and not any(conn.board == board_id for conn in self.conns.values())
        )

    def tick(self) -> None:
        """自动保存的一轮：开始保存有改动的白板，释放长期未用的白板，看看文件有没有在别处变过。"""
        self._announce_copies()
        self._tell_unsaved()
        boards: Dict[str, BoardRuntime] = {}
        for board_id, runtime in list(self._runtimes.items()):
            if runtime.saving is not None and time.monotonic() - runtime.saving_since > SLOW_SAVE:
                self._not_saved(board_id, TimeoutError(f"{SLOW_SAVE:.0f} 秒还没有存完"))
            if runtime.saving is not None or board_id in self._transient:
                continue
            boards[board_id] = runtime
            if runtime.locked:
                continue
            if runtime.dirty:
                try:
                    self._start_save(board_id, runtime)
                except Exception as exc:  # noqa: BLE001 - 一块开始不了不影响别的，下一轮再试
                    log.exception("白板 %s 开始保存失败", board_id)
                    self._not_saved(board_id, exc)
                del boards[board_id]
                continue
            # 文件被换掉、不在了的先不释放：这份内容可能只剩内存里有
            if self._unused(board_id, runtime) and self.storage.look(board_id) in (None, runtime.accepted):
                self._runtimes.pop(board_id, None)
                version = self.storage.version_of(board_id)
                self._retained[board_id] = Released(runtime.epoch, runtime.seq, version, runtime.gone, runtime.unlocked)
                log.debug("释放白板 %s", board_id)
                del boards[board_id]
        if boards and (self._check is None or self._check.done()):
            self._check = asyncio.get_running_loop().create_task(self._check_files(boards))

    def save_all(self) -> None:
        """在当前线程同步保存所有有改动的白板（关闭前、测试中使用），文件被别处换掉的也处理好
        （见 :meth:`_check_files`）。进行中的保存先等它写完。"""
        for board_id, runtime in list(self._runtimes.items()):
            if runtime.saving is not None:
                try:
                    runtime.saving.result()
                except Exception:  # noqa: BLE001, S110 - 忽略：失败已在 _save_done 里记过日志，下面会重存
                    pass
            if runtime.locked or board_id in self._deleted or board_id in self._transient:
                continue
            outside = None if runtime.dirty else self.storage.look(board_id)
            replaced = outside not in (None, AWAY, runtime.accepted)
            if not runtime.dirty and not replaced:
                runtime.stranded = runtime.stranded and outside is AWAY
                continue
            version, meta, strokes, cids = self._copy_for_save(runtime)
            try:
                if replaced:
                    order = self.storage.compare(meta, strokes, cids)
                    if order != OLDER:
                        if order != NEWER:  # 读不全的也一样：可能过一会儿才下载完，不拿内存里的换掉它
                            log.warning("hub.save_all：白板 %s 的文件换成了认不出先后的一份，内存里的另存", board_id)
                            self.storage.keep_ours(meta, strokes)
                        runtime.accepted, runtime.stranded = outside, False
                        continue
                    log.warning("hub.save_all：白板 %s 的文件换成了旧的一份，把内存里的写回去", board_id)
                    runtime.unsave()
                mtime = self.storage.write_file(meta, strokes, None, cids)
            except Exception as exc:  # noqa: BLE001 - 任何一块出错都不能挡住其余几块
                log.exception("白板 %s 保存失败", board_id)
                runtime.stranded = runtime.stranded or bool(replaced)
                self._not_saved(board_id, exc)
                continue
            runtime.stranded = False
            runtime.saved_version = max(runtime.saved_version, version)
            self.storage.put_meta(runtime.meta, mtime)
            self._emit("saved", board_id, _copy_meta(runtime.meta))
        self._tell_unsaved()
        self._announce_copies()

    async def persist(self, board_id: str) -> bool:
        """把一块白板现在的内容存进文件，存好才返回。没存上返回 False（内容还在内存里，自动保存会再试）。"""
        runtime = self._runtimes.get(board_id)
        if runtime is None or runtime.locked:
            return self.storage.exists(board_id)
        version = runtime.version
        while runtime.saved_version < version:
            if self._runtimes.get(board_id) is not runtime:
                return False
            if runtime.saving is None:
                self._start_save(board_id, runtime)
            saving = runtime.saving
            await asyncio.wait([asyncio.wrap_future(saving)])
            await asyncio.sleep(0)  # _save_done 排在事件循环里
            if saving.exception() is not None or board_id in self._deleted:
                return False
        return True

    async def apply_batch(
        self,
        board_id: str,
        raws: List[Dict[str, Any]],
        cid: str,
        also: Iterable[str] = (),
        rebuild: Iterable[Rebuild] = (),
    ) -> int:
        """服务端一次做几个操作，记下编号 ``cid`` 和 ``also``（已经并在里面的别的操作），发给看着这块白板的连接。

        ``rebuild`` 在它们前面做：每一步给元数据和全部笔画，返回换成什么样（:meth:`replace_board` 的三样）。
        要么全部做成，要么一样都不做：先在复印件上做，有不收的就抛 ValueError。做的中间不插别的，没有改动的跳过，
        做过的编号不再做。返回做完那一刻的 ``runtime.version``。权限由调用方先查过。"""
        runtime = await self.load(board_id)
        if runtime is None or runtime.locked:
            raise ValueError("deleted" if runtime is None else "locked")
        # 从这里到换上去没有 await
        if cid in runtime.cids:
            return runtime.version
        trial, ops, rebuilt = runtime.copy(), [], False
        for step in rebuild:
            if not self._rebuild(trial, *step(trial.meta, trial.stroke_list())):
                raise ValueError("rebuild")
            rebuilt = True
        for raw in raws:
            op, reason = trial.apply(raw, self.policy.allow_src, touch=raw.get("op") != "meta")
            if op is not None:
                ops.append(op)
            elif reason is not None:
                log.error("hub.apply_batch：白板 %s 不收 %s（%s），这一批都不做", board_id, raw.get("op"), reason)
                raise ValueError(f"{raw.get('op')} {reason}")
        if rebuilt:
            trial.ops.clear()  # 断线的设备拿到的是整块，不是接着旧版面的差量
        runtime.take(trial)
        for one in (*also, cid):
            self._note(runtime.cids, one)
        runtime.version += 1
        version = runtime.version
        if rebuilt:
            await self._after_rebuild(board_id, runtime)
            for op in ops:
                self._emit("changed", board_id, _copy_meta(runtime.meta), op)
        elif ops:
            await self._after_ops(board_id, runtime, ops, source=None)
        return version

    async def flush(self) -> None:
        """等待进行中的保存，再保存所有剩余改动。"""
        pending = [r.saving for r in self._runtimes.values() if r.saving is not None]
        for fut in pending:
            try:
                await asyncio.wrap_future(fut)
            except Exception:  # noqa: BLE001, S110 - 忽略：失败已在 _save_done 里记过日志，save_all 会重存
                pass
        self.save_all()
        self.storage.flush()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.autosave)
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - 自动保存不能把后台任务打死
                log.exception("自动保存出错")

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    # 1.0.x 的名字
    start_autosave = start

    async def close_connections(self) -> None:
        """关服务前先把连接断干净，否则 aiohttp 会一直等这些长连接的处理协程结束。"""
        conns = self.connections()
        self.conns.clear()
        for conn in conns:
            try:
                await conn.ws.close(code=1001, message=b"shutdown")
            except (ConnectionResetError, RuntimeError, OSError) as exc:
                log.debug("关闭连接 %s 失败：%s", conn.id, exc)

    close_clients = close_connections

    async def stop(self) -> None:
        for task in (self._task, self._check):
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:  # 忽略：刚刚自己取消的，等它真正停下
                    pass
        self._task = self._check = None
        await self.flush()

    def idle(self) -> bool:
        """没有连接，内存中也没有未保存的改动。"""
        return not self.conns and not any(
            (r.dirty or r.saving) for board_id, r in self._runtimes.items() if board_id not in self._transient
        )


__all__ = ["BoardRuntime", "Conn", "Hub", "OPS_HISTORY", "AUTOSAVE_INTERVAL", "BoardFileError"]
