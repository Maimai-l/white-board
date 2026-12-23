"""换版本之前备份白板。

新版本第一次启动时（以及降级回旧版本时），在它碰任何白板文件之前，先把 ``boards/``、
索引（1.0.x 的 ``index.json``，1.1 的 ``index.sqlite``）、``space.json``、各应用空间
``spaces/`` 和文档板的原件 ``docs/`` 原样复制一份到 ``backups/upgrade/``。新版本里要是有
没发现的问题把白板写坏了，还能从这里找回来：把一份备份复制成一个空的存储目录就能打开。

1.0.x 的存储目录第一次由 1.1 打开时要转换格式（docs/design/inksync-redesign.zh-CN.md 4.6 节），
这时备份失败就不启动（:class:`BackupError`），不做任何转换。

**少占磁盘、少花时间。** 每份备份看上去都是完整的，同样的文件磁盘上只存一次：

* 和上一份备份里一样（大小和修改时间都没变）的白板和原件，用硬链接指向那一份；
* 其余的先试 APFS 的克隆：立刻完成，内容改动之前不占空间，改了也互不影响；
* 不能克隆时，原件硬链接到正在用的那份（程序从不改写它们），白板真的复制一遍；
* 磁盘连硬链接都没有（exFAT、有些网络盘）时，上一份备份的 ``docs/`` 整个搬到新的一份里，
  旧的几份只剩白板，和 1.3.1 以前的备份一样。原件最多多占一份。

没有 ``docs/`` 的备份就是没带原件：要么是 1.3.1 以前做的，要么是磁盘放不下，要么是上面那种
情况。有 ``docs/`` 就一定是全的。缩略图不备份，丢了会重新生成。

**留哪些**按时间算，见 :func:`to_keep`。
"""

from __future__ import annotations

import ctypes
import errno
import logging
import os
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional, Set

from .config import Config
from .startup import StartupError

log = logging.getLogger(__name__)

# 留几份：最近的几份，加上最近几个有备份的日子、有备份的星期里最早的一份
RECENT, DAYS, WEEKS = 5, 7, 8
# 复制之后磁盘至少还要剩这么多，否则之后写白板都存不下
RESERVE = 200 * 1024 * 1024
# 除 boards/ 以外要备份的文件
FILES = ("index.json", "index.sqlite", "index.sqlite-wal", "space.json")
# 没做完的和正在删的都用这个前缀：以它开头的都不是可用的备份
PARTIAL = ".partial-"


class BackupError(StartupError):
    """转换格式之前的备份没做成：不能启动。"""


class BackupCancelled(RuntimeError):
    """备份途中应用要退出。"""


def needs_conversion(data_dir: Path) -> bool:
    """1.0.x 的存储目录：有 index.json，还没有 1.1 的 index.sqlite。"""
    return (data_dir / "index.json").exists() and not (data_dir / "index.sqlite").exists()


def backup_if_upgraded(
    config: Config,
    version: str,
    tell: Callable[[str], None] = lambda text: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Optional[Path]:
    """版本和上次运行时不一样就备份一次，返回备份目录；不需要备份时返回 None。

    备份失败时不记下新版本号，下次启动再试；存储目录还需要从 1.0.x 转换时抛
    :class:`BackupError`，调用方不能继续启动。其余情况记日志，并用 ``tell`` 告诉用户一句。
    ``cancelled`` 在每个文件之前问一次，返回 True 就停下并抛 :class:`BackupCancelled`。
    """
    data_dir = config.data_dir
    convert = needs_conversion(data_dir)
    previous = config.last_version
    if previous == version and not convert:
        return None
    boards = data_dir / "boards"
    target: Optional[Path] = None
    if boards.is_dir() and any(boards.iterdir()):
        started = time.monotonic()
        try:
            target = _copy(data_dir, previous or "unknown", version, tell, cancelled)
        except OSError as exc:
            log.error("换版本前备份白板失败：%s", exc)
            if convert:
                # 显示在启动失败的窗口里：两句各占一行（docs/ui-text.md），原因已经记在上面的日志里
                raise BackupError("升级前没能备份白板\n请检查存储目录所在磁盘的空间后重新打开") from exc
            tell(f"{_reason(exc)}没有备份白板")
            return None
        log.info(
            "版本 %s → %s，白板已备份到 %s（%.1f 秒）",
            previous or "未知",
            version,
            target,
            time.monotonic() - started,
        )
        _prune(target.parent)
    config.last_version = version
    config.save()
    return target


def _reason(exc: OSError) -> str:
    return "因磁盘空间不足" if exc.errno == errno.ENOSPC else "因文件读写出错"


# ------------------------------------------------------------------ 复制


def _copy(
    data_dir: Path,
    previous: str,
    version: str,
    tell: Callable[[str], None] = lambda text: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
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
    _clear_partial(root)
    earlier = sorted((p for p in root.iterdir() if _stamp(p.name) and p.is_dir()), reverse=True)
    tmp = root / f"{PARTIAL}{target.name}"
    tmp.mkdir()
    try:
        _copy_boards(data_dir, tmp, earlier[0] if earlier else None, cancelled)
        try:
            _copy_originals(data_dir, tmp, next((p for p in earlier if (p / "docs").is_dir()), None), cancelled)
        except OSError as exc:
            # 白板本身已经备份好了：原件放不下就不带，不留半套
            log.error("backup._copy：文档板的原件没能备份，这份备份只有白板：%s", exc)
            shutil.rmtree(tmp / "docs", ignore_errors=True)
            if (tmp / "docs").exists():
                raise
            tell(f"{_reason(exc)}没有备份 PDF 原件")
        # 整份复制完才改成正式的名字，半截的备份不会被当成可用的
        tmp.rename(target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return target


def _copy_boards(data_dir: Path, tmp: Path, earlier: Optional[Path], cancelled: Callable[[], bool]) -> None:
    sources = [data_dir / name for name in FILES if (data_dir / name).exists()]
    for folder in ("boards", "spaces"):
        sources.extend(_files(data_dir / folder))
    for source in sources:
        relative = source.relative_to(data_dir)
        # 索引由 SQLite 原地改写，只有整个替换的白板文件能和上一份备份共用
        shared = earlier / relative if earlier is not None and source.suffix == ".wbz" else None
        _place(source, tmp / relative, shared, cancelled)


def _copy_originals(data_dir: Path, tmp: Path, earlier: Optional[Path], cancelled: Callable[[], bool]) -> None:
    folder = data_dir / "docs"
    # docs/staging/ 是还没建成板的，不备份
    originals = [p for p in _files(folder) if p.parent == folder]
    target = tmp / "docs"
    moved = earlier is not None and not _can_link(tmp)
    if moved:
        (earlier / "docs").rename(target)
    target.mkdir(exist_ok=True)
    placed = []
    try:
        for source in originals:
            copy = target / source.name
            if not _same(copy, source):
                placed.append(copy)
                _place(source, copy, earlier / "docs" / source.name if earlier else None, cancelled, original=True)
    except BaseException:
        if moved:  # 搬过来的还给上一份
            for copy in placed:
                copy.unlink(missing_ok=True)
            target.rename(earlier / "docs")
        raise
    wanted = {path.name for path in originals}
    for copy in [p for p in target.iterdir() if p.name not in wanted]:
        copy.unlink()  # 搬过来的那些里已经删掉的文档


def _files(folder: Path) -> Iterator[Path]:
    """``folder`` 下面的全部文件。写到一半的临时文件（``.tmp-``）和 SQLite 的共享内存不算。"""
    if not folder.is_dir():
        return
    for parent, _folders, names in os.walk(folder, onerror=_raise, followlinks=True):
        for name in sorted(names):
            if not name.startswith(".tmp-") and not name.endswith("-shm"):
                yield Path(parent) / name


def _raise(exc: OSError) -> None:
    raise exc


def _place(
    source: Path, target: Path, earlier: Optional[Path], cancelled: Callable[[], bool], original: bool = False
) -> None:
    """把 ``source`` 放进备份，怎么省怎么来（见模块说明）。"""
    if cancelled():
        raise BackupCancelled("备份途中要退出")
    target.parent.mkdir(parents=True, exist_ok=True)
    if earlier is not None and _same(earlier, source) and _link(earlier, target):
        return
    if _clone(source, target):
        return
    if original and _link(source.resolve(), target):
        return
    stat = source.stat()
    if shutil.disk_usage(target.parent).free < stat.st_size + RESERVE:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(target))
    shutil.copyfile(source, target)
    # 改名之前内容要真的在磁盘上：不然断电之后名字是完整的，内容却是空的
    with open(target, "r+b") as handle:
        os.fsync(handle.fileno())
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def _same(copy: Path, source: Path) -> bool:
    """备份里的这份和 ``source`` 一样：大小和修改时间都没变（复制时保留修改时间）。"""
    try:
        old, new = copy.stat(), source.stat()
    except FileNotFoundError:  # 忽略：上一份备份之后才有的文件
        return False
    return old.st_size == new.st_size and old.st_mtime_ns == new.st_mtime_ns


def _link(source: Path, target: Path) -> bool:
    try:
        os.link(source, target)
    except OSError as exc:
        log.debug("backup._link：%s 不能硬链接，改为复制：%s", source, exc)
        return False
    return True


def _can_link(folder: Path) -> bool:
    probe = folder / ".link-probe"
    probe.write_bytes(b"")
    try:
        return _link(probe, folder / ".link-probe-2")
    finally:
        probe.unlink()
        (folder / ".link-probe-2").unlink(missing_ok=True)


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


def to_keep(names: Iterable[str]) -> Set[str]:
    """这些备份里要留下的：最近 5 份，加上最近 7 个有备份的日子、8 个有备份的星期里最早的一份。

    一天（一星期）里留最早的：板坏了以后接着升级时，最早的那份离没坏的时候最近。只看名字里的
    时间彼此怎么排，不看现在几点，系统时钟错了也不会把旧的全清掉。不认识的名字一律留着。
    """
    every = set(names)
    dated = sorted(name for name in every if _stamp(name))
    keep = (every - set(dated)) | set(dated[-RECENT:])
    for limit, period in ((DAYS, "%Y%m%d"), (WEEKS, "%G-%V")):
        first = {}
        for name in dated:
            first.setdefault(_stamp(name).strftime(period), name)
        keep.update(sorted(first.values())[-limit:])
    return keep


def _prune(root: Path) -> None:
    folders = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
    keep = to_keep(p.name for p in folders)
    for old in folders:
        if old.name in keep:
            continue
        try:
            # 先改名再删：删到一半被中断，剩下的不会被当成完整的备份
            old.rename(root / f"{PARTIAL}{old.name}")
        except OSError as exc:
            log.warning("backup._prune：旧备份 %s 删不掉：%s", old, exc)
    _clear_partial(root)


def _clear_partial(root: Path) -> None:
    for path in root.glob(f"{PARTIAL}*"):
        try:
            shutil.rmtree(path)
        except OSError as exc:
            log.warning("backup._clear_partial：%s 删不掉：%s", path, exc)


def _safe(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]", "_", text)[:32] or "unknown"
