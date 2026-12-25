"""换版本之前备份白板。

新版本第一次启动时（以及降级回旧版本时），在它碰任何白板文件之前，先把 ``boards/``、
索引（1.0.x 的 ``index.json``，1.1 的 ``index.sqlite``）、``space.json``、各应用空间
``spaces/`` 和文档板的原件 ``docs/`` 备份一份到 ``backups/upgrade/``。新版本里要是有没发现的
问题把白板写坏了，还能从这里找回来，怎么恢复写在 docs/format.zh-CN.md 的「备份」。

1.0.x 的存储目录第一次由 1.1 打开时要转换格式（docs/design/inksync-redesign.zh-CN.md 4.6 节），
这时白板没有全部备份好就不启动（:class:`BackupError`），不做任何转换。

**已经做好的备份不再动**：不搬、不改、不覆盖里面的文件，只会整份淘汰。

**少占磁盘、少花时间。** 同样的文件磁盘上只存一次：

* 和上一份备份里一样（大小和修改时间都没变）的白板和原件，用硬链接指向那一份；
* 其余的先试 APFS 的克隆：立刻完成，内容改动之前不占空间，改了也互不影响；
* 不能克隆时，原件硬链接到正在用的那份（程序从不改写它们），白板真的复制一遍；
* 磁盘连硬链接都没有（exFAT、有些网络盘）时，白板每份都是完整的一遍，所以少留几份；原件放进
  几份备份共用的 ``backups/originals/``，每份备份里的 ``originals.json`` 写着用到哪些。
  共用文件夹里的文件写好就不再改，内容不同的另存一份，留下的备份都用不到时才删。

**备份里有什么由它自己说清楚。** 有 ``docs/`` 或 ``originals.json`` 就是带了当时的全部原件，两样都没有
就是没带。个别文件读不出来时备份其余的，缺的列在 ``missing.json`` 里。

**不靠锁。** 有的磁盘不支持锁，两个进程可能同时备份同一个目录：各写各的临时文件夹，改成正式的
名字之前核对文件都在；别人的临时文件夹，只有确定没人在写才清（:func:`_abandoned`）。

**留哪些**按时间算，见 :func:`to_keep`。
"""

from __future__ import annotations

import ctypes
import errno
import itertools
import json
import logging
import math
import os
import re
import shutil
import socket
import stat
import sys
import time
import unicodedata
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Set, Tuple, Union

from .config import Config
from .startup import StartupError

log = logging.getLogger(__name__)

# 留几份：最近的几份，加上最近几个有备份的日子、有备份的星期里最早的一份
RECENT, DAYS, WEEKS = 5, 7, 8
# 磁盘不能共用同样的文件时每份都是完整的一遍，少留些
RECENT_FULL, DAYS_FULL, WEEKS_FULL = 5, 0, 3
KEPT_FULL = RECENT_FULL + DAYS_FULL + WEEKS_FULL
# 复制之后磁盘至少还要剩这么多：备份白板时只留一点，够转换格式和接着写；原件不急，多留些给白板
MARGIN, RESERVE = 20 * 1024 * 1024, 200 * 1024 * 1024
# 告诉用户要多少空间时多说这么多：腾出来到下次打开之间，日志、索引这些还会占掉一点
SPARE = 5 * 1024 * 1024
# 复制时每这么多字节问一次要不要停下，每这么多字节真正写进磁盘一次（不攒到最后，否则停不下来）
BLOCK, FLUSH = 4 << 20, 64 << 20
# 一个文件最少占的地方超过这么多就不信：真的大盘最多 256 KB，有的网盘不管文件多小都报 1 MB
MAX_CLUSTER = 256 * 1024
# 删掉一份旧备份后，等磁盘报出腾出来的空间最多这么多秒：有的磁盘和网盘报得慢
SETTLE = 2.0
# 除 boards/ 以外要备份的文件
FILES = ("index.json", "index.sqlite", "index.sqlite-wal", "space.json")
# 正在写的和正在删的备份：以它们开头的都不是可用的备份
PARTIAL, DELETING = ".partial-", ".deleting-"
# 写在临时文件夹里：谁在写
WRITER = ".writer.json"
# 临时文件夹这么久没有动静，就算写它的进程看上去还在，也当作没人在写了（秒）
ABANDONED_AFTER = 24 * 3600
# 备份里的清单：用到共用文件夹里的哪些原件；哪些文件没能备份
ORIGINALS, MISSING = "originals.json", "missing.json"
# 存储目录里记着上次用哪个版本打开它
OPENED_BY = ".last-version"
# 磁盘（或者配额）满了
NO_SPACE = (errno.ENOSPC, errno.EDQUOT)
# 有些磁盘记的修改时间不精确（exFAT 是 10 毫秒），从别的磁盘复制来的原件差这么多纳秒以内算没变
MTIME_SLACK = 20_000_000

# 这个进程正在写的临时文件夹
_writing: Set[Path] = set()


class BackupError(StartupError):
    """转换格式之前的备份没做成：不能启动。"""


class BackupCancelled(RuntimeError):
    """备份途中、服务端启动途中应用要退出。"""


class _Unreadable(OSError):
    """不能缺的文件读不出来，``filename`` 是哪个。"""


class _CannotWrite(OSError):
    """备份自己写不进去，不是原来的文件有问题。"""


class _NoRoom(_CannotWrite):
    """磁盘放不下。``needed`` 是下次打开之前要有多少可用空间（字节），腾到这么多一定够。"""

    def __init__(self, needed: int, path: Path):
        super().__init__(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        self.needed = needed


def needs_conversion(data_dir: Path) -> bool:
    """1.0.x 的存储目录：有 index.json，还没有 1.1 的 index.sqlite。"""
    return (data_dir / "index.json").exists() and not (data_dir / "index.sqlite").exists()


def backup_if_upgraded(
    config: Config,
    version: str,
    tell: Callable[[str], None] = lambda text: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Optional[Path]:
    """这个存储目录上次不是由这个版本打开的就备份一次，返回备份目录；不需要备份时返回 None。

    备份失败时不记下新版本号，下次启动再试；存储目录还需要从 1.0.x 转换时抛
    :class:`BackupError`，调用方不能继续启动。其余情况记日志，并用 ``tell`` 告诉用户一句。
    ``cancelled`` 复制途中不断地问，返回 True 就停下并抛 :class:`BackupCancelled`。
    """
    data_dir = config.data_dir
    convert = needs_conversion(data_dir)
    previous = _previous_version(config, version)
    if previous is None and not convert:
        if opened_by(data_dir) != version:  # 只在配置里记过，或者另一台电脑用别的版本打开过
            _remember_version(config, version)
        return None
    boards = data_dir / "boards"
    target: Optional[Path] = None
    if boards.is_dir() and any(boards.iterdir()):
        started = time.monotonic()
        try:
            target = _copy(data_dir, previous or "unknown", version, tell, cancelled, complete=convert)
        except OSError as exc:
            log.error("换版本前备份白板失败：%s", exc)
            if convert:
                # 显示在启动失败的窗口里（docs/ui-text.md），原因已经记在上面的日志里
                raise _cannot_convert(exc) from exc
            tell(_not_backed_up("白板", exc))
            return None
        log.info(
            "版本 %s → %s，白板已备份到 %s（%.1f 秒）",
            previous or "未知",
            version,
            target,
            time.monotonic() - started,
        )
    _remember_version(config, version)
    return target


def _not_backed_up(what: str, exc: OSError) -> str:
    """要告诉用户的话，一行一句。"""
    text = f"因{'磁盘空间不足' if exc.errno in NO_SPACE else '文件读写出错'}没有备份{what}"
    return f"{text}\n需要 {_size(exc.needed)} 可用空间" if isinstance(exc, _NoRoom) else text


def _cannot_convert(exc: OSError) -> BackupError:
    if isinstance(exc, _Unreadable):
        file = f"升级前无法备份以下文件\n{os.fsencode(exc.filename).decode('utf-8', 'replace')}"
        return BackupError(f"{file}\n修好或移走它后重新打开白板", file)
    failed = "升级前无法备份白板"
    if isinstance(exc, _NoRoom):
        space = f"所在的磁盘需要 {_size(exc.needed)} 可用空间"
        return BackupError(f"{failed}\n存储目录{space}", f"这个目录{space}")
    if exc.errno in NO_SPACE:
        return BackupError(f"{failed}\n请检查存储目录所在磁盘的空间后重新打开", failed)
    return BackupError(f"{failed}\n请检查存储目录所在的磁盘后重新打开", failed)


def _size(count: int) -> str:
    """和访达一样按 1000 进位；往上取，照着腾出来一定够。"""
    if count > 999_000_000:
        return f"{math.ceil(count / 1e8) / 10:.1f} GB"
    return f"{math.ceil(count / 1e6)} MB"


# ------------------------------------------------------------------ 上次的版本


def opened_by(data_dir: Path) -> Optional[str]:
    """存储目录里记着的版本；没有记过返回 None，读不出来是空串。"""
    path = data_dir / OPENED_BY
    try:
        return path.read_text("utf-8").strip()
    except FileNotFoundError:  # 忽略：1.3.1 以前没有这个文件，新的目录也没有
        return None
    except (OSError, ValueError) as exc:
        log.warning("backup.opened_by：%s 读不出来，当作不知道：%s", path, exc)
        return ""


def _previous_version(config: Config, version: str) -> Optional[str]:
    """上次打开这个存储目录的版本，不知道时是空串；就是 ``version`` 时返回 None。

    记在存储目录里：配置里的 ``last_version`` 整个应用只有一个，先打开过别的目录就不准了。
    以前的版本只写配置里的那个，所以它管的是配置里存的目录时也要看：从旧版本升上来、
    中间退回过旧版本，都靠它认出来。

    同步盘上的目录可能由几台电脑用不同的版本轮流打开，每次都备份会把以前的挤掉：这台电脑没换过版本、
    又已经有一份为这个版本做的备份时，不再做。这台电脑真的换了版本，配置里的就不一样，照常备份。
    """
    recorded = opened_by(config.data_dir)
    if config.uses_saved_data_dir and config.last_version == version and _backed_up_for(config.data_dir, version):
        return None
    known = [] if recorded is None else [recorded]
    if config.uses_saved_data_dir and (config.last_version or not known):
        known.append(config.last_version)
    if not known:
        return ""
    return next((seen for seen in known if seen != version), None)


def _backed_up_for(data_dir: Path, version: str) -> bool:
    """已经有一份换到 ``version`` 时做的备份。"""
    made = re.compile(rf"_to_{re.escape(_safe(version))}(-\d+)?$")
    try:
        names = os.listdir(data_dir / "backups" / "upgrade")
    except FileNotFoundError:  # 忽略：还没有备份过
        return False
    except OSError as exc:
        log.warning("backup._backed_up_for：列不出以前的备份，当作没有：%s", exc)
        return False
    return any(_stamp(name) and made.search(name) for name in names)


def _remember_version(config: Config, version: str) -> None:
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        (config.data_dir / OPENED_BY).write_text(version + "\n", "utf-8")
    except OSError as exc:
        log.warning("backup._remember_version：没能记下这次的版本，下次启动会再备份一次：%s", exc)
    if config.uses_saved_data_dir:
        config.last_version = version
        config.save()


# ------------------------------------------------------------------ 复制


def _copy(
    data_dir: Path,
    previous: str,
    version: str,
    tell: Callable[[str], None] = lambda text: None,
    cancelled: Callable[[], bool] = lambda: False,
    complete: bool = False,
) -> Path:
    """做一份备份，再淘汰旧的。``complete`` 是白板一块都不能缺，否则抛 ``OSError``。"""
    root = data_dir / "backups" / "upgrade"
    # 目录名开头是时间，按名字排序就是按时间排序（清理旧备份靠这一点），
    # 所以精确到纳秒：同一秒里的几份也分得出先后
    now = time.time_ns()
    stamp = f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now / 1e9))}.{now % 10**9:09d}"
    name = f"{stamp}_{_safe(previous)}_to_{_safe(version)}"
    target = root / name
    counter = 1
    while target.exists():
        target = root / f"{name}-{counter}"
        counter += 1
    root.mkdir(parents=True, exist_ok=True)
    _clear_leftovers(root)
    tmp = root / f"{PARTIAL}{target.name}"
    tmp.mkdir()
    _writing.add(tmp)
    copy: Optional[_Copy] = None
    try:
        _note_writer(tmp)
        copy = _Copy(data_dir, tmp, target.name, cancelled)
        copy.boards(complete)
        told = copy.originals()
        copy.finish()
        # 整份复制完才改成正式的名字，半截的备份不会被当成可用的
        tmp.rename(target)
    except BaseException:
        _remove(tmp)
        if copy is not None:
            copy.take_back()
        raise
    finally:
        _writing.discard(tmp)
    if copy.lost_boards:
        tell(f"有 {copy.lost_boards} 块白板没有备份")
    elif (copy.missing or copy.special) and not told:
        told = f"有 {len(copy.missing) + copy.special} 个文件没有备份"
    if told:
        tell(told)
    _tidy(data_dir, root, target.name, copy.shares)
    return target


class _Copy:
    """正在做的一份备份，写在临时文件夹 ``tmp`` 里。"""

    def __init__(self, data_dir: Path, tmp: Path, name: str, cancelled: Callable[[], bool]):
        self.data_dir = data_dir
        self.tmp = tmp
        self.name = name
        self.cancelled = cancelled
        self.links, self.clones = _abilities(tmp)
        self.shares = self.links or self.clones
        self.earlier = _dated(tmp.parent)[::-1]
        self.placed: Dict[Path, int] = {}  # 放好的文件和大小，改名之前核对
        self.missing: List[str] = []  # 读不出来的文件
        self.lost_boards = 0
        self.special = 0  # 跳过了几个不是普通文件的
        self._folders = {tmp}
        self._cluster = _cluster(tmp)
        self._device = tmp.stat().st_dev
        self._made_room = False
        self._urgent = True  # 正在备份白板：放不下时可以多淘汰几份旧备份
        self._leave = MARGIN  # 复制之后磁盘还要剩多少
        self._needed = 0  # 没做成的话，下次这一批（白板或者原件）做得成要有多少可用空间
        self._full_size = 0  # 全部白板都写一遍占多少
        self._used: Dict[str, str] = {}  # docs/ 里的名字 → 共用文件夹里的名字
        self._added: List[Path] = []  # 这次放进共用文件夹的

    # -------------------------------------------------------------- 白板

    def boards(self, complete: bool) -> None:
        last = self.earlier[0] if self.earlier else None
        sources = self._regular(path for path in (self.data_dir / name for name in FILES) if os.path.lexists(path))
        for folder in ("boards", "spaces"):
            sources += self._regular(_files(self.data_dir / folder))
        failed: Optional[OSError] = None

        def earlier(source: Path) -> Optional[Path]:
            # 索引由 SQLite 原地改写，只有整个替换的白板文件能和上一份备份共用
            return last / source.relative_to(self.data_dir) if last is not None and source.suffix == ".wbz" else None

        self._full_size = self._on_disk(sources)
        self._expect([source for source in sources if not self._is_free(source, earlier(source))])
        for source in sources:
            relative = source.relative_to(self.data_dir)
            shared = earlier(source)
            try:
                self._place(source, self.tmp / relative, shared)
            except OSError as exc:
                if self._give_up(source, exc, complete):
                    self.lost_boards += source.suffix == ".wbz"
                    failed = exc
        if failed is not None and not any(path.suffix == ".wbz" for path in self.placed):
            raise failed  # 一块都没备份下来，不算备份

    def _regular(self, paths: Iterable[Path]) -> List[Path]:
        """去掉管道、套接字、设备：它们里面没有内容，打开还会一直等下去。"""
        found = []
        for path in paths:
            if _is_special(path):
                log.warning("backup：%s 不是普通文件，不备份", path)
                self.special += 1
            else:
                found.append(path)
        return found

    def _give_up(self, source: Path, exc: OSError, complete: bool = False) -> bool:
        """``source`` 没能备份：只有它自己读不出来时才接着备份其余的，返回算不算缺了一个。"""
        if not self.tmp.is_dir() or exc.errno in NO_SPACE:
            raise exc
        if not os.path.lexists(source):
            log.info("backup：%s 在备份途中被删掉了", source)
            return False
        if isinstance(exc, _CannotWrite):
            log.error("backup：%s 没能备份，备份写不进去：%s", source, exc)
            if complete:
                raise exc  # 不能怪到好好的原文件上
        else:
            log.error("backup：%s 没能备份，它读不出来：%s", source, exc)
        if complete:
            raise _Unreadable(exc.errno, exc.strerror, str(source)) from exc
        self.missing.append(source.relative_to(self.data_dir).as_posix())
        return True

    # -------------------------------------------------------------- 原件

    def originals(self) -> str:
        """备份 ``docs/``。返回要告诉用户的话；没带原件时备份里没有 ``docs/`` 也没有清单。"""
        folder = self.data_dir / "docs"
        if not os.path.lexists(folder):
            log.info("backup：没有 %s，这份备份不带原件", folder)
            return ""
        lost = len(self.missing)
        self._needed = 0
        self._urgent = False
        # 白板比原件要紧：磁盘上每份备份都是完整的一遍时，给以后要攒到的那几份白板都留出地方
        coming = max(1, KEPT_FULL - len(_dated(self.tmp.parent)) - 1)
        self._leave = RESERVE + (0 if self.shares else coming * self._full_size)
        # 下次先备份白板，才轮到原件。上面留的地方里有下次的那一份，除非已经攒够了、只留了一份
        again = 0 if self.clones or (not self.shares and coming > 1) else self._full_size
        try:
            # docs/staging/ 是还没建成板的，不备份
            sources = self._regular(path for path in _files(folder) if path.parent == folder)
            os.listdir(folder)  # 指向没接上的磁盘时要报错，不能当成没有原件
            if self.shares:
                self._own_originals(sources, again)
            else:
                self._shared_originals(sources, again)
        except OSError as exc:
            if not self.tmp.is_dir():
                raise
            # 白板本身已经备份好了：原件放不下就不带，不留半套
            log.error("backup：文档板的原件没能备份，这份备份只有白板：%s", exc)
            for path in [path for path in self.placed if self.tmp / "docs" in path.parents]:
                del self.placed[path]
            _remove(self.tmp / "docs")
            (self.tmp / ORIGINALS).unlink(missing_ok=True)
            if (self.tmp / "docs").exists():
                raise
            self.take_back()
            del self.missing[lost:]
            return _not_backed_up(" PDF 原件", exc)
        lost = len(self.missing) - lost
        return f"有 {lost} 份 PDF 原件没有备份" if lost else ""

    def _own_originals(self, sources: List[Path], again: int) -> None:
        last = next((path for path in self.earlier if os.path.isdir(path / "docs")), None)
        self._folder(self.tmp / "docs")

        def earlier(source: Path) -> Optional[Path]:
            return last / "docs" / source.name if last is not None else None

        self._expect([source for source in sources if not self._is_free(source, earlier(source), True)], again)

        def put(source: Path) -> None:
            self._place(source, self.tmp / "docs" / source.name, earlier(source), original=True)

        self._each_original(sources, put)

    def _shared_originals(self, sources: List[Path], again: int) -> None:
        """没有硬链接的磁盘：原件放进共用的文件夹，备份里只写清单。"""
        pool = _pool(self.tmp.parent)
        with _into_backup(pool):
            pool.mkdir(exist_ok=True)
        # 先算放不放得下：不要复制了几 GB 才发现，又全部删掉
        self._expect([source for source in sources if not _stored(pool, source)], again)

        def put(source: Path) -> None:
            self._used[source.name] = self._share(source, pool)

        self._each_original(sources, put)
        for name in self._used.values():
            self.placed[pool / name] = (pool / name).stat().st_size
        _write_json(self.tmp / ORIGINALS, self._used)

    def _each_original(self, sources: List[Path], put: Callable[[Path], None]) -> None:
        failed: Optional[OSError] = None
        done = 0
        for source in sources:
            try:
                put(source)
                done += 1
            except OSError as exc:
                if self._give_up(source, exc):
                    failed = exc
        if failed is not None and not done:
            raise failed  # 一份都读不出来：算没带原件，不能当成「当时没有原件」

    def _share(self, source: Path, pool: Path) -> str:
        """``source`` 在共用文件夹里的名字；还没有内容一样的就放一份进去，不碰原有的。"""
        incoming = self.tmp / f".incoming-{source.name}"
        for name in _names(source):
            while True:
                if os.path.lexists(pool / name):
                    if not self._same_content(pool / name, source):
                        break  # 换下一个名字
                    _remove_file(incoming)
                    return name
                if incoming.exists():
                    with _into_backup(pool / name):
                        incoming.rename(pool / name)
                    self._added.append(pool / name)
                    return name
                # 先在自己的临时文件夹里写完整。写的时候别的进程可能放好了同样的，回头再看一遍
                self._place(source, incoming, None)
                del self.placed[incoming]
        raise AssertionError("名字用不完")

    def take_back(self) -> None:
        """原件没有备份成：这次放进共用文件夹的拿出来，别占着磁盘，让下次连白板都放不下。"""
        root = self.tmp.parent
        added, self._added, self._used = self._added, [], {}
        if not added:
            return
        if _others_writing(root, self.tmp):
            log.info("backup.take_back：别的进程也在备份，可能要用刚放进去的原件，下次再清")
            return
        used = _listed_originals(root) or set()
        for path in added:
            if _key(path.name) not in used:
                _remove_file(path)

    def _same_content(self, copy: Path, source: Path) -> bool:
        new = source.stat()
        try:
            old = copy.stat()
            mine = open(copy, "rb")  # noqa: SIM115 - 下面的 with 关掉它
        except OSError as exc:
            log.warning("backup._same_content：%s 读不出来，另存一份：%s", copy, exc)
            return False
        with mine:
            if old.st_size != new.st_size:
                return False
            if abs(old.st_mtime_ns - new.st_mtime_ns) <= MTIME_SLACK:
                return True
            # 只是修改时间变了（同步盘重新下载、复制时没有保留）：比内容，不要又存一份
            with open(source, "rb") as theirs:
                while True:
                    self._check()
                    try:
                        block = mine.read(1 << 20)
                    except OSError as exc:
                        log.warning("backup._same_content：%s 读不出来，另存一份：%s", copy, exc)
                        return False
                    if block != theirs.read(1 << 20):
                        return False
                    if not block:
                        return True

    # -------------------------------------------------------------- 放一个文件

    def _check(self) -> None:
        if self.cancelled():
            raise BackupCancelled("备份途中要退出")

    def _folder(self, folder: Path) -> None:
        """在 ``tmp`` 里建文件夹，每个只建一次：备份途中被别人删掉了就让后面的写入失败，不建回来接着写。"""
        if folder not in self._folders:
            self._folder(folder.parent)
            folder.mkdir()
            self._folders.add(folder)

    def _place(self, source: Path, target: Path, shared: Optional[Path], original: bool = False) -> None:
        """把 ``source`` 放进备份，怎么省怎么来（见模块说明）。"""
        self._check()
        with _into_backup(target):
            self._folder(target.parent)
        if shared is not None and _same(shared, source) and _link(shared, target):
            pass
        elif not _clone(source, target) and not (original and _link(source.resolve(), target)):
            self._write(source, target)
        with _into_backup(target):
            self.placed[target] = target.stat().st_size

    def _is_free(self, source: Path, shared: Optional[Path], original: bool = False) -> bool:
        """:meth:`_place` 不用真的写一遍 ``source``。读不出来的不算，轮到它时再处理。"""
        if self.links and _unchanged(shared, source):
            return True
        if not (self.clones or (original and self.links)):
            return False
        try:
            return source.stat().st_dev == self._device
        except OSError as exc:
            log.debug("backup._is_free：%s 读不出来，轮到它时再处理：%s", source, exc)
            return False

    def _write(self, source: Path, target: Path) -> None:
        info = source.stat()
        # 整批放得下已经算过了，这里防的是别的程序同时在写。文件夹也占一点，所以比那时松一些
        self._make_room(_rounded(info.st_size, self._cluster) + self._leave - MARGIN // 2)
        try:
            _copy_file(source, target, self._check)
            with _into_backup(target):
                os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
        except OSError:
            _remove_file(target)
            raise

    # -------------------------------------------------------------- 磁盘空间

    def _on_disk(self, sources: List[Path]) -> int:
        """写一遍这些文件一共占多少：每个文件按簇取整，再加上文件夹、清单自己占的。"""
        if not sources:
            return 0
        folders = {source.parent for source in sources}
        return (
            sum(_rounded(_length(source), self._cluster) for source in sources)
            + 2 * (len(folders) + 4) * self._cluster
            + 256 * len(sources)
        )

    def _expect(self, sources: List[Path], again: int = 0) -> None:
        """要写这一批文件：先看放不放得下。``again`` 是下次轮到这一批之前要先写掉的，只用来告诉用户要多少。"""
        if sources:
            needed = self._on_disk(sources) + self._leave
            self._needed = needed + again + SPARE
            self._make_room(needed)

    def _fits(self, needed: int) -> bool:
        with _into_backup(self.tmp):
            return shutil.disk_usage(self.tmp.parent).free >= needed

    def _make_room(self, needed: int) -> None:
        """保证磁盘还剩 ``needed`` 字节：不够时先清掉该淘汰的旧备份，备份白板时再多淘汰几份，
        还不够就抛 :class:`_NoRoom`。"""
        if self._fits(needed):
            return
        if not self._made_room:
            self._made_room = True
            log.warning("backup：磁盘快满了，先清掉该淘汰的旧备份")
            _tidy(self.data_dir, self.tmp.parent, self.name, self.shares, self.tmp, self._used.values())
        if self._urgent and not self._fits(needed):
            try:
                self._evict(needed)
            except BackupCancelled:
                raise
            except Exception:  # noqa: BLE001 - 清不成时按放不下处理
                log.exception("backup._make_room：没能多淘汰几份旧备份")
        if not self._fits(needed):
            raise _NoRoom(max(needed + SPARE, self._needed), self.tmp)

    def _evict(self, needed: int) -> None:
        """白板放不下：从最旧的起再淘汰几份备份，放得下就停。全淘汰了也放不下时一份都不动。

        删了却没有腾出地方（被本地快照占着、进了网盘的回收站）就停手，不能一直删下去。删不掉的
        （在访达里锁定了）跳过，删下一份。
        :func:`_precious` 说的那几份始终留着：新的可能写不成，它们里面也可能有坏的。"""
        root = self.tmp.parent
        folders = _dated(root)
        keep = _precious(folders)
        if self.links:
            keep.update(path.name for path in self.earlier[:1])  # 没变的白板正要和它共用
        spare = [path for path in folders if path.name not in keep]
        stuck = True  # 又少了一份能删的，要重新算够不够
        while spare:
            if stuck and not self._fits(needed - _freed_by(root, spare, self._cluster)):
                log.warning("backup._evict：再淘汰 %d 份旧备份也放不下新的，不动它们", len(spare))
                return
            path = spare.pop(0)
            log.warning("backup._evict：磁盘放不下新的备份，多淘汰一份旧的：%s", path.name)
            free, gain = shutil.disk_usage(root).free, _freed_by(root, [path], self._cluster)
            stuck = not _retire(path)
            if stuck:
                continue
            _clear_leftovers(root)
            _drop_unused_originals(self.data_dir, root, self.shares, self.tmp, self._used.values())
            deadline = time.monotonic() + SETTLE
            while gain and not self._fits(min(needed, free + gain // 2)):
                self._check()
                if time.monotonic() > deadline:
                    log.warning("backup._evict：删了 %s，磁盘却没有多出地方，不再删了", path.name)
                    return
                time.sleep(0.05)
            if self._fits(needed):
                return

    def finish(self) -> None:
        """核对放好的文件都在，写下缺哪些。"""
        for path, size in self.placed.items():
            if path.stat().st_size != size:
                raise OSError(errno.EIO, "备份途中文件被改动", str(path))
        if self.missing:
            _write_json(self.tmp / MISSING, self.missing)
        (self.tmp / WRITER).unlink()


def _files(folder: Path) -> Iterator[Path]:
    """``folder`` 下面的全部文件。写到一半的临时文件（``.tmp-``）、SQLite 的共享内存、macOS 在
    exFAT 上放扩展属性的 ``._`` 文件不算。"""
    if not folder.is_dir():
        return
    for parent, _folders, names in os.walk(folder, onerror=_raise, followlinks=True):
        for name in sorted(names):
            if not name.startswith((".tmp-", "._")) and name != ".DS_Store" and not name.endswith("-shm"):
                yield Path(parent) / name


def _raise(exc: OSError) -> None:
    raise exc


def _is_special(path: Path) -> bool:
    try:
        mode = path.stat().st_mode
    except OSError as exc:
        log.debug("backup._is_special：%s 读不出来，轮到它时再处理：%s", path, exc)
        return False
    return not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))


@contextmanager
def _into_backup(target: Path) -> Iterator[None]:
    """里面只动备份，不碰原来的文件：出错时抛 :class:`_CannotWrite`。"""
    try:
        yield
    except _CannotWrite:
        raise
    except OSError as exc:
        raise _CannotWrite(exc.errno, exc.strerror, str(target)) from exc


def _rounded(size: int, cluster: int) -> int:
    return math.ceil(size / cluster) * cluster


def _length(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError as exc:
        log.debug("backup._length：%s 读不出来，轮到它时再处理：%s", path, exc)
        return 0


def _copy_file(source: Path, target: Path, check: Callable[[], None]) -> None:
    """复制内容，每一块之前调用 ``check``（要停下时它抛异常）。返回时内容真的在磁盘上：
    不然断电之后名字是完整的，内容却是空的。"""
    with open(source, "rb") as reader:
        with _into_backup(target):
            writer = open(target, "wb")  # noqa: SIM115 - 下面的 with 关掉它
        with writer:
            unflushed = 0
            while True:
                check()
                block = reader.read(BLOCK)
                with _into_backup(target):
                    if block:
                        writer.write(block)
                        unflushed += len(block)
                    if not block or unflushed >= FLUSH:
                        writer.flush()
                        os.fsync(writer.fileno())
                        unflushed = 0
                if not block:
                    return


def _write_json(path: Path, value: Any) -> None:
    try:
        data = json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8")
    except UnicodeEncodeError:  # 忽略：有的文件名不是合法的 UTF-8，写成 \\udcff 这样，读回来还是原来的名字
        data = json.dumps(value, indent=1).encode("ascii")
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _same(copy: Path, source: Path) -> bool:
    """备份里的这份和 ``source`` 一样：大小和修改时间都没变（复制时保留修改时间）。"""
    try:
        old = copy.stat()
    except FileNotFoundError:  # 忽略：上一份备份之后才有的文件
        return False
    except OSError as exc:  # 上一份备份坏了，不是正在用的文件坏了
        log.warning("backup._same：以前的备份 %s 读不出来，重新复制：%s", copy, exc)
        return False
    new = source.stat()
    return old.st_size == new.st_size and old.st_mtime_ns == new.st_mtime_ns


def _unchanged(copy: Optional[Path], source: Path) -> bool:
    """估算要写多少时用：读不出来的先当作要写。"""
    try:
        return copy is not None and _same(copy, source)
    except OSError as exc:
        log.debug("backup._unchanged：%s 读不出来，轮到它时再处理：%s", source, exc)
        return False


def _link(source: Path, target: Path) -> bool:
    try:
        os.link(source, target)
    except OSError as exc:
        log.debug("backup._link：%s 不能硬链接，改为复制：%s", source, exc)
        return False
    return True


def _abilities(folder: Path) -> Tuple[bool, bool]:
    """这个磁盘有没有硬链接，能不能克隆：有一样，同样的文件就能只存一次。"""
    probe, linked, cloned = (folder / f".share-probe-{i}" for i in range(3))
    probe.write_bytes(b"")
    try:
        return _link(probe, linked), _clone(probe, cloned)
    finally:
        for path in (probe, linked, cloned):
            _remove_file(path)


def _cluster(folder: Path) -> int:
    """这个磁盘上一个文件最少占多少字节：文件都按它取整，exFAT 大盘上有 128 KB。

    写一个字节再看占了多少：macOS 上 exFAT 的 ``statvfs`` 只说 512。超过 :data:`MAX_CLUSTER` 的不信。"""
    probe = folder / ".size-probe"
    try:
        with open(probe, "wb") as handle:
            handle.write(b"x")
            handle.flush()
            os.fsync(handle.fileno())
        size = getattr(probe.stat(), "st_blocks", 0) * 512
        if not size and hasattr(os, "statvfs"):
            size = os.statvfs(folder).f_frsize
    finally:
        _remove_file(probe)
    return min(max(size, 4096), MAX_CLUSTER)


def _clone(source: Path, target: Path) -> bool:
    """APFS 的 clonefile(2)。别的系统、别的文件系统返回 False。"""
    if sys.platform != "darwin":
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.clonefile(os.fsencode(source), os.fsencode(target), 0) == 0:
            return True
        code = ctypes.get_errno()
    except (OSError, AttributeError) as exc:
        log.warning("backup._clone：调不了 clonefile，改为复制：%s", exc)
        return False
    log.debug("backup._clone：%s 不能克隆，改为复制：%s", source, os.strerror(code))
    return False


# ------------------------------------------------------------------ 清理


def _stamp(name: str) -> Optional[datetime]:
    """备份目录名开头的时间；不是这个程序起的名字返回 None。"""
    match = re.match(r"(\d{8}-\d{6})[._]", name)
    if match is None:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
    except ValueError as exc:
        log.debug("backup._stamp：%s 开头不是时间，不当成备份：%s", name, exc)
        return None


def to_keep(names: Iterable[str], shares: bool = True) -> Set[str]:
    """这些备份里要留下的：最近 5 份，加上最近 7 个有备份的日子、8 个有备份的星期里最早的一份。
    ``shares`` 为 False 是磁盘不能共用同样的文件：留最近 5 份和 3 个星期的。

    一天（一星期）里留最早的：板坏了以后接着升级时，最早的那份离没坏的时候最近。只看名字里的
    时间彼此怎么排，不看现在几点，系统时钟错了也不会把旧的全清掉。不认识的名字一律留着。
    """
    recent, days, weeks = (RECENT, DAYS, WEEKS) if shares else (RECENT_FULL, DAYS_FULL, WEEKS_FULL)
    every = set(names)
    dated = sorted(name for name in every if _stamp(name))
    keep = (every - set(dated)) | set(dated[-recent:])
    for limit, period in ((days, "%Y%m%d"), (weeks, "%G-%V")):
        first = {}
        for name in dated:
            first.setdefault(_stamp(name).strftime(period), name)
        keep.update(sorted(first.values())[max(0, len(first) - limit) :])
    return keep


def _tidy(
    data_dir: Path,
    root: Path,
    newest: str,
    shares: bool,
    tmp: Optional[Path] = None,
    mine: Iterable[str] = (),
) -> None:
    """淘汰旧备份，清掉没有备份用到的共用原件。出了错只记日志：清理不成不影响新的备份。

    ``newest`` 是刚做好（或者正在做）的一份；正在做的话 ``tmp`` 是它的临时文件夹，``mine`` 是它已经
    用到的共用原件。"""
    try:
        _prune(root, newest, shares)
        _clear_leftovers(root)
        _drop_unused_originals(data_dir, root, shares, tmp, mine)
    except Exception:  # noqa: BLE001 - 见上
        log.exception("backup._tidy：旧备份没有清理完，下次备份时再清")


def _prune(root: Path, newest: str, shares: bool) -> None:
    """淘汰旧备份。``newest`` 时钟错了排在最前面也留着；带全了原件的最近一份、:func:`_fullest` 说的
    也留着，不管后来的几份为什么没带、没带全。"""
    folders = _dated(root)
    keep = to_keep({*(path.name for path in folders), newest}, shares) | {newest}
    keep |= _last_with_originals(folders) | _fullest(folders)
    for path in folders:
        if path.name not in keep:
            _retire(path)


def _dated(root: Path) -> List[Path]:
    """这个程序做的备份，从旧到新。"""
    return sorted(path for path in root.iterdir() if _stamp(path.name) and path.is_dir())


def _retire(folder: Path) -> bool:
    """淘汰一份备份：只改名，由 :func:`_clear_leftovers` 删。删到一半被中断，剩下的不会被当成完整的备份。

    删不掉时返回 False。"""
    try:
        folder.rename(folder.with_name(f"{DELETING}{folder.name}"))
    except OSError as exc:
        log.warning("backup._retire：旧备份 %s 删不掉：%s", folder, exc)
        return False
    return True


def _last_with_originals(folders: List[Path]) -> Set[str]:
    """原件齐全的最近一份；都不齐时是带了原件的最近一份。"""
    carrying = [path for path in folders if os.path.isdir(path / "docs") or os.path.exists(path / ORIGINALS)]
    complete = [path for path in carrying if not _lacks(path, "docs/")]
    return {path.name for path in (complete or carrying)[-1:]}


def _precious(folders: List[Path]) -> Set[str]:
    """空间再紧也要留着的：真有白板而且齐全的最近两份、:func:`_fullest` 说的、原件齐全的最近一份。

    只留最近一份不够：升级时 ``boards/`` 可能还没同步下来，恢复时可能把里面的白板拖走了，
    它看上去齐全，其实几乎是空的。"""
    complete = [path for path in folders if _count_boards(path / "boards") and not _lacks(path, ("boards/", "spaces/"))]
    return {path.name for path in complete[-2:]} | _fullest(folders) | _last_with_originals(folders)


def _fullest(folders: List[Path]) -> Set[str]:
    """白板最多的一份，和白板有它一半以上的最近一份。平常这两样都是最近的那份，不多占地方；
    最近几份几乎是空的时，留住的一份最全、一份最近。

    先比用户自己的白板，再比各应用空间的；一样多时先选齐全的，再选最近的。都没有白板时一份也不算。"""
    counts = {path: (_count_boards(path / "boards"), _count_boards(path / "spaces")) for path in folders}
    top = max(counts.values(), default=(0, 0))
    if not any(top):
        return set()
    equal = [path for path in folders if counts[path] == top]
    most = ([path for path in equal if not _lacks(path, ("boards/", "spaces/"))] or equal)[-1]
    part = 0 if top[0] else 1
    recent = [path for path in folders if counts[path][part] * 2 >= top[part]][-1]
    return {most.name, recent.name}


def _count_boards(folder: Path) -> int:
    """里面有几块白板。空文件不算：是写坏了的，或者同步盘还没下载内容的占位文件。"""
    names = (Path(parent) / name for parent, _, files in os.walk(folder) for name in files)
    return sum(path.suffix == ".wbz" and not path.name.startswith("._") and _length(path) > 0 for path in names)


def _lacks(folder: Path, prefix: Union[str, Tuple[str, ...]]) -> bool:
    """这份备份里以 ``prefix`` 开头的文件不全，有的当时读不出来。"""
    try:
        missing = json.loads((folder / MISSING).read_text("utf-8"))
        return any(name.startswith(prefix) for name in missing)
    except FileNotFoundError:  # 忽略：什么都没缺
        return False
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        log.warning("backup._lacks：不知道 %s 缺了什么，当作不全：%s", folder, exc)
        return True


def _freed_by(root: Path, folders: List[Path], cluster: int) -> int:
    """删掉这几份备份能腾出多少：别处还有硬链接的不算，只有它们用到的共用原件也算。"""
    seen: Counter = Counter()
    files = {}
    for folder in folders:
        for path in folder.rglob("*"):
            info = path.lstat()
            if stat.S_ISREG(info.st_mode):
                seen[info.st_dev, info.st_ino] += 1
                files[info.st_dev, info.st_ino] = info
    freed = sum(_rounded(info.st_size, cluster) for key, info in files.items() if seen[key] >= info.st_nlink)
    used = _listed_originals(root, {path.name for path in folders})
    if used is not None and _pool(root).is_dir():
        freed += sum(_rounded(_length(path), cluster) for path in _pool(root).iterdir() if _key(path.name) not in used)
    return freed


# ------------------------------------------------------------------ 共用的原件


def _pool(root: Path) -> Path:
    return root.parent / "originals"


def _names(source: Path) -> Iterator[str]:
    """``source`` 在共用文件夹里能用的名字：自己的，被内容不同的占了就 ``~2``、``~3``……"""
    yield source.name
    for counter in itertools.count(2):
        yield f"{source.stem}~{counter}{source.suffix}"


def _stored(pool: Path, source: Path) -> bool:
    """共用文件夹里多半已经有它了（只比大小，用来估算要写多少）。"""
    for name in _names(source):
        if not os.path.lexists(pool / name):
            return False
        if _length(pool / name) == _length(source):
            return True
    return False


def _key(name: str) -> str:
    """比较文件名用：有的磁盘不分大小写，也不分重音字母的两种写法。"""
    return unicodedata.normalize("NFC", name).casefold()


def _listed_originals(root: Path, without: Iterable[str] = ()) -> Optional[Set[str]]:
    """各份备份（包括正在做的，不算 ``without`` 里的）的清单里用到的共用原件；有一份清单读不出来就不知道，返回 None。"""
    used: Set[str] = set()
    for folder in root.iterdir():
        if folder.name.startswith(DELETING) or folder.name in without:
            continue
        try:
            listed = json.loads((folder / ORIGINALS).read_text("utf-8"))
            used.update(_key(name) for name in listed.values())
        except (FileNotFoundError, NotADirectoryError):  # 忽略：没带原件，或者原件在自己的 docs/ 里
            continue
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            log.warning("backup._listed_originals：%s 的清单读不出来：%s", folder, exc)
            return None
    return used


def _drop_unused_originals(
    data_dir: Path, root: Path, shares: bool, tmp: Optional[Path] = None, mine: Iterable[str] = ()
) -> None:
    """清掉没有备份用到的共用原件，包括上次放到一半被杀掉时留下的。拿不准就留着。"""
    pool = _pool(root)
    if not pool.is_dir():
        return
    used = _listed_originals(root)
    if used is None:
        log.warning("backup._drop_unused_originals：共用的原件一份都不删")
        return
    used.update(map(_key, mine))
    docs = data_dir / "docs"
    if not shares and not docs.is_dir():
        log.warning("backup._drop_unused_originals：%s 不在，共用的原件一份都不删", docs)
        return
    if not shares and _others_writing(root, tmp):
        # 另一个进程正在做的备份还没写清单，存储目录里还有的那些它可能刚要用到
        used.update(_key(name) for path in docs.iterdir() for name in _variants(pool, path))
    for path in pool.iterdir():
        if path.name.startswith("._") or _key(path.name) in used:
            continue
        log.info("backup._drop_unused_originals：没有备份用到 %s 了，删掉", path.name)
        _remove_file(path)


def _variants(pool: Path, source: Path) -> Iterator[str]:
    return itertools.takewhile(lambda name: os.path.lexists(pool / name), _names(source))


# ------------------------------------------------------------------ 临时文件夹


def _note_writer(tmp: Path) -> None:
    _write_json(tmp / WRITER, {"pid": os.getpid(), "host": socket.gethostname()})


def _clear_leftovers(root: Path) -> None:
    """清掉删到一半的旧备份，和确定没人在写的半截备份。"""
    for path in sorted(root.iterdir()):
        if path.name.startswith(DELETING) or (path.name.startswith(PARTIAL) and _abandoned(path)):
            _remove(path)


def _others_writing(root: Path, tmp: Optional[Path]) -> bool:
    """除了 ``tmp``，还有别人正在备份。"""
    return any(path.name.startswith(PARTIAL) and path != tmp and not _abandoned(path) for path in root.iterdir())


def _abandoned(tmp: Path) -> bool:
    """确定没人在写这个临时文件夹：写它的进程已经不在，或者一整天没有动静。"""
    if tmp in _writing:
        return False
    try:
        writer = json.loads((tmp / WRITER).read_text("utf-8"))
        if writer["host"] == socket.gethostname() and _is_dead(int(writer["pid"])):
            return True
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.info("backup._abandoned：不知道谁在写 %s，看它多久没有动静：%s", tmp.name, exc)
    try:
        touched = max(path.lstat().st_mtime for path in (tmp, *tmp.rglob("*")) if not path.is_file())
        files = [path.lstat() for path in tmp.rglob("*") if path.is_file()]
    except (OSError, ValueError) as exc:
        log.info("backup._abandoned：%s 正在变，当作有人在写：%s", tmp.name, exc)
        return False
    # 文件的修改时间照原来的，看不出什么时候写的；状态改变的时间才是
    touched = max([touched, *(stat.st_ctime for stat in files)])
    if time.time() - touched > ABANDONED_AFTER:
        return True
    log.info("backup._abandoned：%s 可能还有人在写，先不清", tmp.name)
    return False


def _is_dead(pid: int) -> bool:
    if pid == os.getpid():
        return True  # 自己的，又不在 _writing 里
    if os.name == "nt" or pid <= 0:  # Windows 上 os.kill(pid, 0) 不是查询
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:  # 忽略：这就是要找的答案
        return True
    except OSError as exc:
        log.debug("backup._is_dead：查不了进程 %s，当作还在：%s", pid, exc)
    return False


def _remove(folder: Path) -> None:
    """删掉整个文件夹。一个删不掉时记下来，接着删其余的。

    不用 ``shutil.rmtree``：exFAT 上删 ``x`` 时 macOS 顺手删掉 ``._x``，它随后找不到 ``._x`` 就停下
    （Python 3.12），留下大半。
    """
    for parent, folders, names in os.walk(folder, topdown=False, onerror=_log_walk):
        for name in names:
            _remove_file(Path(parent) / name)
        for name in folders:
            _remove_file(Path(parent) / name)
    _remove_file(folder)


def _log_walk(exc: OSError) -> None:
    if not isinstance(exc, FileNotFoundError):
        log.warning("backup._remove：列不出 %s：%s", exc.filename, exc)


def _remove_file(path: Path) -> None:
    """删掉一个文件或者空文件夹，已经不在了也行。"""
    try:
        if path.is_dir() and not path.is_symlink():
            path.rmdir()
        else:
            path.unlink()
    except FileNotFoundError:  # 忽略：已经不在了，正是要的结果
        pass
    except OSError as exc:
        log.warning("backup._remove_file：%s 删不掉：%s", path, exc)


def _safe(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]", "_", text)[:32] or "unknown"
