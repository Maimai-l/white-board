"""备份里的原件在哪：导入备份里的一块白板时，照这里找它的图片。

存储目录和有硬链接的备份，原件在自己的 ``docs/`` 里；exFAT、有些网络盘上的备份只有一份清单
``originals.json``，原件放在几份备份共用的 ``backups/originals/`` 里（``backup.py`` 开头）。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict

from .backup import ORIGINALS

log = logging.getLogger(__name__)

# 往上找几级：备份里应用的白板在 spaces/<空间>/boards/ 里，解除只读前的备份在 backups/locked/ 里
LEVELS = 4


def beside(path: Path) -> Dict[str, Path]:
    """``path`` 这个白板文件所在的存储目录或者备份里的全部原件：文件名 → 在哪。近的优先。"""
    found: Dict[str, Path] = {}
    for folder in list(path.parents)[:LEVELS]:
        for name, where in {**_listed(folder), **_own(folder / "docs")}.items():
            found.setdefault(name, where)
    return found


def _own(docs: Path) -> Dict[str, Path]:
    try:
        return {item.name: item for item in docs.iterdir()}
    except (FileNotFoundError, NotADirectoryError):  # 忽略：大多数文件夹旁边本来就没有 docs/
        return {}
    except OSError as exc:
        log.warning("originals：%s 看不了：%s", docs, exc)
        return {}


def _listed(folder: Path) -> Dict[str, Path]:
    """``folder`` 是一份备份（``backups/upgrade/<时间>``）、原件写在清单里时，清单里的那些。"""
    pool = folder.parent.parent / "originals"
    try:
        listed = json.loads((folder / ORIGINALS).read_text("utf-8"))
        # 只认文件名：清单是别处来的文件，不能指到共用文件夹外面去
        return {name: pool / kept for name, kept in listed.items() if Path(kept).name == kept}
    except (FileNotFoundError, NotADirectoryError):  # 忽略：没有清单，原件在自己的 docs/ 里，或者根本不是备份
        return {}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        log.warning("originals：%s 的原件清单读不出来：%s", folder, exc)
        return {}
