"""没有白板用着的图片文件什么时候删：宁可晚删，不可错删。

一张图片只要还出现在任何一块白板里就留着，回收站里的、应用空间里的、解除只读之前备份的都算，正打开着、
还没存盘的也算。都没有了，再等 ``KEEP_SECONDS`` 才删：删掉图片之后还能撤销，断线的设备过些天才把操作送来。
有一块白板读不出来、文件不在，就不知道它用着哪些，这一次一张都不删。
"""

from __future__ import annotations

import json
import logging
import time
import zlib
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from inksync.storage import BOARD_SUFFIX, atomic_write

from .picturefiles import PictureFiles, names_in

log = logging.getLogger(__name__)

KEEP_SECONDS = 30 * 86400.0
# 至少看过这么多次都没有人用：电脑的时钟一下跳到几个月以后，不能当成过了几个月
MIN_ROUNDS = 12
# 记着哪些图片从什么时候起没有人用：{名字: [时间, 看过几次]}
LEDGER = "unused-pictures.json"
_Stamp = Tuple[int, int, int]


class Keeper:
    def __init__(self, data_dir: Path, files: PictureFiles) -> None:
        self.data_dir = data_dir
        self.files = files
        self._seen: Dict[Path, Tuple[_Stamp, Set[str]]] = {}  # 看过的白板文件，没变就不再读

    def sweep(self, live: Iterable[str], boards: Iterable[Path], now: Optional[float] = None) -> List[str]:
        """看一遍（工作线程），删掉早就没有人用的，返回它们的名字。

        ``live``：开着的白板里用着的。``boards``：登记过的白板应该在的文件，有不在的就不删。
        """
        now = time.time() if now is None else now
        names = self.files.names()
        if not names:
            return []
        used = self._used(boards)
        if used is None:
            return []
        used |= set(live)
        ledger = self._read()
        waiting: Dict[str, List[float]] = {}
        removed = []
        for name in sorted(names):
            if name in used:
                continue
            since, rounds = ledger.get(name, (now, 0))
            since, rounds = min(since, now), rounds + 1
            if now - since >= KEEP_SECONDS and rounds >= MIN_ROUNDS and self.files.discard(name):
                removed.append(name)
                continue
            waiting[name] = [since, rounds]
        if waiting != ledger:
            atomic_write(self.data_dir / LEDGER, json.dumps(waiting).encode("ascii"))
        if removed:
            log.info("picturekeep：%d 张图片 %.0f 天没有白板用着，已删除", len(removed), KEEP_SECONDS / 86400)
        return removed

    def _read(self) -> Dict[str, List[float]]:
        path = self.data_dir / LEDGER
        try:
            raw = json.loads(path.read_text("ascii"))
            return {name: [float(since), int(rounds)] for name, (since, rounds) in raw.items()}
        except FileNotFoundError:  # 忽略：还没有过没人用的图片
            return {}
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            log.warning("picturekeep：%s 读不出来，从现在重新算起：%s", path, exc)
            return {}

    def _used(self, boards: Iterable[Path]) -> Optional[Set[str]]:
        """白板文件里提到的全部图片；有一块不知道就返回 None。"""
        for path in boards:
            if not path.exists():
                log.info("picturekeep：白板文件 %s 现在不在，这次不清理图片", path.name)
                return None
        found: Dict[Path, Tuple[_Stamp, Set[str]]] = {}
        used: Set[str] = set()
        try:
            for path in self._board_files():
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
                known = self._seen.get(path)
                if known is None or known[0] != stamp:
                    known = stamp, names_in(zlib.decompress(path.read_bytes()))
                found[path] = known
                used |= known[1]
        except (OSError, zlib.error) as exc:
            log.warning("picturekeep：有白板读不出来，这次不清理图片：%s", exc)
            return None
        self._seen = found
        return used

    def _board_files(self) -> Iterable[Path]:
        """存储目录里的每一个白板文件。iCloud 还没下载的只剩 ``.名字.wbz.icloud``，算读不出来。"""
        for folder in self._folders():
            for path in folder.iterdir():
                if path.name.endswith(f"{BOARD_SUFFIX}.icloud"):
                    raise OSError(f"{path.name} 还没有下载")
                if path.suffix == BOARD_SUFFIX and not path.name.startswith("._"):
                    yield path

    def _folders(self) -> List[Path]:
        spaces = self.data_dir / "spaces"
        folders = [self.data_dir / "boards", self.data_dir / "backups" / "locked"]
        if spaces.is_dir():
            folders += [space / part for space in spaces.iterdir() for part in ("boards", "backups/locked")]
        return [folder for folder in folders if folder.is_dir()]
