"""没有白板用着的图片文件什么时候删：宁可晚删，不可错删。

一张图片只要还出现在任何一块白板里就留着，回收站里的、应用空间里的、解除只读之前备份的都算，正打开着、
还没存盘的也算。都没有了，再等 ``KEEP_SECONDS`` 才删：删掉图片之后还能撤销，断线的设备过些天才把操作送来。

等了多久是一次一次加起来的，每次最多加 ``STEP_SECONDS``：电脑的时钟会跳，相信「从某天起没人用」的话，错一次就会
误删。应用没开着的时候几乎不算，只会晚删。

有一块白板读不出来、文件不在，就不知道它用着哪些，这一次一张都不删。
"""

from __future__ import annotations

import json
import logging
import math
import time
import zlib
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from inksync.storage import BOARD_SUFFIX, atomic_write

from .picturefiles import PictureFiles, names_in

log = logging.getLogger(__name__)

KEEP_SECONDS = 30 * 86400.0
# 和上次看隔了多久，最多算这么多。平常一小时看一次（hub.PURGE_INTERVAL）
STEP_SECONDS = 2 * 3600.0
# 记着哪些图片没有人用了多久：{"at": 上次看的时间, "unused": {名字: 秒}}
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
        last, ledger = self._read()
        passed = min(max(0.0, now - last), STEP_SECONDS)
        waiting: Dict[str, float] = {}
        removed = []
        for name in sorted(names):
            if name in used:
                continue
            unused = ledger[name] + passed if name in ledger else 0.0
            if unused >= KEEP_SECONDS and self.files.discard(name):
                removed.append(name)
                continue
            waiting[name] = unused
        if waiting or ledger:
            atomic_write(self.data_dir / LEDGER, json.dumps({"at": now, "unused": waiting}).encode("ascii"))
        if removed:
            log.info("picturekeep：%d 张图片 %.0f 天没有白板用着，已删除", len(removed), KEEP_SECONDS / 86400)
        return removed

    def _read(self) -> Tuple[float, Dict[str, float]]:
        """上次看的时间，和每张没人用的图片到那时为止等了多久。"""
        path = self.data_dir / LEDGER
        try:
            raw = json.loads(path.read_text("ascii"))
            return float(raw["at"]), {name: float(unused) for name, unused in raw["unused"].items()}
        except FileNotFoundError:  # 忽略：还没有过没人用的图片
            return math.inf, {}
        except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:  # KeyError：旧的写法，记的是从哪天起
            log.warning("picturekeep：%s 读不出来，从现在重新算起：%r", path, exc)
            return math.inf, {}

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
