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

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
import time
import weakref
import zlib
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from . import codec, dirlock, models

log = logging.getLogger(__name__)

# 能读的最高版本。没有文字框的白板仍然写成 2，旧版应用照常打开；有文字框的写成 3，
# 旧版应用把它当成「更新的版本写的」只读打开，不会把文字框当成笔画存坏。
FILE_VERSION = 3
BASE_FILE_VERSION = 2
BOARD_SUFFIX = ".wbz"
MAX_KV_BYTES = 1024 * 1024
# 启动时没读出来的白板文件，列表再用到时隔多久重读一次（秒）
RETRY_UNREAD = 5.0

ConvertMeta = Callable[[Dict[str, Any]], Dict[str, Any]]
ConvertCopy = Callable[[str, Dict[str, Any]], Dict[str, Any]]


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


def _digest(data: bytes) -> bytes:
    return hashlib.blake2b(data, digest_size=16).digest()


def _write_temp(path: Path, data: bytes) -> str:
    """在 ``path`` 旁边写好并落盘一个临时文件，返回它的路径，由调用方替换过去。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return tmp


def atomic_write(path: Path, data: bytes) -> None:
    """先写临时文件再替换，避免关机 / 断电时留下半截文件。"""
    tmp = _write_temp(path, data)
    try:
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# 旧名字，白板应用沿用
_atomic_write = atomic_write


def _safe_id(board_id: str) -> str:
    safe = "".join(ch for ch in board_id if ch.isalnum() or ch in "-_")
    if not safe or safe != board_id:
        raise ValueError(f"非法白板 id：{board_id!r}")
    return safe


def outside_name(name: str, changed: float) -> str:
    """别处改过的那一份另存时的名字：原来的名字加上它在别处改动的时间，总长不超过名字的上限。"""
    suffix = " 在别处改过的版本 " + time.strftime("%m-%d %H:%M", time.localtime(changed))
    return (name or "白板")[: models.MAX_NAME - len(suffix)].rstrip() + suffix


class KeyValue:
    """空间级的小数据，存在 ``space.json``。每次修改同步写入。

    文件在别处改过时，写入前先读进来，只改这次的这一项；读不出来时把它改名留下，不覆盖。"""

    def __init__(self, path: Path):
        self.path = path
        self._data: Dict[str, Any] = {}
        self._stamp: Optional[_Stamp] = None
        self._loaded = self._load()

    def _load(self) -> bool:
        """读进内存；文件在、却读不出来时返回 False，内存里的保持不变。"""
        try:
            stamp = _Stamp.of(self.path.stat())
            raw = json.loads(self.path.read_text("utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("顶层不是对象")
        except FileNotFoundError:  # 忽略：还没写过
            self._stamp = None
            return True
        except (OSError, ValueError) as exc:
            log.error("KeyValue._load：%s 读不出来：%s", self.path, exc)
            return False
        self._data, self._stamp = raw, stamp
        return True

    def _catch_up(self) -> None:
        """写入之前：磁盘上的和上次读写时不一样，就以磁盘上的为底。"""
        try:
            now = _Stamp.of(self.path.stat())
        except FileNotFoundError:  # 忽略：第一次写，或者文件被删了，用内存里的重新写出
            return
        if self._stamp is not None and now.same_file(self._stamp):
            return
        self._loaded = self._load()
        if self._loaded:
            log.warning("KeyValue._catch_up：%s 在别处改过，已重新读入", self.path)
            return
        aside = self.path.with_name(f"{self.path.stem}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}{self.path.suffix}")
        os.replace(self.path, aside)
        self._loaded = True
        log.error("KeyValue._catch_up：%s 读不出来，原文件留在 %s", self.path, aside.name)

    def get(self, key: str, default: Any = None) -> Any:
        if not self._loaded:
            self._loaded = self._load()  # 打开时没读出来，可能只是暂时的
        value = self._data.get(key, default)
        return json.loads(json.dumps(value)) if value is not None else default

    def set(self, key: str, value: Any) -> None:
        self._catch_up()
        data = dict(self._data)
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        blob = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(blob) > MAX_KV_BYTES:
            raise ValueError("space.json 超过 1 MB")
        atomic_write(self.path, blob)
        self._data = data
        self._stamp = _Stamp.of(self.path.stat())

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

    def load(self) -> Dict[str, Tuple[Dict[str, Any], float]]:
        def run():
            rows = self._db().execute("SELECT id, meta, mtime FROM boards").fetchall()
            out = {}
            for board_id, text, mtime in rows:
                try:
                    out[board_id] = (json.loads(text), float(mtime))
                except ValueError as exc:
                    log.warning("_Index.load：索引里白板 %s 的元数据读不出来，从文件重建：%s", board_id, exc)
                    continue
            return out

        return self.call(run).result()

    def put(self, meta: Dict[str, Any], mtime: float) -> Future:
        text = json.dumps(meta, ensure_ascii=False)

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
        items = [(meta["id"], json.dumps(meta, ensure_ascii=False), mtime) for meta, mtime in rows]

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

    ``convert_copy(原 id, 元数据)`` 在别处改过的那份另存成新白板时调用（工作线程），返回补充
    之后的元数据，例如换成新 id 的图片层地址。

    打开时独占整个目录，别的进程占着时最多等 ``lock_wait`` 秒，仍然占着就抛
    :class:`dirlock.StorageBusyError`；:meth:`close` 或对象回收时放开。
    """

    def __init__(
        self,
        root: os.PathLike | str,
        convert_meta: Optional[ConvertMeta] = None,
        allow_src: Callable[[str], bool] = models.default_allow_src,
        convert_copy: Optional[ConvertCopy] = None,
        lock_wait: float = dirlock.LOCK_WAIT,
    ):
        self.root = Path(root).expanduser()
        self.boards_dir = self.root / "boards"
        self.boards_dir.mkdir(parents=True, exist_ok=True)
        self._lock = dirlock.acquire(self.root, lock_wait)
        weakref.finalize(self, self._lock.drop)
        self.convert_meta = convert_meta
        self.convert_copy = convert_copy
        self.allow_src = allow_src
        self.kv = KeyValue(self.root / "space.json")
        # 1.0.x 的 index.json，交给使用者迁移；使用者迁移完把它改名，在那之前每次打开都给出来
        self.legacy_index: Optional[Dict[str, Any]] = None
        self._metas: Dict[str, Dict[str, Any]] = {}
        self._mtimes: Dict[str, float] = {}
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
        self._files = threading.Lock()  # 比对和替换白板文件之间不能插进另一次写
        self._index = _Index(self.root / "index.sqlite")
        self._closed = False
        try:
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

    def _load_index(self) -> Dict[str, Tuple[Dict[str, Any], float]]:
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
        return {}

    def _open_index(self) -> None:
        self._read_legacy()
        rows = self._load_index()
        on_disk: Dict[str, os.stat_result] = {}
        for path in self.boards_dir.glob(f"*{BOARD_SUFFIX}"):
            if not models.is_board_id(path.stem):
                log.warning(
                    "FileStorage._open_index：%s 的文件名不是白板 id（可能是同步盘留的冲突副本），跳过", path.name
                )
                continue
            try:
                on_disk[path.stem] = path.stat()
            except OSError as exc:
                log.debug("FileStorage._open_index：%s 读不到修改时间（可能刚被删掉），跳过：%s", path.name, exc)
                continue

        stale = [board_id for board_id in rows if board_id not in on_disk]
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
                "FileStorage._open_index：%d 块白板的文件不在了，移出列表：%s", len(stale), "、".join(stale[:20])
            )
            self._index.delete(stale)
        if refreshed:
            self._index.put_many(refreshed)
            log.info("索引补齐 %d 块白板", len(refreshed))
        self._index.flush()

    def _read_meta(self, board_id: str) -> Optional[Tuple[Dict[str, Any], _Stamp, float]]:
        """只读元数据，返回 ``(元数据, 文件的样子, 修改时间)``；读不出来时返回 None。"""
        path = self._path(board_id)
        try:
            stat = path.stat()
            data = path.read_bytes()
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
        """启动时没读出来的，用到列表时在工作线程里重读，读出来的下次 :meth:`_settle` 换上。"""
        if not self._unread or self._closed or time.monotonic() - self._retried < RETRY_UNREAD:
            return
        self._retried = time.monotonic()
        waiting = list(self._unread)

        def run() -> None:
            for board_id in waiting:
                found = self._read_meta(board_id)
                if found is None:
                    continue
                meta, stamp, mtime = found
                with self._files:
                    if board_id not in self._unread:
                        continue  # 这期间已经由 read_file 读出来了
                    if board_id not in self._doubt:  # 已经以只读打开的，内存里仍是没读出来的那份
                        self._seen[board_id] = stamp
                    self._arrived.append((meta, mtime, False))

        self._index.call(run)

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
            elif meta["id"] not in self._metas:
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
        self._settle()
        return board_id in self._metas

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
        self._unread.discard(meta["id"])
        self._register(meta, mtime)

    def _register(self, meta: Dict[str, Any], mtime: Optional[float]) -> None:
        board_id = meta["id"]
        self._metas[board_id] = meta
        self._mtimes[board_id] = self._mtimes.get(board_id, 0.0) if mtime is None else mtime
        if not self._closed:
            self._index.put(meta, 0.0 if mtime is None else mtime)

    def drop(self, board_id: str) -> bool:
        self._settle()
        if self._metas.pop(board_id, None) is None:
            return False
        self._mtimes.pop(board_id, None)
        self._unread.discard(board_id)
        self._doubt.pop(board_id, None)
        if not self._closed:
            self._index.delete([board_id])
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
        payload = json.loads(zlib.decompress(data).decode("utf-8"))
        if not isinstance(payload, dict):
            raise BoardFileError("文件内容不是预期的结构")
        return payload

    def read_file(self, board_id: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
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
        known = self._metas.get(board_id)
        fallback = models.sanitize_meta(known or {"id": board_id}, self.allow_src)
        path = self._path(board_id)
        stamp: Optional[_Stamp] = None
        try:
            stat = path.stat()
            data = path.read_bytes()
            stamp = _Stamp.of(stat, data)
            payload = self._parse(data)
        except FileNotFoundError as exc:
            if known is None or not self._mtimes.get(board_id):
                return fallback, [], None
            log.error("白板 %s 的文件不在了：%s", board_id, exc)
            problem = {"reason": "missing", "detail": exc.strerror or ""}
        except OSError as exc:
            log.error("白板 %s 读取失败：%s", board_id, exc)
            problem = {"reason": "unreadable", "detail": str(exc)}
        except (ValueError, zlib.error) as exc:
            log.error("白板 %s 文件损坏：%s", board_id, exc)
            problem = {"reason": "corrupt", "detail": str(exc)}
        else:
            meta, strokes, problem = self._decode(board_id, payload)
            self._note_read(board_id, meta, stamp, stat.st_mtime, problem)
            return meta, strokes, problem
        self._note_read(board_id, fallback, stamp, None, problem)
        return fallback, [], problem

    def _note_read(
        self,
        board_id: str,
        meta: Dict[str, Any],
        stamp: Optional[_Stamp],
        mtime: Optional[float],
        problem: Optional[Dict[str, Any]],
    ) -> None:
        """记下读到的是哪一份。读全了的以后可以直接覆盖，没读全的要先另存。"""
        with self._files:
            before = self._seen.pop(board_id, None)
            if problem is None and stamp is not None:
                self._seen[board_id] = stamp
                self._doubt.pop(board_id, None)
            else:
                self._doubt[board_id] = _Doubt(meta, stamp, stand_in=mtime is None)
            if mtime is not None and stamp is not None and (before is None or not before.same_file(stamp)):
                self._arrived.append((meta, mtime, False))  # 索引里的是旧的，换成刚读到的

    def _decode(
        self, board_id: str, payload: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        problem: Optional[Dict[str, Any]] = None
        version = payload.get("v", 1)
        if not isinstance(version, int) or isinstance(version, bool) or version > FILE_VERSION:
            log.warning("白板 %s 由更新的版本写入（v=%r，本版 %d）", board_id, version, FILE_VERSION)
            problem = {"reason": "newer", "version": version}

        raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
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
        return meta, strokes, problem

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

    @staticmethod
    def encode(meta: Dict[str, Any], strokes: List[Dict[str, Any]]) -> bytes:
        payload = {
            "v": FILE_VERSION if models.has_text(strokes) else BASE_FILE_VERSION,
            "meta": meta,
            "strokes": [
                {
                    "id": s["id"],
                    "tool": s["tool"],
                    "color": s["color"],
                    "w": s["w"],
                    "n": s.get("n", i),
                    "dev": s.get("dev", ""),
                    "p": codec.encode_points_b64(s["p"]),
                    **({"cut": s["cut"]} if s.get("cut") else {}),
                    **({"m": s["m"]} if s.get("m") else {}),
                    **({key: s[key] for key in ("x", "fs", "b", "br", "aw") if key in s}),
                }
                for i, s in enumerate(strokes)
            ],
        }
        return zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 6)

    def write_file(
        self, meta: Dict[str, Any], strokes: List[Dict[str, Any]], skip: Optional[Callable[[], bool]] = None
    ) -> Optional[float]:
        """写白板文件，返回文件修改时间。``skip()`` 在写入前调用，返回 True 时放弃写入
        并返回 None（白板在编码期间被删除）。"""
        blob = self.encode(meta, strokes)
        if skip is not None and skip():
            return None
        return self._replace(meta["id"], blob)

    def _replace(self, board_id: str, blob: bytes, based_on: Optional[_Stamp] = None) -> float:
        """用 ``blob`` 换掉白板文件，返回修改时间。文件和上次读写时（``based_on`` 给出时：和它）
        不一样，就先把它另存一份。

        先把新内容整个写好、落盘，再比对和替换：比对到替换之间只隔一次系统调用。"""
        path = self._path(board_id)
        tmp = _write_temp(path, blob)
        try:
            with self._files:
                self._keep_outside_change(board_id, path, blob, based_on or self._seen.get(board_id))
                os.replace(tmp, path)
                stat = path.stat()
                self._seen[board_id] = _Stamp.of(stat, blob)
                self._doubt.pop(board_id, None)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return stat.st_mtime

    def _keep_outside_change(self, board_id: str, path: Path, blob: bytes, seen: Optional[_Stamp]) -> None:
        """要被换掉的文件不是我们上次读写的那份时，把它另存成一块新白板。存不下来就抛 OSError，
        这次不写。"""
        try:
            stat = path.stat()
        except FileNotFoundError:
            if seen is not None:
                log.warning("FileStorage._keep_outside_change：白板 %s 的文件不见了，重新写出", board_id)
            return
        if seen is not None and seen.same_file(_Stamp.of(stat)):
            return
        try:
            data: Optional[bytes] = path.read_bytes()
        except OSError as exc:
            log.error("FileStorage._keep_outside_change：白板 %s 现在的文件读不出来，原样留下：%s", board_id, exc)
            data = None
        if data is not None and (data == blob or (seen is not None and seen.digest == _digest(data))):
            return  # 只是时间变了，内容还是那一份
        copy = self._save_outside(board_id, path, data, stat.st_mtime)
        # 换不成的话下一轮还会再来，那时不用再存一份
        self._seen[board_id] = _Stamp.of(stat, data)
        log.warning("白板 %s 的文件在别处改过，那一份另存为 %s（%s）", board_id, copy["id"], copy["name"])

    def _save_outside(self, board_id: str, path: Path, data: Optional[bytes], mtime: float) -> Dict[str, Any]:
        new_id = models.new_id()
        target = self._path(new_id)
        known = self._metas.get(board_id) or {}
        payload: Optional[Dict[str, Any]] = None
        if data is not None:
            try:
                payload = self._parse(data)
            except (ValueError, zlib.error) as exc:
                log.warning("FileStorage._save_outside：白板 %s 在别处改过的那份读不全，原样留下：%s", board_id, exc)
        if payload is None:
            name = outside_name(known.get("name", ""), mtime)
            meta = models.sanitize_meta({**known, "id": new_id, "name": name}, self.allow_src)
            try:
                os.link(path, target)  # 不用读内容也能留下来
            except OSError as exc:
                log.debug("FileStorage._save_outside：%s 建不了硬链接，改用复制：%s", path, exc)
                shutil.copy2(path, target)
        else:
            raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
            name = raw_meta["name"] if isinstance(raw_meta.get("name"), str) else known.get("name", "")
            raw_meta = {**raw_meta, "name": outside_name(name, mtime)}
            meta = self._adopt(payload, raw_meta, new_id, board_id)
            atomic_write(target, zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 6))
        stat = target.stat()
        self._seen[new_id] = _Stamp.of(stat)
        self._arrived.append((meta, stat.st_mtime, True))
        return meta

    def _adopt(
        self, payload: Dict[str, Any], raw_meta: Dict[str, Any], board_id: str, source_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """把一份白板文件的内容改成 id 为 ``board_id`` 的白板：``payload`` 原地改好，返回元数据。

        更新版本写的文件，元数据里不认识的字段原样保留。``source_id`` 给出时是另存，调用
        ``convert_copy``，它改了的几项更新版本的文件也照改（图片层地址要换成新的 id）。"""
        version = payload.get("v", 1)
        meta = self._clean_meta({**raw_meta, "id": board_id}, version)
        newer = not isinstance(version, int) or version > FILE_VERSION
        changed: Dict[str, Any] = {}
        if source_id is not None and self.convert_copy is not None:
            before = json.loads(json.dumps(meta))
            try:
                meta = models.sanitize_meta({**self.convert_copy(source_id, meta), "id": board_id}, self.allow_src)
                changed = {key: value for key, value in meta.items() if value != before.get(key)}
            except Exception:  # noqa: BLE001 - 钩子出错不能挡住保存
                meta = before
                log.exception("convert_copy 出错：%s", source_id)
        payload["meta"] = {**raw_meta, **changed, "id": board_id} if newer else meta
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
            stat = path.stat()
            data = path.read_bytes()
        except FileNotFoundError:
            log.warning("FileStorage.rewrite_meta：白板 %s 的文件不在，元数据没有写进去", board_id)
            return None
        payload = self._parse(data)
        seen, doubt = self._seen.get(board_id), self._doubt.get(board_id)
        expected = doubt.stamp if doubt is not None else seen
        stamp = _Stamp.of(stat, data)
        rebased = (doubt is not None and doubt.stand_in) or expected is None or not expected.same_file(stamp)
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
        blob = zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 6)
        mtime = self._replace(board_id, blob, based_on=stamp)
        if doubt is not None:
            # 笔画还是没读全的那些：之后整块写它仍然要先另存
            with self._files:
                self._doubt[board_id] = _Doubt(doubt.meta, self._seen.pop(board_id), stand_in=rebased)
        if rebased:
            self._rebased[board_id] = (mtime, meta)
        return mtime

    def delete_file(self, board_id: str) -> None:
        self._path(board_id).unlink(missing_ok=True)
        with self._files:
            self._seen.pop(board_id, None)
            self._doubt.pop(board_id, None)

    def backup_file(self, board_id: str) -> Optional[Path]:
        """把白板文件原样复制到 ``backups/locked/``，返回副本路径；没有文件时返回 None。

        解锁一块读不全的白板之前调用：之后的存盘会用读得出来的内容覆盖原件。
        """
        path = self._path(board_id)
        if not path.exists():
            return None
        target_dir = self.root / "backups" / "locked"
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"{path.stem}-{stamp}{BOARD_SUFFIX}"
        counter = 1
        while target.exists():
            target = target_dir / f"{path.stem}-{stamp}-{counter}{BOARD_SUFFIX}"
            counter += 1
        shutil.copy2(path, target)
        doubt = self._doubt.get(board_id)
        if doubt is not None and doubt.stamp is not None:
            stamp = _Stamp.of(target.stat(), target.read_bytes())
            if stamp.digest == doubt.stamp.digest:
                # 备份的就是当时没读全的那份，可以换掉了；这期间变了的话，写的时候会另存一份
                with self._files:
                    self._seen[board_id] = doubt.stamp
        return target

    def owns(self, path: Path) -> Optional[str]:
        """``path`` 是本存储目录里某块白板自己的文件时返回它的 id，否则返回 None。"""
        try:
            if path.resolve().parent != self.boards_dir.resolve() or path.suffix != BOARD_SUFFIX:
                return None
        except OSError as exc:
            log.debug("FileStorage.owns：%s 解析不了路径，当作不是本存储的文件：%s", path, exc)
            return None
        return path.stem if path.stem in self._metas else None

    def copy_in(self, path: Path, board_id: str) -> Tuple[Dict[str, Any], float, Dict[str, Any], str]:
        """把存储目录之外的一个 ``.wbz`` 复制成 id 为 ``board_id`` 的白板文件（工作线程）。

        文件内容原样保留，只换 id，所以读不全或由更新版本写入的文件导入后同样以只读
        白板打开。返回 ``(meta, mtime, 原文件的元数据, 原 id)``；登记由调用方完成。
        """
        try:
            payload = self._parse(path.read_bytes())
        except OSError as exc:
            raise BoardFileError(f"文件打不开：{exc}") from exc
        except (ValueError, zlib.error) as exc:
            raise BoardFileError("文件已损坏，读不出来") from exc
        raw_meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
        old_id = raw_meta.get("id") if isinstance(raw_meta.get("id"), str) else path.stem
        meta = self._adopt(payload, raw_meta, board_id)
        blob = zlib.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 6)
        return meta, self._replace(board_id, blob), raw_meta, old_id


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
