"""白板的磁盘存储（文件格式 2）。

一个存储目录对应一个空间::

    <root>/boards/<id>.wbz   白板文件：元数据与笔画，JSON 经 zlib 压缩（docs/format.md）
    <root>/index.sqlite      索引：每块白板的元数据，可以随时从白板文件重建
    <root>/space.json        空间级的小数据（kv），不属于索引，重建索引时不受影响
    <root>/.lock             同一时间只让一个进程打开这个目录（dirlock.py）

白板文件可能在别处被改动（同步盘、恢复备份、暂时读不出）。规矩只有一条：**文件和上次读写时
不一样，就不覆盖它**。整块保存时把别处的那份另存成一块新白板，两份都在；只改元数据时把
这次改的几项加到文件现在的内容上。读不全的文件也照此处理，除非已经备份过（``backup_file``）。

方法分两类（docs/design/inksync-redesign.zh-CN.md 4.5 节）：

* 索引部分（``get_meta``、``list`` 等）只在事件循环线程中调用。查询只读内存；
  写入交给一个专用线程按顺序写进 SQLite，调用方不等待。
* 文件部分（``read_file``、``write_file`` 等）在工作线程中调用，只读写白板文件，
  不碰索引。结果由调用方回到事件循环线程后登记（``put_meta``）。
"""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import weakref
import zlib
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from stat import S_ISREG
from typing import Any, Callable, Deque, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import codec, dirlock, kinds, models, reconcile, tempfiles

log = logging.getLogger(__name__)

# inksync 自己能读的最高版本。每种内容登记了有它的白板写成几版（kinds.py 的 file_version）：只有笔迹的写成 2，
# 旧版应用照常打开；有文字框的写成 3，旧版应用把它当成「更新的版本写的」只读打开，不会把文字框当成笔画存坏。
FILE_VERSION = 3
BASE_FILE_VERSION = 2
BOARD_SUFFIX = ".wbz"
MAX_KV_BYTES = 1024 * 1024
# 启动时没读出来的白板文件，列表再用到时隔多久重读一次（秒）
RETRY_UNREAD = 5.0
# 启动时文件不在的白板记多久（秒）。这期间文件回来就重新出现；过了就当成真的删了，同一个 id 可以再新建
REMEMBER_GONE = 30 * 86400.0
# 别处改过的那份另存之后，这么久之内（秒，每次合并重新算）又有新的，合并到同一份里
MERGE_COPIES = 600.0
# 读白板时文件又变了，最多重读几次
READ_ATTEMPTS = 3
# 写白板时文件一直在变，另存几次之后这次先不写
KEEP_ATTEMPTS = 5

# FileStorage.look 的结果：文件的（修改时间，大小，inode）。AWAY：不在了，或者看不了
Look = Tuple[int, int, int]
AWAY: Look = (0, 0, 0)
ConvertMeta = Callable[[Dict[str, Any]], Dict[str, Any]]
ConvertCopy = Callable[[str, Dict[str, Any], Callable[[Dict[str, Any]], None]], None]
# 白板文件里最多记这么多个收下的操作编号（见 docs/format.md 的 cids），多的去掉最早的
MAX_CIDS = 5000
# 配对的 iPad 送来的一批的编号：``sync.<iPad 那边的记录>.<哪一批>``。没收到回答的靠它看出做过没有，可能隔很久才
# 来问，所以不算在 MAX_CIDS 里：每个 iPad 的最后一批一直留着，最多留这么多个 iPad 的
BATCH_RE = re.compile(r"sync\.([A-Za-z0-9-]{1,64})\.[A-Za-z0-9-]{1,64}")
MAX_BATCHES = 200
# 版本编号，和操作编号一起记在 cids 里：``@`` 加内容的摘要（8 个字符），再加 4 个随机字符。改名、插页这些没有
# 操作编号的改动也有它，两份文件谁接着谁靠它认。最多记这么多个
MARK_RE = re.compile(r"@[A-Za-z0-9_-]{8}(?:[A-Za-z0-9_-]{4})?")
MAX_MARKS = 1000
_LISTING = b', "cids": ['

# FileStorage.compare 的结果：文件里的和内存里的，谁新谁旧
NEWER = "newer"  # 接着内存里这份改的，或者内存里有的它都有
OLDER = "older"  # 内存里这份是接着它改的
APART = "apart"  # 认不出先后


# 元数据、笔画、哪里不对（None 是完整读了出来）
class Loaded(NamedTuple("Loaded", [("meta", Dict), ("strokes", List), ("problem", Optional[Dict])])):
    """读出来的一块白板。``cids`` 是文件里记着的收下的操作编号，``marks`` 是版本编号，都是旧的在前；
    ``marks`` 的最后一个就是读到的这一份。"""

    cids: List[str] = []
    marks: List[str] = []


class _Draft(NamedTuple):
    """要写进白板文件的一份：不含 ``cids`` 的内容、操作编号、它接着的那几版（None：这个文件不记编号）。"""

    payload: Dict[str, Any]
    cids: Sequence[str]
    marks: Optional[Sequence[str]]


class BoardFileError(ValueError):
    """白板文件的内容不是预期的结构（能解压、能解析，但不是那个形状）。"""


class _Stamp(NamedTuple):
    """文件某一刻的样子。``digest`` 为 None 表示只看过大小和时间，没有读过内容。"""

    mtime_ns: int
    size: int
    inode: int
    digest: Optional[bytes] = None

    @classmethod
    def of(cls, stat: os.stat_result, data: Optional[bytes] = None) -> "_Stamp":
        return cls(stat.st_mtime_ns, stat.st_size, stat.st_ino, _digest(data) if data is not None else None)

    def same_file(self, other: "_Stamp") -> bool:
        return self[:3] == other[:3]


class _Doubt(NamedTuple):
    """一次没读全的读取：交给调用方的元数据、当时文件的样子（连内容都没读出来时为 None）。

    ``stand_in`` 表示交出去的元数据和文件里的不是一份（读不出来时占位的，或者后来在别处改过），
    调用方拿它改出来的结果不能整份写回去。"""

    meta: Dict[str, Any]
    stamp: Optional[_Stamp]
    stand_in: bool


class _Gone(NamedTuple):
    """启动时文件不在的白板：最后知道的元数据和文件修改时间，``since`` 是发现不在的时刻。"""

    meta: Dict[str, Any]
    mtime: float
    since: float


@dataclass
class _Kept:
    """替一块白板另存的那一份，短时间内别处又改了就合并进去。"""

    copy: Dict[str, Any]  # 另存成的白板的元数据
    stamp: _Stamp  # 我们写下时的样子；变了说明有人动过它
    source: Any  # 别处那份的元数据（不含 updated），变了就另起一份
    digests: Set[bytes]  # 已经留在里面的那几版内容
    at: float
    opened: bool = False  # 打开过的不再往里加：内存里已经有一份了
    ours: bool = False  # 里面有内存里的那份（:meth:`FileStorage.keep_ours`），可能别处都没有了


def _json_bytes(value: Any) -> bytes:
    """要写盘的 JSON。写不成 UTF-8 的字符（半个表情）换成「�」：正常都在校验时换掉了，漏了一个也不能让整块白板存不下。"""
    text = json.dumps(value, ensure_ascii=False)
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        log.warning("storage._json_bytes：有写不成 UTF-8 的字符，换成「�」再存：%s", exc)
        return models.well_formed(text).encode("utf-8")


def without_cids(data: bytes) -> bytes:
    """白板文件去掉收过的操作编号（``cids``），发给别人时用：里面有每一步是什么时候写的，别人也用不着。
    读不出来的原样返回。"""
    try:
        payload = json.loads(zlib.decompress(data).decode("utf-8"))
    except (ValueError, zlib.error) as exc:
        log.debug("storage.without_cids：文件读不出来，原样给出：%s", exc)
        return data
    if not isinstance(payload, dict) or payload.pop("cids", None) is None:
        return data
    return zlib.compress(_json_bytes(payload), 6)


def _mark(body: bytes) -> str:
    """一份内容（JSON，不含 ``cids``）的版本编号，没有后面的随机部分。"""
    return "@" + base64.urlsafe_b64encode(hashlib.blake2b(body, digest_size=6).digest()).decode("ascii")


def _join(*lists: Iterable[str]) -> List[str]:
    """几串版本编号接起来，重复的只留最后一处，太多时去掉最早的。"""
    out: Dict[str, None] = {}
    for one in (mark for marks in lists for mark in marks):
        out.pop(one, None)
        out[one] = None
    return list(out)[-MAX_MARKS:]


def _seal(body: bytes, cids: Sequence[str], marks: Sequence[str]) -> Tuple[bytes, List[str]]:
    """加上编号、压缩，返回 ``(文件内容, 版本编号)``。``marks`` 是它接着的那几版，这一份自己的排在最后。
    什么都没接着、也没收过操作的（刚新建）不记：它的编号从内容就算得出来。"""
    if not cids and not marks:
        return zlib.compress(body, 6), [_mark(body)]
    marks = _join(marks, [_mark(body) + secrets.token_urlsafe(3)])
    listing = _json_bytes([*recent(cids), *marks])
    return zlib.compress(body[:-1] + _LISTING + listing[1:] + b"}", 6), marks


def _marks_in(raw: bytes, payload: Dict[str, Any]) -> List[str]:
    """解压出来的一份文件的版本编号，最后一个是它自己的：文件里记着的那个和内容对得上就用它；对不上的
    （不认识版本编号的旧版本改过）、没有记的，从内容算出来。"""
    listing, body = payload.get("cids"), raw
    if "cids" in payload:
        at = raw.rfind(_LISTING)
        try:
            whole = at >= 0 and json.loads(raw[at + len(_LISTING) - 1 : -1]) == listing
        except ValueError:  # 忽略：cids 不在最后（别的程序写的），下面重新排出来
            whole = False
        body = raw[:at] + b"}" if whole else _json_bytes({k: v for k, v in payload.items() if k != "cids"})
    marks = [one for one in listing if _is_mark(one)] if isinstance(listing, list) else []
    own = _mark(body)
    if not marks or not marks[-1].startswith(own):
        marks.append(own)
    return marks


def recent(cids: Iterable[str], most: int = MAX_CIDS) -> List[str]:
    """最近的 ``most`` 个操作编号，加上每个 iPad 的最后一批（:data:`BATCH_RE`）。次序不变。"""
    kept, last, count = [], set(), 0
    for cid in reversed(list(cids)):
        batch = BATCH_RE.fullmatch(cid)
        if batch is None:
            count += 1
            if count <= most:
                kept.append(cid)
        elif batch[1] not in last and len(last) < MAX_BATCHES:
            last.add(batch[1])
            kept.append(cid)
    return kept[::-1]


def _is_mark(cid: Any) -> bool:
    return isinstance(cid, str) and MARK_RE.fullmatch(cid) is not None


def _ops_in(payload: Dict[str, Any]) -> List[str]:
    """文件里记着的操作编号。"""
    listing = payload.get("cids")
    ops = [one for one in listing if isinstance(one, str) and not _is_mark(one)] if isinstance(listing, list) else []
    return recent(ops)


def _digest(data: bytes) -> bytes:
    return hashlib.blake2b(data, digest_size=16).digest()


def _fill(tmp: str, data: bytes) -> None:
    with open(tmp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def atomic_write(path: Path, data: bytes) -> os.stat_result:
    """先写临时文件再替换，避免关机 / 断电时留下半截文件。返回写好的那份的样子：替换之后再去看，
    看到的可能已经是别的程序刚换上的。"""
    with tempfiles.beside(path) as tmp:
        _fill(tmp, data)
        stat = os.stat(tmp)
        os.replace(tmp, path)
    return stat


def _copy_whole(source: Path, target: Path) -> None:
    """整份复制，保留修改时间。中途失败（磁盘满）时 ``target`` 不会出现半份。"""
    with tempfiles.beside(target) as tmp:
        shutil.copy2(source, tmp)
        os.replace(tmp, target)


def _read_whole(path: Path) -> Tuple[os.stat_result, bytes]:
    """读整个文件，返回 ``(读之前的样子, 内容)``。不是普通文件的（例如管道）抛 OSError：去读会一直等下去。"""
    stat = path.stat()
    if not S_ISREG(stat.st_mode):
        raise OSError(errno.EINVAL, "不是普通文件", str(path))
    return stat, path.read_bytes()


def _why(exc: OSError) -> str:
    """给用户和其他设备看的原因：不带这台电脑上的路径，完整的只写进日志。"""
    return exc.strerror or type(exc).__name__


# 旧名字，白板应用沿用
_atomic_write = atomic_write


def _safe_id(board_id: str) -> str:
    safe = "".join(ch for ch in board_id if ch.isalnum() or ch in "-_")
    if not safe or safe != board_id:
        raise ValueError(f"非法白板 id：{board_id!r}")
    return safe


def newest_version() -> int:
    """能读的最高版本，算上另外登记的内容种类。"""
    return max(FILE_VERSION, *(kind.file_version or 0 for kind in kinds.registered()))


def _version_for(strokes: List[Dict[str, Any]]) -> int:
    """有这些内容的白板写成几版。"""
    versions = {kinds.of(stroke).file_version for stroke in strokes}
    if None in versions:
        return newest_version() + 1  # 有不认识的内容：写成更新的版本，旧版应用照样只读打开，不会把它存成钢笔
    return max(versions, default=BASE_FILE_VERSION)


def _is_newer(version: Any) -> bool:
    """文件是更新版本的程序写的，里面可能有这一版不认识的字段。"""
    return not isinstance(version, int) or version > newest_version()


def _packed(stroke: Dict[str, Any], index: int) -> Dict[str, Any]:
    """一笔存进文件的样子：每一种都有的几项，加上它那一种自己的（空的不写）。"""
    packed = {
        "id": stroke["id"],
        "tool": stroke["tool"],
        "color": stroke["color"],
        "w": stroke["w"],
        "n": stroke.get("n", index),
        "dev": stroke.get("dev", ""),
        "p": codec.encode_points_b64(stroke["p"]),
    }
    fields = kinds.of(stroke).fields
    if fields is None:
        return {**stroke, **packed}
    for key in (*fields, *models.COMMON):
        if key not in packed and stroke.get(key) not in (None, 0, []):
            packed[key] = stroke[key]
    return packed


def outside_name(name: str, changed: float) -> str:
    """别处改过的那一份另存时的名字：原来的名字加上它在别处改动的时间，总长不超过名字的上限。"""
    suffix = " 在别处改过的版本 " + time.strftime("%m-%d %H:%M", time.localtime(changed))
    return (name or "白板")[: models.MAX_NAME - len(suffix)].rstrip() + suffix


class KeyValue:
    """空间级的小数据，存在 ``space.json``。每次修改同步写入。

    文件在别处改过时，写入前先读进来，只改这次的这一项。文件暂时读不出来（同步盘还没下载）时不动它：
    改动先放在内存里，读得出来了再合进去。内容坏了（不是 JSON）才改名留下，重新写一份。"""

    def __init__(self, path: Path):
        self.path = path
        self._data: Dict[str, Any] = {}
        self._stamp: Optional[_Stamp] = None
        self._corrupt = False
        # 文件读不出来的这段时间里的改动：键 -> （改之前的值，改成的值）
        self._pending: Dict[str, Tuple[Any, Any]] = {}
        self._guesses: Dict[str, Any] = {}
        self._readable = self._load()

    @property
    def readable(self) -> bool:
        """文件里的内容已经知道（包括还没有这个文件）。"""
        return self._readable

    def _load(self) -> bool:
        """读进内存；文件在、却读不出来时返回 False，内存里的保持不变。"""
        try:
            stamp = _Stamp.of(self.path.stat())
            text = self.path.read_text("utf-8")
        except FileNotFoundError:  # 忽略：还没写过，或者被删了，之后用内存里的重新写出
            self._stamp = None
            return True
        except OSError as exc:
            log.error("KeyValue._load：%s 读不出来，先不动它：%s", self.path, exc)
            return False
        except ValueError as exc:  # 不是 UTF-8
            text, reason = "", str(exc)
        else:
            reason = ""
        try:
            raw = json.loads(text)
            if not isinstance(raw, dict):
                raise ValueError("顶层不是对象")
        except ValueError as exc:
            log.error("KeyValue._load：%s 的内容坏了：%s", self.path, reason or exc)
            self._corrupt = True
            return True
        self._data, self._stamp, self._corrupt = raw, stamp, False
        return True

    def _catch_up(self) -> None:
        """写入之前：磁盘上的和上次读写时不一样，就以磁盘上的为底。"""
        if self._readable:
            try:
                now = _Stamp.of(self.path.stat())
            except FileNotFoundError:  # 忽略：第一次写，或者文件被删了，用内存里的重新写出
                return
            if not self._corrupt and self._stamp is not None and now.same_file(self._stamp):
                return
        self._readable = self._load()
        if self._readable and not self._corrupt:
            log.warning("KeyValue._catch_up：%s 在别处改过，已重新读入", self.path)
        elif self._corrupt:
            self._set_aside()

    def _set_aside(self) -> None:
        """内容坏了的那份改名留下，之后重新写一份。"""
        aside = self.path.with_name(f"{self.path.stem}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}{self.path.suffix}")
        os.replace(self.path, aside)
        self._corrupt = False
        log.error("KeyValue._set_aside：%s 的内容坏了，原文件留在 %s", self.path, aside.name)

    def recover(self) -> bool:
        """上次没读出来就再读一次，把这期间的改动合进去。读出来了（或者本来就好好的）返回 True。"""
        if self._readable:
            return True
        if not self._load():
            return False
        data = dict(self._data)
        for key, (base, value) in self._pending.items():
            data[key] = reconcile.merge_value(base, value, data.get(key))
        try:
            if self._pending:
                if self._corrupt:
                    self._set_aside()
                self._write({key: value for key, value in data.items() if value is not None})
        except (OSError, ValueError) as exc:
            log.error("KeyValue.recover：%s 读出来了，但改动写不进去，稍后再试：%s", self.path, exc)
            return False
        log.warning("KeyValue.recover：%s 读出来了，合进这期间改的 %s", self.path, "、".join(self._pending) or "（无）")
        self._pending, self._guesses, self._readable = {}, {}, True
        return True

    def get(self, key: str, default: Any = None) -> Any:
        self.recover()
        value = self._peek(key)
        return json.loads(json.dumps(value)) if value is not None else default

    def _peek(self, key: str) -> Any:
        if key in self._pending:
            return self._pending[key][1]
        return self._guesses.get(key, self._data.get(key))

    def set(self, key: str, value: Any, guess: bool = False) -> None:
        """改一项并写盘。``guess``：程序自己推出来的值（不是用户改的），文件读不出来时只先用着，
        读出来以后以文件里的为准。"""
        self.recover()
        self._catch_up()
        if not self._readable:
            if guess:
                self._guesses[key] = value
                return
            base = self._pending[key][0] if key in self._pending else self._peek(key)
            self._pending[key] = (base, value)
            log.warning("KeyValue.set：%s 现在读不出来，%s 的改动先放在内存里", self.path, key)
            return
        data = dict(self._data)
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        self._write(data)

    def _write(self, data: Dict[str, Any]) -> None:
        blob = _json_bytes(data)
        if len(blob) > MAX_KV_BYTES:
            raise ValueError("space.json 超过 1 MB")
        self._stamp = _Stamp.of(atomic_write(self.path, blob))
        self._data = data

    def close(self) -> None:
        """关掉之前最后试一次；仍然读不出来，这期间的改动就存不下来了，文件保持原样。"""
        if not self.recover() and self._pending:
            log.error("KeyValue.close：%s 一直读不出来，没有存上：%s", self.path, "、".join(self._pending))

    def keys(self) -> List[str]:
        return list(self._data)


class _Index:
    """SQLite 里的索引行：id、元数据 JSON、白板文件的修改时间。

    连接只在专用线程中建立和使用（sqlite3 的连接不能跨线程）。``path`` 为 None 时索引只在
    内存里：索引文件打不开（目录只读、磁盘满）时照样能用白板，下次启动再从白板文件补齐。"""

    def __init__(self, path: Optional[Path]):
        self.path = path
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inksync-index")
        self._local = threading.local()

    def _db(self) -> sqlite3.Connection:
        db = getattr(self._local, "db", None)
        if db is None:
            db = sqlite3.connect(str(self.path) if self.path is not None else ":memory:")
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS boards (id TEXT PRIMARY KEY, meta TEXT NOT NULL, mtime REAL NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS gone "
                "(id TEXT PRIMARY KEY, meta TEXT NOT NULL, mtime REAL NOT NULL, since REAL NOT NULL)"
            )
            db.commit()
            self._local.db = db
        return db

    def call(self, fn, *args) -> Future:
        return self._pool.submit(fn, *args)

    def write(self, fn) -> Future:
        """写一批行。调用方不等结果，写不进去在这里记日志：那几行下次启动时从白板文件补上。"""

        def run():
            try:
                fn()
            except sqlite3.Error as exc:
                log.error("_Index.write：索引 %s 写不进去，下次启动时从白板文件补齐：%s", self.path, exc)

        return self.call(run)

    def load(self) -> Tuple[Dict[str, Tuple[Dict[str, Any], float]], Dict[str, "_Gone"]]:
        """在用的行，和文件不在了的行。"""

        def run():
            rows, gone = {}, {}
            for board_id, text, mtime in self._db().execute("SELECT id, meta, mtime FROM boards"):
                try:
                    rows[board_id] = (json.loads(text), float(mtime))
                except ValueError as exc:
                    log.warning("_Index.load：索引里白板 %s 的元数据读不出来，从文件重建：%s", board_id, exc)
            for board_id, text, mtime, since in self._db().execute("SELECT id, meta, mtime, since FROM gone"):
                try:
                    gone[board_id] = _Gone(json.loads(text), float(mtime), float(since))
                except ValueError as exc:
                    log.warning("_Index.load：不在的白板 %s 的元数据读不出来，不再记着：%s", board_id, exc)
            return rows, gone

        return self.call(run).result()

    def set_gone(self, items: Dict[str, "_Gone"]) -> Future:
        """这些白板的文件不在了：从在用的行里挪走，另外记着。"""
        rows = [
            (board_id, _json_bytes(gone.meta).decode("utf-8"), gone.mtime, gone.since)
            for board_id, gone in items.items()
        ]

        def run():
            db = self._db()
            db.executemany("DELETE FROM boards WHERE id = ?", [(row[0],) for row in rows])
            db.executemany("INSERT OR REPLACE INTO gone (id, meta, mtime, since) VALUES (?, ?, ?, ?)", rows)
            db.commit()

        return self.write(run)

    def forget_gone(self, board_ids: Iterable[str]) -> Future:
        ids = [(board_id,) for board_id in board_ids]

        def run():
            db = self._db()
            db.executemany("DELETE FROM gone WHERE id = ?", ids)
            db.commit()

        return self.write(run)

    def put(self, meta: Dict[str, Any], mtime: float) -> Future:
        text = _json_bytes(meta).decode("utf-8")

        def run():
            db = self._db()
            db.execute(
                "INSERT INTO boards (id, meta, mtime) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET meta = excluded.meta, mtime = excluded.mtime",
                (meta["id"], text, mtime),
            )
            db.commit()

        return self.write(run)

    def put_many(self, rows: Iterable[Tuple[Dict[str, Any], float]]) -> Future:
        items = [(meta["id"], _json_bytes(meta).decode("utf-8"), mtime) for meta, mtime in rows]

        def run():
            db = self._db()
            db.executemany(
                "INSERT INTO boards (id, meta, mtime) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET meta = excluded.meta, mtime = excluded.mtime",
                items,
            )
            db.commit()

        return self.write(run)

    def delete(self, board_ids: Iterable[str]) -> Future:
        ids = [(board_id,) for board_id in board_ids]

        def run():
            db = self._db()
            db.executemany("DELETE FROM boards WHERE id = ?", ids)
            db.commit()

        return self.write(run)

    def flush(self) -> None:
        self.call(lambda: None).result()

    def close(self) -> None:
        def run():
            db = getattr(self._local, "db", None)
            if db is not None:
                db.close()
                self._local.db = None

        try:
            self.call(run).result()
        finally:
            self._pool.shutdown(wait=True)


class FileStorage:
    """默认的存储实现。见模块说明。

    ``convert_meta`` 在读到 1.0.x 的白板文件时调用，参数是已经换成当前字段的元数据，
    返回补充之后的元数据（白板应用用它为文档板生成页面图片层）。

    ``convert_copy(原 id, 元数据, save)`` 在别处改过的那份另存成新白板、文件已经写好之后调用
    （工作线程），用来放好使用者自己的文件，再用 ``save(元数据)`` 写回补充过的元数据，例如换成新 id 的
    图片层地址。``save`` 抛出异常时要把放好的文件删掉。钩子抛出异常时，另存的那份保持原来的元数据。

    ``unpack(文件内容)`` 在读出、导入一块白板的文件时调用（工作线程），取走跟着文件一起来的东西（白板应用的
    图片文件）并从内容里去掉。它抛 OSError 时，这块白板按读不出来处理，文件不会被改写。

    打开时独占整个目录，别的进程占着时最多等 ``lock_wait`` 秒，仍然占着就抛
    :class:`dirlock.StorageBusyError`；:meth:`close` 或对象回收时放开。
    """

    def __init__(
        self,
        root: os.PathLike | str,
        convert_meta: Optional[ConvertMeta] = None,
        allow_src: Callable[[str], bool] = models.default_allow_src,
        convert_copy: Optional[ConvertCopy] = None,
        unpack: Callable[[Dict[str, Any]], None] = lambda payload: None,
        lock_wait: float = dirlock.LOCK_WAIT,
    ):
        self.root = Path(root).expanduser()
        self.boards_dir = self.root / "boards"
        self.boards_dir.mkdir(parents=True, exist_ok=True)
        self._lock = dirlock.acquire(self.root, lock_wait)
        weakref.finalize(self, self._lock.drop)
        self.convert_meta = convert_meta
        self.convert_copy = convert_copy
        self.unpack = unpack
        self.allow_src = allow_src
        self.kv = KeyValue(self.root / "space.json")
        # 1.0.x 的 index.json，交给使用者迁移；使用者迁移完把它改名，在那之前每次打开都给出来
        self.legacy_index: Optional[Dict[str, Any]] = None
        self._metas: Dict[str, Dict[str, Any]] = {}
        self._mtimes: Dict[str, float] = {}
        # 启动时文件不在的：不显示，但记得有过，不能当成没有的再建一块
        self._gone: Dict[str, _Gone] = {}
        # 上次完整读出或写入时文件的样子。不在这里、磁盘上却有的文件，写之前先另存一份
        self._seen: Dict[str, _Stamp] = {}
        # 上次没读全的文件：整块写它之前要先另存，除非已经备份过
        self._doubt: Dict[str, _Doubt] = {}
        # 启动时没读出来的：列表里先用旧的或空的元数据占着，读出来再换
        self._unread: Set[str] = set()
        self._retried = 0.0
        # 工作线程得到的、要在事件循环线程登记的元数据：（元数据，修改时间，是不是另存的新白板）
        self._arrived: Deque[Tuple[Dict[str, Any], float, bool]] = deque()
        self._copies: List[Dict[str, Any]] = []
        # 改元数据时发现文件在别处改过，写进文件的不是调用方给的那份：登记时用这一份
        self._rebased: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        # 替每块白板另存的最近一份
        self._kept: Dict[str, _Kept] = {}
        # 上次读写的那份的版本编号，最后一个是它自己；别处换上来、已经没有要抢救的那几版
        self._marks: Dict[str, List[str]] = {}
        self._followed: Dict[str, Set[str]] = {}
        # 刚另存、还要由 convert_copy 补充的，按原来那块的 id：（元数据，修改时间）
        self._unfinished: Dict[str, List[Tuple[Dict[str, Any], float]]] = {}
        # 登记了、还没写进文件的改动（文件不在时移进回收站、改名）：改之前登记的那份，和文件里的是同一份
        self._filed: Dict[str, Dict[str, Any]] = {}
        # 每块白板写过几次：读的这会儿写过，读到的就是旧的
        self._writes: Dict[str, int] = {}
        # 刚从索引里去掉、文件还没删的：文件里应有的元数据和没读全的记录，删文件时要核对
        self._leaving: Dict[str, Tuple[Dict[str, Any], Optional[_Doubt]]] = {}
        self._files = threading.Lock()  # 比对和替换白板文件之间不能插进另一次写
        self._index = _Index(self.root / "index.sqlite")
        self._closed = False
        try:
            tempfiles.clear(self.boards_dir)
            tempfiles.clear(self.root)
            self._open_index()
        except BaseException:
            self._lock.release()
            raise

    # ------------------------------------------------------------ 启动

    def _read_legacy(self) -> None:
        """1.0.x 的 ``index.json`` 还在，就是迁移没做完（做完会改名）：给使用者再做一遍。

        已经搬进 ``space.json`` 的几项用那里的：上次搬到一半之后可能又改过，不能退回去。"""
        path = self.root / "index.json"
        try:
            raw = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:  # 忽略：没有要迁移的，绝大多数时候都是这样
            return
        except (OSError, ValueError) as exc:
            log.warning("1.0.x 的 index.json 读不出来：%s", exc)
            return
        if not isinstance(raw, dict):
            log.warning("1.0.x 的 index.json 顶层不是对象，不迁移")
            return
        done = {key: value for key in ("folders", "current") if (value := self.kv.get(key)) is not None}
        order = self.kv.get("order")
        if order is not None:
            done["boards"] = [{"id": board_id} for board_id in order]
        if done:
            log.warning("FileStorage._read_legacy：上次从 1.0.x 迁移没做完，接着做（%s 已有）", "、".join(done))
        self.legacy_index = {**raw, **done}

    def _load_index(self) -> Tuple[Dict[str, Tuple[Dict[str, Any], float]], Dict[str, _Gone]]:
        try:
            return self._index.load()
        except sqlite3.DatabaseError as exc:
            damaged = _index_is_damaged(exc)
            log.error("索引打不开（%s），%s：%s", self._index.path, "重建" if damaged else "这次只放在内存里", exc)
        self._index.close()
        path: Optional[Path] = self.root / "index.sqlite"
        if damaged:
            try:
                for suffix in ("", "-wal", "-shm"):
                    Path(str(path) + suffix).unlink(missing_ok=True)
            except OSError as exc:
                log.error("FileStorage._load_index：损坏的索引删不掉，这次只放在内存里：%s", exc)
                path = None
        else:
            path = None
        self._index = _Index(path)
        return {}, {}

    def _open_index(self) -> None:
        self._read_legacy()
        rows, gone = self._load_index()
        on_disk: Dict[str, os.stat_result] = {}
        for path in self.boards_dir.glob(f"*{BOARD_SUFFIX}"):
            if not models.is_board_id(path.stem):
                log.warning(
                    "FileStorage._open_index：%s 的文件名不是白板 id（可能是同步盘留的冲突副本），跳过", path.name
                )
                continue
            try:
                stat = path.stat()
                if not S_ISREG(stat.st_mode):
                    log.warning("FileStorage._open_index：%s 不是普通文件，跳过", path.name)
                    continue
                on_disk[path.stem] = stat
            except OSError as exc:
                log.debug("FileStorage._open_index：%s 读不到修改时间（可能刚被删掉），跳过：%s", path.name, exc)
                continue

        now = time.time()
        stale = {board_id: _Gone(*row, now) for board_id, row in rows.items() if board_id not in on_disk}
        # 过了期限的不再记着；文件回来的下面重新登记
        over = [board_id for board_id, item in gone.items() if board_id in on_disk or now - item.since > REMEMBER_GONE]
        self._gone = {**{key: item for key, item in gone.items() if key not in over}, **stale}
        refreshed: List[Tuple[Dict[str, Any], float]] = []
        for board_id, stat in on_disk.items():
            row = rows.get(board_id)
            # updated 为 0 的行是 1.3.0 及以前的版本在文件读不出来时留下的空元数据，不能用
            if row is not None and abs(row[1] - stat.st_mtime) < 1e-6 and row[0].get("updated"):
                self._metas[board_id] = models.sanitize_meta(row[0], self.allow_src)
                self._mtimes[board_id] = stat.st_mtime
                self._seen[board_id] = _Stamp.of(stat)
                continue
            found = self._read_meta(board_id)
            if found is None:
                # 可能只是暂时读不出：留在列表里，但不写进索引，下次启动再读
                self._unread.add(board_id)
                known = {**row[0], "id": board_id} if row is not None else {"id": board_id, "updated": 0}
                self._metas[board_id] = models.sanitize_meta(known, self.allow_src)
                self._mtimes[board_id] = stat.st_mtime
                continue
            meta, stamp, mtime = found
            self._metas[board_id] = meta
            self._mtimes[board_id] = mtime
            self._seen[board_id] = stamp
            refreshed.append((meta, mtime))
        self._retried = time.monotonic()
        if stale:
            log.warning(
                "FileStorage._open_index：%d 块白板的文件不在了，移出列表：%s",
                len(stale),
                "、".join(list(stale)[:20]),
            )
            self._index.set_gone(stale)
        if over:
            self._index.forget_gone(over)
        if refreshed:
            self._index.put_many(refreshed)
            log.info("索引补齐 %d 块白板", len(refreshed))
        self._index.flush()

    def _read_meta(self, board_id: str) -> Optional[Tuple[Dict[str, Any], _Stamp, float]]:
        """只读元数据，返回 ``(元数据, 文件的样子, 修改时间)``；读不出来时返回 None。"""
        path = self._path(board_id)
        try:
            stat, data = _read_whole(path)
            payload = self._parse(data)
            meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
            return (
                self._clean_meta({**meta, "id": board_id}, payload.get("v", 1)),
                _Stamp.of(stat, data),
                stat.st_mtime,
            )
        except (OSError, ValueError, zlib.error) as exc:
            log.warning("白板文件无法读取 %s：%s", board_id, exc)
            return None

    def _retry_unread(self) -> None:
        """启动时没读出来的和文件不在的，用到列表时在工作线程里再看一次，读出来的下次 :meth:`_settle` 换上。"""
        if not (self._unread or self._gone) or self._closed or time.monotonic() - self._retried < RETRY_UNREAD:
            return
        self._retried = time.monotonic()
        waiting = [*self._unread, *self._gone]

        def run() -> None:
            for board_id in waiting:
                found = self._read_meta(board_id) if self._path(board_id).exists() else None
                if found is None:
                    continue
                meta, stamp, mtime = found
                with self._files:
                    if board_id not in self._unread and board_id not in self._gone:
                        continue  # 这期间已经由 read_file 读出来了
                    if board_id not in self._doubt:  # 已经以只读打开的，内存里仍是没读出来的那份
                        self._seen[board_id] = stamp
                    self._arrived.append((meta, mtime, False))

        self._index.call(run)

    def refresh(self, board_id: str) -> bool:
        """文件和登记时不是同一份就重读元数据（事件循环线程，没有载入内存的白板），换了返回 True。

        不动「上次读写的是哪一份」：要是内存里其实有一份，之后写它仍然会先把别处的另存。"""
        self._settle()
        try:
            if board_id not in self._metas or self._path(board_id).stat().st_mtime == self._mtimes.get(board_id):
                return False
        except OSError as exc:
            log.debug("FileStorage.refresh：白板 %s 的文件看不了，沿用登记的：%s", board_id, exc)
            return False
        if self._own_save(board_id):
            return False
        found = self._read_meta(board_id)
        if found is None:
            return False
        meta, _stamp, mtime = found
        changed = meta != self._metas[board_id]
        self._register(meta, mtime)
        if changed:
            log.info("FileStorage.refresh：白板 %s 的文件在别处改过，已重读元数据", board_id)
        return changed

    def _own_save(self, board_id: str) -> bool:
        """登记着还没写进文件的改动，而文件是自己刚写好的（保存完了，还没登记）：登记的比文件里的新。"""
        if board_id not in self._filed:
            return False
        with self._files:  # 换文件和记下是哪一份在同一把锁里
            seen = self._seen.get(board_id)
            try:
                return seen is not None and seen.same_file(_Stamp.of(self._path(board_id).stat()))
            except OSError as exc:
                log.debug("FileStorage._own_save：白板 %s 的文件看不了：%s", board_id, exc)
                return False

    def _clean_meta(self, raw: Dict[str, Any], version: Any) -> Dict[str, Any]:
        v1 = version == 1 or "canvas" not in raw
        if v1:
            raw = models.convert_v1_meta(raw)
        meta = models.sanitize_meta(raw, self.allow_src)
        if v1 and self.convert_meta is not None:
            try:
                meta = models.sanitize_meta(self.convert_meta(meta), self.allow_src)
            except Exception:  # noqa: BLE001 - 钩子出错不能让白板打不开
                log.exception("convert_meta 出错：%s", meta.get("id"))
        return meta

    # ------------------------------------------------------------ 索引（事件循环线程）

    def _settle(self) -> None:
        """登记工作线程送来的元数据：文件在别处改过后重读的，和另存出来的新白板。"""
        while self._arrived:
            meta, mtime, is_copy = self._arrived.popleft()
            if is_copy:
                self._copies.append(meta)
            elif meta["id"] not in self._metas and meta["id"] not in self._gone:
                continue  # 读的这会儿已经删掉了
            self._unread.discard(meta["id"])
            self._register(meta, mtime)

    def take_copies(self) -> List[Dict[str, Any]]:
        """上次调用以来，因为文件在别处改过而另存出来的新白板的元数据，用来通知界面。"""
        self._settle()
        copies, self._copies = self._copies, []
        return copies

    def get_meta(self, board_id: str) -> Optional[Dict[str, Any]]:
        self._settle()
        if board_id in self._unread:
            self._retry_unread()
        meta = self._metas.get(board_id)
        return json.loads(json.dumps(meta)) if meta is not None else None

    def exists(self, board_id: str) -> bool:
        """有没有这块白板。启动时文件不在的也算有（打开时是只读的 ``missing``），只是不列出来，
        ``get_meta`` 也不给。"""
        self._settle()
        return board_id in self._metas or board_id in self._gone

    def ids(self) -> List[str]:
        self._settle()
        return list(self._metas)

    def count(self, prefix: str = "") -> int:
        self._settle()
        if not prefix:
            return len(self._metas)
        return sum(1 for board_id in self._metas if board_id.startswith(prefix))

    def list(
        self, offset: int = 0, limit: Optional[int] = 100, prefix: str = "", order: Any = "updated"
    ) -> List[Dict[str, Any]]:
        """元数据列表。``order``：``updated``、``created``（从新到旧）、``name``（升序），
        或一个白板 id 的列表（列表中的在前、按列表顺序，其余按 ``created`` 从新到旧排在前面）。"""
        self._settle()
        self._retry_unread()
        metas = [m for board_id, m in self._metas.items() if not prefix or board_id.startswith(prefix)]
        if isinstance(order, list):
            position = {board_id: i for i, board_id in enumerate(order)}
            listed = sorted((m for m in metas if m["id"] in position), key=lambda m: position[m["id"]])
            rest = sorted((m for m in metas if m["id"] not in position), key=lambda m: -m["created"])
            metas = rest + listed
        elif order == "created":
            metas.sort(key=lambda m: -m["created"])
        elif order == "name":
            metas.sort(key=lambda m: (m["name"], m["id"]))
        else:
            metas.sort(key=lambda m: -m["updated"])
        end = None if limit is None else offset + max(0, int(limit))
        return json.loads(json.dumps(metas[offset:end]))

    def put_meta(self, meta: Dict[str, Any], mtime: Optional[float] = None) -> None:
        """登记（新增或更新）一块白板的元数据。``mtime`` 为白板文件的修改时间；不给表示
        这份元数据还没写进文件，进程这时退出的话，下次启动以文件为准。"""
        self._settle()
        meta = models.sanitize_meta(meta, self.allow_src)
        rebased = self._rebased.pop(meta["id"], None)
        if rebased is not None and rebased[0] == mtime:
            meta = rebased[1]
        gone = self._gone.get(meta["id"])
        if gone is not None and mtime is None:
            # 文件还是不在，只是只读的那块改了名：记下来，不当成它回来了
            self._filed.setdefault(meta["id"], gone.meta)
            self._gone[meta["id"]] = gone._replace(meta=meta)
            if not self._closed:
                self._index.set_gone({meta["id"]: self._gone[meta["id"]]})
            return
        self._unread.discard(meta["id"])
        self._register(meta, mtime)

    def _register(self, meta: Dict[str, Any], mtime: Optional[float]) -> None:
        board_id = meta["id"]
        if self._gone.pop(board_id, None) is not None and not self._closed:
            self._index.forget_gone([board_id])
        if mtime is not None:
            self._filed.pop(board_id, None)
        elif board_id in self._metas:
            self._filed.setdefault(board_id, self._metas[board_id])
        self._metas[board_id] = meta
        self._mtimes[board_id] = self._mtimes.get(board_id, 0.0) if mtime is None else mtime
        if not self._closed:
            self._index.put(meta, 0.0 if mtime is None else mtime)

    def drop(self, board_id: str) -> bool:
        """从索引中去掉（事件循环线程），之后在工作线程中调用 :meth:`delete_file`。"""
        self._settle()
        gone = self._gone.pop(board_id, None)
        meta = gone.meta if gone is not None else self._metas.pop(board_id, None)
        if meta is None:
            return False
        self._mtimes.pop(board_id, None)
        self._unread.discard(board_id)
        self._leaving[board_id] = (self._filed.pop(board_id, meta), self._doubt.pop(board_id, None))
        if not self._closed:
            self._index.delete([board_id])
            if gone is not None:
                self._index.forget_gone([board_id])
        return True

    def flush(self) -> None:
        """等待索引写完（测试和关闭时用）。"""
        self._settle()
        self._index.flush()

    def close(self) -> None:
        if self._closed:
            return
        self._settle()
        self._closed = True
        self.kv.close()
        try:
            self._index.close()
        finally:
            self._lock.release()

    # ------------------------------------------------------------ 文件（工作线程）

    def _path(self, board_id: str) -> Path:
        return self.boards_dir / f"{_safe_id(board_id)}{BOARD_SUFFIX}"

    def board_path(self, board_id: str) -> Path:
        return self._path(board_id)

    @staticmethod
    def _parse(data: bytes) -> Dict[str, Any]:
        return FileStorage._open(data)[0]

    @staticmethod
    def _open(data: bytes) -> Tuple[Dict[str, Any], bytes]:
        """白板文件的内容和解压出来的 JSON 原文。"""
        raw = zlib.decompress(data)
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise BoardFileError("文件内容不是预期的结构")
        return payload, raw

    def read_file(self, board_id: str) -> Loaded:
        """读一块白板，返回 ``(meta, strokes, problem)``。

        ``problem`` 为 None 表示文件完整读了出来；否则说明哪里不对，调用方据此
        把这块板锁成只读：

        * ``missing``：写过盘的白板，文件现在不在了（同步盘还没下载、被移走），可能只是暂时的；
        * ``unreadable``：文件打不开（权限、外置盘没挂上……），可能只是暂时的；
        * ``corrupt``：打开了，但解压或解析失败，一笔都读不出来；
        * ``partial``：大部分读出来了，但有笔画解不开或者不合法；
        * ``newer``：文件是更新版本的程序写的，这一版可能认不全里面的内容。

        这些情况下原文件都不能被覆盖：写回去就只剩这一版读得出来的那部分。
        前三种情况下元数据是上次登记的那份。登记过但从没写过盘的白板，以及没登记过的 id，
        返回空白板（元数据由调用方补上）。
        """
        with self._files:
            for kept in self._kept.values():
                if kept.copy["id"] == board_id:
                    kept.opened = True
        for attempt in range(READ_ATTEMPTS):
            writes = self._writes.get(board_id, 0)
            result, stamp, mtime = self._read_once(board_id)
            if self._note_read(board_id, result, stamp, mtime, writes, attempt == READ_ATTEMPTS - 1):
                break
            log.info("FileStorage.read_file：白板 %s 读的这会儿文件变了，重读", board_id)
        return result

    def _read_once(self, board_id: str) -> Tuple[Loaded, Optional[_Stamp], Optional[float]]:
        """读一遍文件：``(元数据, 笔画, 问题)``、读到的是哪一份、它的修改时间（没读出元数据时为 None）。"""
        gone = self._gone.get(board_id)
        known = gone.meta if gone is not None else self._metas.get(board_id)
        fallback = models.sanitize_meta(known or {"id": board_id}, self.allow_src)
        path = self._path(board_id)
        stamp: Optional[_Stamp] = None
        try:
            stat, data = _read_whole(path)
            stamp = _Stamp.of(stat, data)
            payload, raw = self._open(data)
            marks = _marks_in(raw, payload)
            self.unpack(payload)
        except FileNotFoundError as exc:
            if gone is None and (known is None or not self._mtimes.get(board_id)):
                return Loaded(fallback, [], None), None, None
            log.error("白板 %s 的文件不在了：%s", board_id, exc)
            problem = {"reason": "missing", "detail": _why(exc)}
        except OSError as exc:
            log.error("白板 %s 读取失败：%s", board_id, exc)
            problem = {"reason": "unreadable", "detail": _why(exc)}
        except (ValueError, zlib.error) as exc:
            log.error("白板 %s 文件损坏：%s", board_id, exc)
            problem = {"reason": "corrupt", "detail": str(exc)}
        else:
            result = self._decode(board_id, payload)
            result.marks = marks
            return result, stamp, stat.st_mtime
        return Loaded(fallback, [], problem), stamp, None

    def _note_read(
        self, board_id: str, result: Loaded, stamp: Optional[_Stamp], mtime: Optional[float], writes: int, last: bool
    ) -> bool:
        """记下读到的是哪一份：读全了的以后可以直接覆盖，没读全的要先另存。

        读的这会儿文件又变了（改了名、同步盘换掉了）时不记，返回 False 让调用方重读；已经是最后
        一次（``last``）就记下读到的那份，之后写它时会先把磁盘上的另存。"""
        meta, _strokes, problem = result
        if stamp is None and problem is None:
            return True  # 从没写过盘
        with self._files:
            fresh = self._writes.get(board_id, 0) == writes and self._is_current(board_id, stamp)
            if not fresh and not last:
                return False
            before = self._seen.pop(board_id, None)
            if result.marks:
                self._marks[board_id] = result.marks
                self._followed.pop(board_id, None)
            if problem is None and stamp is not None:
                self._seen[board_id] = stamp
                self._doubt.pop(board_id, None)
            else:
                self._doubt[board_id] = _Doubt(meta, stamp, stand_in=mtime is None)
            if fresh and mtime is not None and stamp is not None and (before is None or not before.same_file(stamp)):
                self._arrived.append((meta, mtime, False))  # 索引里的是旧的，换成刚读到的
        return True

    def _is_current(self, board_id: str, stamp: Optional[_Stamp]) -> bool:
        """磁盘上现在还是读到的那份。读的时候就看不到的，不再比。"""
        if stamp is None:
            return True
        try:
            return _Stamp.of(self._path(board_id).stat()).same_file(stamp)
        except OSError as exc:
            log.debug("FileStorage._is_current：白板 %s 的文件看不了，当作变了：%s", board_id, exc)
            return False

    def _decode(self, board_id: str, payload: Dict[str, Any]) -> Loaded:
        problem: Optional[Dict[str, Any]] = None
        version = payload.get("v", 1)
        if _is_newer(version) or isinstance(version, bool):
            log.warning("白板 %s 由更新的版本写入（v=%r，本版 %d）", board_id, version, newest_version())
            problem = {"reason": "newer", "version": version}

        raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        if not models.is_number(raw_meta.get("created")):
            # 没写什么时候新建的：用登记过的，不然每次读出来都不一样（Hub._tag 靠它认是不是同一块）
            raw_meta = {**raw_meta, "created": (self._metas.get(board_id) or {}).get("created", 0)}
        meta = self._clean_meta({**raw_meta, "id": board_id}, version)
        raw_strokes = payload.get("strokes", [])
        if not isinstance(raw_strokes, list):
            raw_strokes = [raw_strokes]  # 让下面按「一条不合法的笔画」处理
        strokes: List[Dict[str, Any]] = []
        dropped = 0
        for index, raw in enumerate(raw_strokes):
            stroke = self._decode_stroke(raw)
            if stroke is None:
                dropped += 1
                continue
            stroke.setdefault("n", index)
            strokes.append(stroke)
        strokes.sort(key=lambda s: s["n"])
        if dropped and problem is None:
            log.error("白板 %s 有 %d 笔读不出来", board_id, dropped)
            problem = {"reason": "partial", "dropped": dropped}
        loaded = Loaded(meta, strokes, problem)
        loaded.cids = _ops_in(payload)
        return loaded

    @staticmethod
    def _decode_stroke(raw: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(raw, dict):
            return None
        packed = raw.get("p")
        if isinstance(packed, str):
            try:
                raw = dict(raw, p=codec.decode_points_b64(packed))
            except (ValueError, TypeError) as exc:
                log.warning("笔画 %s 解码失败：%s", raw.get("id"), exc)
                return None
        return models.sanitize_stroke(raw)

    def look(self, board_id: str, locked: bool = False) -> Optional[Look]:
        """白板文件现在是不是上次读写的那份，只看大小和时间，不读内容。

        是那份返回 None；不是就返回现在的样子（只用来比是不是同一份）；文件不在了、看不了返回 :data:`AWAY`。
        ``locked``：内存里是没读全的那份。上次没读到内容的，现在打得开就算变了。"""
        path = self._path(board_id)
        doubt = self._doubt.get(board_id) if locked else None
        known = doubt.stamp if doubt is not None else None if locked else self._seen.get(board_id)
        try:
            stat = path.stat()
            if known is not None and known.same_file(_Stamp.of(stat)):
                return None
            if locked:
                if not S_ISREG(stat.st_mode):
                    return AWAY
                with open(path, "rb") as handle:
                    handle.read(1)
        except OSError as exc:
            log.debug("FileStorage.look：白板 %s 的文件看不了：%s", board_id, exc)
            return AWAY
        return _Stamp.of(stat)[:3]

    def stamp(self, board_id: str) -> Optional[str]:
        """白板文件现在是哪一份，换过就不一样。不在了、看不了返回 None。"""
        try:
            stat = self._path(board_id).stat()
        except OSError as exc:
            log.debug("FileStorage.stamp：白板 %s 的文件看不了：%s", board_id, exc)
            return None
        return f"{stat.st_mtime_ns:x}-{stat.st_size:x}"

    def whole_file(self, board_id: str) -> Tuple[str, List[str], List[str], bytes]:
        """白板文件原样读出来（工作线程）：``(哪一份, 版本编号, 操作编号, 内容)``。读不出来抛异常。"""
        stat, data = _read_whole(self._path(board_id))
        payload, raw = self._open(data)
        return f"{stat.st_mtime_ns:x}-{stat.st_size:x}", _marks_in(raw, payload), _ops_in(payload), data

    def last_mark(self, board_id: str) -> str:
        """上次读写的那一份的版本编号。"""
        return (self._marks.get(board_id) or [""])[-1]

    def compare(self, meta: Dict[str, Any], strokes: List[Dict[str, Any]], cids: Sequence[str] = ()) -> Optional[str]:
        """白板文件被别处换掉之后，里面的和 ``meta``、``strokes`` 这份比，谁新谁旧（工作线程）。这份是上次读写的
        那一版，没有别的改动。返回 :data:`NEWER`、:data:`OLDER`、:data:`APART`；读不全返回 None。

        先后只看文件里的编号：那份记着我们这一版的，是接着我们改的；它是我们接着改过的某一版，就是旧的。都不是
        的时候，我们有的它都有也算接着改的，否则认不出来。不看时间：两台电脑的钟可能不一样。"""
        board_id = meta["id"]
        try:
            _stat, data = _read_whole(self._path(board_id))
            seen = self._seen.get(board_id)
            if seen is not None and seen.digest == _digest(data):
                return NEWER
            theirs, raw = self._open(data)
        except (OSError, ValueError, zlib.error) as exc:
            log.warning("FileStorage.compare：白板 %s 现在的文件读不全：%s", board_id, exc)
            return None
        if not isinstance(theirs.get("meta"), dict) or not isinstance(theirs.get("strokes"), list):
            return None
        marks = _marks_in(raw, theirs)
        with self._files:
            ours, followed = self._marks.get(board_id, []), self._followed.setdefault(board_id, set())
            if (ours and ours[-1] in marks) or not followed.isdisjoint(marks):
                followed.add(marks[-1])
                return NEWER
        draft = _Draft(self._payload(meta, strokes), cids, ours)
        if _comes_before(theirs, marks, draft):
            return OLDER
        now = self._clean_meta({**theirs["meta"], "id": board_id}, theirs.get("v", 1))
        if all(now.get(key) == meta.get(key) for key in ("canvas", "layers")) and _has_all(theirs, draft.payload):
            self._follow(board_id, marks)
            return NEWER
        return APART

    def _follow(self, board_id: str, marks: List[str]) -> None:
        """别处这一版没有要抢救的了：之后接着它改的也一样。"""
        with self._files:
            self._followed.setdefault(board_id, set()).add(marks[-1])

    def keep_ours(self, meta: Dict[str, Any], strokes: List[Dict[str, Any]]) -> None:
        """内存里的和文件认不出先后：文件不动，内存里的另存成一块新白板（工作线程）。存不下来抛 OSError。

        和别处改过的那几份存在一起（:meth:`_add_to_kept`）：存过的不再存，短时间内的合并到同一块里。"""
        board_id = meta["id"]
        payload = json.loads(_json_bytes(self._payload(meta, strokes)))
        data = zlib.compress(_json_bytes(payload), 6)
        with self._files:
            seen = self._seen.get(board_id)
            changed = seen.mtime_ns / 1e9 if seen is not None else time.time()
            self._keep_version(board_id, _digest(data), payload, self._path(board_id), changed, ours=True)
        self._finish_copies(board_id)
        try:
            theirs, raw = self._open(_read_whole(self._path(board_id))[1])
        except (OSError, ValueError, zlib.error) as exc:
            log.debug("FileStorage.keep_ours：白板 %s 现在的文件读不全，等它变了再看：%s", board_id, exc)
            return
        self._follow(board_id, _marks_in(raw, theirs))

    def version_of(self, board_id: str) -> Optional[bytes]:
        """上次完整读出或写入的内容的摘要。不知道（没读全、只看过大小和时间）时返回 None。"""
        seen = self._seen.get(board_id)
        return seen.digest if seen is not None else None

    @classmethod
    def encode(cls, meta: Dict[str, Any], strokes: List[Dict[str, Any]], cids: Sequence[str] = ()) -> bytes:
        return _seal(_json_bytes(cls._payload(meta, strokes)), cids, ())[0]

    @staticmethod
    def _payload(meta: Dict[str, Any], strokes: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "v": _version_for(strokes),
            "meta": meta,
            "strokes": [_packed(s, i) for i, s in enumerate(strokes)],
        }

    def write_file(
        self,
        meta: Dict[str, Any],
        strokes: List[Dict[str, Any]],
        skip: Optional[Callable[[], bool]] = None,
        cids: Sequence[str] = (),
    ) -> Optional[float]:
        """写白板文件，返回文件修改时间。``skip()`` 在写入前调用，返回 True 时放弃写入
        并返回 None（白板在编码期间被删除）。``cids``：这份内容里已经算上的操作编号。"""
        draft = _Draft(self._payload(meta, strokes), cids, self._marks.get(meta["id"], []))
        return self._replace(meta["id"], draft, skip=skip)

    def _replace(
        self,
        board_id: str,
        draft: _Draft,
        based_on: Optional[_Stamp] = None,
        skip: Optional[Callable[[], bool]] = None,
    ) -> Optional[float]:
        """用 ``draft`` 换掉白板文件，返回修改时间。文件和上次读写时（``based_on`` 给出时：和它）
        不一样，就先把它另存一份。

        先把新内容整个写好、落盘，再比对和替换：比对到替换之间只隔一次系统调用。"""
        path = self._path(board_id)
        body = _json_bytes(draft.payload)
        blob, marks = self._finish_draft(body, draft)
        if skip is not None and skip():
            return None
        with tempfiles.beside(path) as tmp:
            _fill(tmp, blob)
            seen = based_on
            # 另存要读、要写，这会儿文件可能又被换掉：另存到没有新的为止
            for _ in range(KEEP_ATTEMPTS):
                with self._files:
                    seen = seen or self._seen.get(board_id)
                    known = self._keep_outside_change(board_id, path, blob, seen, draft)
                    if known is None:
                        stat = os.stat(tmp)
                        os.replace(tmp, path)
                        self._seen[board_id] = _Stamp.of(stat, blob)
                        self._marks[board_id] = marks
                        self._followed.pop(board_id, None)
                        self._doubt.pop(board_id, None)
                        self._writes[board_id] = self._writes.get(board_id, 0) + 1
                        return stat.st_mtime
                    seen = self._seen[board_id]
                self._finish_copies(board_id)
                if known and draft.marks is not None:
                    # 那几版已经留好了。记下来：写过它们的那台看到这个文件，就知道自己的没有丢，不用再存一块
                    draft = draft._replace(marks=_join(known, draft.marks))
                    blob, marks = self._finish_draft(body, draft)
                    _fill(tmp, blob)
        raise OSError(errno.EBUSY, f"白板 {board_id} 的文件一直在变，这次不写")

    @staticmethod
    def _finish_draft(body: bytes, draft: _Draft) -> Tuple[bytes, List[str]]:
        if draft.marks is None:
            return zlib.compress(body, 6), []
        return _seal(body, draft.cids, draft.marks)

    def _keep_outside_change(
        self, board_id: str, path: Path, blob: bytes, seen: Optional[_Stamp], draft: _Draft
    ) -> Optional[List[str]]:
        """要被换掉的文件不是我们上次读写的那份时，把它另存成一块新白板，返回它的版本编号（读不全的没有）。
        存不下来就抛 OSError，这次不写。没有要另存的返回 None。"""
        try:
            stat = path.stat()
        except FileNotFoundError:
            if seen is not None:
                log.warning("FileStorage._keep_outside_change：白板 %s 的文件不见了，重新写出", board_id)
            return None
        if seen is not None and seen.same_file(_Stamp.of(stat)):
            return None
        try:
            data: Optional[bytes] = _read_whole(path)[1]
        except OSError as exc:
            log.error("FileStorage._keep_outside_change：白板 %s 现在的文件读不出来，原样留下：%s", board_id, exc)
            data = None
        known: List[str] = []
        if data is None or (data != blob and (seen is None or seen.digest != _digest(data))):
            known = self._save_outside(board_id, path, data, stat.st_mtime, draft)
        # 记下这一份已经留好了（或者只是时间变了）；换不成的话下一轮还会再来，那时不用再存一份
        self._seen[board_id] = _Stamp.of(stat, data)
        return known

    def _save_outside(
        self, board_id: str, path: Path, data: Optional[bytes], mtime: float, draft: Optional[_Draft] = None
    ) -> List[str]:
        """留下别处改过的那份，返回它的版本编号。``draft`` 是要换上去的：那份只是它接着改过的旧的一版，
        又没有它没有的内容，就不用留。"""
        payload: Optional[Dict[str, Any]] = None
        marks: List[str] = []
        if data is not None:
            try:
                payload, raw = self._open(data)
                marks = _marks_in(raw, payload)
            except (ValueError, zlib.error) as exc:
                log.warning("FileStorage._save_outside：白板 %s 在别处改过的那份读不全，原样留下：%s", board_id, exc)
        if payload is not None and draft is not None and _comes_before(payload, marks, draft):
            if _has_all(draft.payload, payload):
                log.warning("FileStorage._save_outside：白板 %s 的文件被换成了旧的一份，这里都有，不另存", board_id)
                return marks
        self._keep_version(board_id, _digest(data) if data is not None else None, payload, path, mtime)
        return marks

    def _keep_version(
        self,
        board_id: str,
        digest: Optional[bytes],
        payload: Optional[Dict[str, Any]],
        path: Path,
        mtime: float,
        ours: bool = False,
    ) -> None:
        """留下一块白板的另一个版本：短时间内留过的合并进去，否则另存成一块新白板。"""
        if digest is not None and self._add_to_kept(board_id, digest, payload, ours):
            return
        raw_meta = payload.get("meta") if payload is not None else None
        source = {**raw_meta, "updated": None} if isinstance(raw_meta, dict) else None
        copy, stamp = self._make_copy(board_id, path, payload, mtime)
        digests = {digest} if digest is not None else set()
        self._kept[board_id] = _Kept(copy, stamp, source, digests, time.monotonic(), ours=ours)
        log.warning("白板 %s 有两个版本，一份另存为 %s（%s）", board_id, copy["id"], copy["name"])

    def _add_to_kept(self, board_id: str, digest: bytes, payload: Optional[Dict[str, Any]], ours: bool) -> bool:
        """别处那份已经留着，或者能合并到刚才另存的那份里，就返回 True。

        两个程序轮流写同一块白板时每次保存都会走到这里，每次另存一块的话白板库很快就满了。合并之后
        两版的笔画都在；那份打开过、改过，或者合起来会少东西，就不动它，由调用方另存一份。
        有一份是内存里的（``ours``），同一笔两边不一样也不合并：挪过的那一笔可能只有它有。"""
        kept = self._kept.get(board_id)
        if kept is None:
            return False
        target = self._path(kept.copy["id"])
        try:
            if not _Stamp.of(target.stat()).same_file(kept.stamp):
                return False
            if digest in kept.digests:
                return True
            if kept.opened or payload is None or time.monotonic() - kept.at >= MERGE_COPIES:
                return False
            old, raw = self._open(target.read_bytes())
        except (OSError, ValueError, zlib.error) as exc:
            log.debug("FileStorage._add_to_kept：另存的 %s 用不了了：%s", kept.copy["id"], exc)
            return False
        raw_meta, versions = payload.get("meta"), (old.get("v"), payload.get("v"))
        if not isinstance(raw_meta, dict) or {**raw_meta, "updated": None} != kept.source:
            return False
        if not all(isinstance(v, int) and BASE_FILE_VERSION <= v <= newest_version() for v in versions):
            return False
        strokes = reconcile.merge_strokes(old.get("strokes"), payload.get("strokes"))
        if strokes is None or ((ours or kept.ours) and not _has_all({**old, "strokes": strokes}, old)):
            return False
        meta = self._clean_meta({**old["meta"], "updated": raw_meta.get("updated")}, max(versions))
        merged = {**old, "v": max(versions), "meta": meta, "strokes": strokes}
        stat = atomic_write(target, _repack(merged, _marks_in(raw, old)))
        kept.copy, kept.stamp, kept.at = meta, _Stamp.of(stat), time.monotonic()
        kept.digests.add(digest)
        kept.ours = kept.ours or ours
        self._seen[meta["id"]] = kept.stamp
        self._arrived.append((meta, stat.st_mtime, False))
        log.warning("白板 %s 的文件又在别处改过，合并到另存的 %s 里", board_id, meta["id"])
        return True

    def _make_copy(
        self, board_id: str, path: Path, payload: Optional[Dict[str, Any]], mtime: float
    ) -> Tuple[Dict[str, Any], _Stamp]:
        new_id = models.new_id()
        target = self._path(new_id)
        known = self._metas.get(board_id) or {}
        if payload is None:
            name = outside_name(known.get("name", ""), mtime)
            meta = models.sanitize_meta({**known, "id": new_id, "name": name}, self.allow_src)
            try:
                os.link(path, target)  # 不用读内容也能留下来
            except OSError as exc:
                log.debug("FileStorage._make_copy：%s 建不了硬链接，改用复制：%s", path, exc)
                _copy_whole(path, target)
            stat = target.stat()
        else:
            raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
            name = raw_meta["name"] if isinstance(raw_meta.get("name"), str) else known.get("name", "")
            raw_meta = {**raw_meta, "name": outside_name(name, mtime)}
            meta = self._adopt(payload, raw_meta, new_id)
            stat = atomic_write(target, zlib.compress(_json_bytes(payload), 6))
        self._seen[new_id] = _Stamp.of(stat)
        if payload is None or self.convert_copy is None:
            self._arrived.append((meta, stat.st_mtime, True))
        else:
            self._unfinished.setdefault(board_id, []).append((meta, stat.st_mtime))
        return meta, self._seen[new_id]

    def _finish_copies(self, board_id: str) -> bool:
        """替 ``board_id`` 刚另存的那几份调用 ``convert_copy``，再登记。有没补充成的返回 False。

        不拿着 ``_files``：使用者可能要复制很大的文件，别的白板这时照样能存。"""
        done = True
        for meta, mtime in self._unfinished.pop(board_id, []):
            saved = [(meta, mtime)]
            try:
                self.convert_copy(
                    board_id,
                    json.loads(json.dumps(meta)),
                    lambda changed, saved=saved: saved.append(
                        self._complete_copy(board_id, saved[0][0]["id"], changed)
                    ),
                )
            except Exception:  # noqa: BLE001 - 钩子出错不能挡住保存
                done = False
                log.exception("FileStorage._finish_copies：另存的 %s 没有补充成，保持原样", meta["id"])
            self._arrived.append((*saved[-1], True))
        return done

    def _complete_copy(self, board_id: str, copy_id: str, meta: Dict[str, Any]) -> Tuple[Dict[str, Any], float]:
        """把补充过的元数据写进刚另存的 ``copy_id``，返回元数据和修改时间。更新版本写的文件只改动过的
        几项。写不进去抛 OSError，文件还是原来那份。"""
        path = self._path(copy_id)
        with self._files:
            if not self._is_current(copy_id, self._seen.get(copy_id)):
                raise OSError(errno.EBUSY, f"另存的白板 {copy_id} 已经被改过")
            payload, raw = self._open(path.read_bytes())
            marks = _marks_in(raw, payload)
            raw_meta, version = payload["meta"], payload.get("v", 1)
            before = self._clean_meta({**raw_meta, "id": copy_id}, version)
            meta = models.sanitize_meta({**meta, "id": copy_id}, self.allow_src)
            changed = {key: value for key, value in meta.items() if value != before.get(key)}
            payload["meta"] = {**raw_meta, **changed} if _is_newer(version) else meta
            stat = atomic_write(path, _repack(payload, marks))
            stamp = self._seen[copy_id] = _Stamp.of(stat)
            kept = self._kept.get(board_id)
            if kept is not None and kept.copy["id"] == copy_id:
                kept.copy, kept.stamp = meta, stamp
        return meta, stat.st_mtime

    def _adopt(self, payload: Dict[str, Any], raw_meta: Dict[str, Any], board_id: str) -> Dict[str, Any]:
        """把一份白板文件的内容改成 id 为 ``board_id`` 的白板：``payload`` 原地改好，返回元数据。
        收过哪些操作（``cids``）是原来那块白板的事，不带过来。

        更新版本写的文件，元数据里不认识的字段原样保留。"""
        version = payload.get("v", 1)
        payload.pop("cids", None)
        meta = self._clean_meta({**raw_meta, "id": board_id}, version)
        payload["meta"] = {**raw_meta, "id": board_id} if _is_newer(version) else meta
        if isinstance(version, int) and version < BASE_FILE_VERSION:
            payload["v"] = BASE_FILE_VERSION
        return meta

    def rewrite_meta(self, meta: Dict[str, Any]) -> Optional[float]:
        """只改白板文件里的元数据，笔画原样保留（用于只读白板的改名）。

        更新版本写的文件里多出来的字段也保留。文件不存在时返回 None。

        ``meta`` 是在登记的那份上改的。文件在别处改过，或者登记的那份是没读出来时占位的，
        就只把改了的几项加到文件现在的元数据上，其余以文件为准。"""
        board_id = meta["id"]
        path = self._path(board_id)
        try:
            stat, data = _read_whole(path)
        except FileNotFoundError:
            log.warning("FileStorage.rewrite_meta：白板 %s 的文件不在，元数据没有写进去", board_id)
            return None
        payload, raw = self._open(data)
        listing, marks = payload.get("cids"), _marks_in(raw, payload)
        seen, doubt = self._seen.get(board_id), self._doubt.get(board_id)
        expected = doubt.stamp if doubt is not None else seen
        stamp = _Stamp.of(stat, data)
        rebased = (doubt is not None and doubt.stand_in) or expected is None or not expected.same_file(stamp)
        given = meta
        if rebased:
            base = doubt.meta if doubt is not None else self._metas.get(board_id, {})
            raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
            current = self._clean_meta({**raw_meta, "id": board_id}, payload.get("v", 1))
            meta = models.sanitize_meta(_rebase(meta, base, current), self.allow_src)
            log.warning("FileStorage.rewrite_meta：白板 %s 的文件和登记的那份不一样，只改这次动过的几项", board_id)
        payload["meta"] = meta
        version = payload.get("v", 1)
        if isinstance(version, int) and version < BASE_FILE_VERSION:
            payload["v"] = BASE_FILE_VERSION
        if listing is not None and not isinstance(listing, list):
            draft = _Draft(payload, (), None)  # 更新版本的写法，不认识，原样留着
        else:
            payload.pop("cids", None)
            draft = _Draft(payload, _ops_in({"cids": listing}), marks)
        mtime = self._replace(board_id, draft, based_on=stamp)
        if doubt is not None:
            # 笔画还是没读全的那些：之后整块写它仍然要先另存。下次比的底是调用方手里现在这份，
            # 不是最初那份：否则「改回原来的值」会被当成没有改
            with self._files:
                self._doubt[board_id] = _Doubt(given, self._seen.pop(board_id), stand_in=rebased)
        if rebased:
            self._rebased[board_id] = (mtime, meta)
        return mtime

    def delete_file(self, board_id: str) -> None:
        """删掉白板文件（先 :meth:`drop`）。

        回收站里的白板可能已经在另一台电脑上恢复、接着写了：文件和登记的那份不一样时，先另存成
        一块新白板；读不出来、核对不了的挪到 ``backups/locked/``。另存不了就抛 OSError，不删。"""
        path = self._path(board_id)
        meta, doubt = self._leaving.pop(board_id, (self._metas.get(board_id), self._doubt.get(board_id)))
        expected = doubt.stamp if doubt is not None else self._seen.get(board_id)
        for _ in range(KEEP_ATTEMPTS):
            with self._files:
                if self._keep_before_delete(board_id, path, meta, expected):
                    path.unlink(missing_ok=True)
                    self._seen.pop(board_id, None)
                    self._doubt.pop(board_id, None)
                    self._kept.pop(board_id, None)
                    self._marks.pop(board_id, None)
                    self._followed.pop(board_id, None)
                    self._writes[board_id] = self._writes.get(board_id, 0) + 1
                    return
                expected = self._seen.get(board_id)
            if not self._finish_copies(board_id):
                raise OSError(errno.EIO, f"白板 {board_id} 在别处改过的那份还要用它的文件，这次不删")
        raise OSError(errno.EBUSY, f"白板 {board_id} 的文件一直在变，这次不删")

    def _keep_before_delete(
        self, board_id: str, path: Path, meta: Optional[Dict[str, Any]], expected: Optional[_Stamp]
    ) -> bool:
        """删除之前核对。可以删（或者已经不在了）返回 True；刚留下了一份返回 False，要再核对一遍。"""
        try:
            stat = path.stat()
            if expected is not None and expected.same_file(_Stamp.of(stat)):
                return True
            data = _read_whole(path)[1]
            if expected is not None and expected.digest == _digest(data):
                return True
            payload = self._parse(data)
        except FileNotFoundError:  # 忽略：已经不在了，要的就是这样
            return True
        except (OSError, ValueError, zlib.error) as exc:
            target = self._backup_path(path)
            os.replace(path, target)
            log.warning("FileStorage.delete_file：白板 %s 读不出来（%s），挪到 %s", board_id, exc, target)
            return False
        raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        # 启动后没打开过的只知道大小和时间，按元数据认（改了笔画，``updated`` 也会变）
        known = expected is not None and expected.digest is not None
        if not known and self._clean_meta({**raw_meta, "id": board_id}, payload.get("v", 1)) == meta:
            return True
        self._save_outside(board_id, path, data, stat.st_mtime)
        self._seen[board_id] = _Stamp.of(stat, data)
        return False

    def _backup_path(self, path: Path) -> Path:
        """``backups/locked/`` 里还没用过的文件名。"""
        folder = self.root / "backups" / "locked"
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}"
        target = folder / f"{stem}{BOARD_SUFFIX}"
        counter = 1
        while target.exists():
            target = folder / f"{stem}-{counter}{BOARD_SUFFIX}"
            counter += 1
        return target

    def backup_file(self, board_id: str) -> Optional[Path]:
        """把白板文件原样复制到 ``backups/locked/``，返回副本路径；从没写过文件的返回 None。

        解锁一块读不全的白板之前调用：之后的存盘会用读得出来的内容覆盖原件。文件不在，或者内容还
        一次都没读到时抛 OSError，不让解锁：屏幕上是空的，解锁之后写出来的就是一块只有新笔画的板。
        文件回来以后重新打开就能照常写。文件和没读全的那份不一样了（可能刚下载完）也抛。"""
        path = self._path(board_id)
        doubt = self._doubt.get(board_id)
        if doubt is not None and doubt.stamp is None:
            raise OSError(errno.ENOENT, f"白板 {board_id} 的内容还没读到，不能解锁")
        if not path.exists():
            if board_id in self._gone or self._mtimes.get(board_id):
                raise OSError(errno.ENOENT, f"白板 {board_id} 的文件不在，不能解锁")
            return None
        before = sorted((self.root / "backups" / "locked").glob(f"{path.stem}-*{BOARD_SUFFIX}"))
        target = self._backup_path(path)
        _copy_whole(path, target)
        data = target.read_bytes()
        if doubt is not None:
            if _digest(data) != doubt.stamp.digest:
                target.unlink(missing_ok=True)
                raise OSError(errno.EBUSY, f"白板 {board_id} 的文件变了，重新读过再说")
            with self._files:
                self._seen[board_id] = doubt.stamp  # 备份的就是当时没读全的那份，可以换掉了
                # 之后存的缺了没读出来的那些，不能算接着它改的：别的电脑、配对的 iPad 会当成是删掉的
                self._marks.pop(board_id, None)
        for copy in before:
            if copy.stat().st_size == len(data) and copy.read_bytes() == data:
                target.unlink(missing_ok=True)  # 重启应用之后又解除只读，内容没变：以前备份过
                return copy
        return target

    def still_unlocked(self, board_id: str, version: Optional[bytes]) -> bool:
        """刚读出来的就是 ``version`` 那份内容（:meth:`version_of`）。这个进程里解除过它的只读，备份过，不用再问。"""
        doubt = self._doubt.get(board_id)
        if version is None or doubt is None or doubt.stamp is None or doubt.stamp.digest != version:
            return False
        with self._files:
            self._seen[board_id] = self._doubt.pop(board_id).stamp
        return True

    def owns(self, path: Path) -> Optional[str]:
        """``path`` 是本存储目录里某块白板自己的文件时返回它的 id，否则返回 None。"""
        try:
            if path.resolve().parent != self.boards_dir.resolve() or path.suffix != BOARD_SUFFIX:
                return None
        except OSError as exc:
            log.debug("FileStorage.owns：%s 解析不了路径，当作不是本存储的文件：%s", path, exc)
            return None
        return path.stem if path.stem in self._metas else None

    def copy_in(
        self, path: Path, board_id: str, cids: bool = False
    ) -> Tuple[Dict[str, Any], float, Dict[str, Any], str]:
        """把存储目录之外的一个 ``.wbz`` 复制成 id 为 ``board_id`` 的白板文件（工作线程）。

        文件内容原样保留，只换 id，所以读不全或由更新版本写入的文件导入后同样以只读
        白板打开。``cids``：里面记着的操作编号也留下。
        返回 ``(meta, mtime, 原文件的元数据, 原 id)``；登记由调用方完成。
        """
        try:
            payload = self._parse(_read_whole(path)[1])
        except OSError as exc:
            log.warning("FileStorage.copy_in：%s 打不开：%s", path, exc)
            raise BoardFileError(f"文件打不开：{_why(exc)}") from exc
        except (ValueError, zlib.error) as exc:
            raise BoardFileError("文件已损坏，读不出来") from exc
        raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        old_id = raw_meta.get("id") if isinstance(raw_meta.get("id"), str) else path.stem
        self.unpack(payload)
        ops = _ops_in(payload) if cids else ()
        meta = self._adopt(payload, raw_meta, board_id)
        return meta, self._replace(board_id, _Draft(payload, ops, ())), raw_meta, old_id


def _repack(payload: Dict[str, Any], marks: Sequence[str]) -> bytes:
    """另存的那块改过之后的文件内容，接着 ``marks`` 记编号。"""
    ops = _ops_in(payload)
    return _seal(_json_bytes({key: value for key, value in payload.items() if key != "cids"}), ops, marks)[0]


def _comes_before(theirs: Dict[str, Any], marks: List[str], draft: _Draft) -> bool:
    """``theirs``（``marks`` 是它的版本编号）是 ``draft`` 接着改过的旧的一版。

    不记版本编号的旧版本写的，看操作编号：是 ``draft`` 的前面一段，又不比它晚，就是旧的。"""
    if marks[-1] in (draft.marks or ()):
        return True
    ops, ours = _ops_in(theirs), list(draft.cids)
    if len(marks[-1]) > len(_mark(b"")) or not ops or ops[-1] not in ours[:-1]:
        return False
    before = ours[: ours.index(ops[-1]) + 1]
    size = min(len(before), len(ops))
    raw_meta = theirs.get("meta")
    updated = raw_meta.get("updated") if isinstance(raw_meta, dict) else None
    return (
        before[-size:] == ops[-size:]
        and models.is_number(updated)
        and updated <= draft.payload["meta"].get("updated", 0)
    )


def _has_all(whole: Dict[str, Any], part: Dict[str, Any]) -> bool:
    """``part`` 的每一笔、每一张图片，``whole`` 里都一模一样地有（两份都是文件里的写法）。"""
    metas = [payload.get("meta") if isinstance(payload.get("meta"), dict) else {} for payload in (whole, part)]
    layers, needed = (meta.get("layers") if isinstance(meta.get("layers"), list) else [] for meta in metas)
    if not isinstance(whole.get("strokes"), list) or not isinstance(part.get("strokes"), list):
        return False
    found = {stroke.get("id"): stroke for stroke in whole["strokes"] if isinstance(stroke, dict)}
    return all(layer in layers for layer in needed) and all(
        isinstance(stroke, dict) and found.get(stroke.get("id")) == stroke for stroke in part["strokes"]
    )


def _rebase(meta: Dict[str, Any], base: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """``meta`` 相对 ``base`` 改了的几项（``data`` 按键），加到 ``current`` 上。"""
    out = {**current, **{key: value for key, value in meta.items() if value != base.get(key)}}
    new, old = meta.get("data") or {}, base.get("data") or {}
    changes = {key: new.get(key) for key in {*new, *old} if new.get(key) != old.get(key)}
    out["data"] = models.merge_data(current.get("data") or {}, changes)
    return out


def _index_is_damaged(exc: sqlite3.DatabaseError) -> bool:
    """索引文件本身坏了（可以删掉重建），还是只是现在打不开（只读、被占用、磁盘满，不能删）。"""
    if not isinstance(exc, sqlite3.OperationalError):
        return True
    code = getattr(exc, "sqlite_errorcode", None)  # Python 3.11 起才有
    if code is None:
        return "no such column" in str(exc)
    return code & 0xFF == 1  # SQLITE_ERROR：表的结构不对
