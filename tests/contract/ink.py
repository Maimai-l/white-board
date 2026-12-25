"""测试用的墨水，和几样控制环境的手段。

坐标取整数、压感取 0 或 1：存盘时坐标按 1/8、压感按 1/255 取整，这样存盘前后一模一样，可以直接比。
"""

from __future__ import annotations

import contextlib
import resource
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

# 比这大的文件写不下去。白板写到一半才失败，和磁盘真的满了一样
FULL = 1024


def stroke(stroke_id: str, x: float = 0, points: int = 2, **extra: Any) -> Dict[str, Any]:
    flat: List[float] = []
    for i in range(points):
        flat += [float(x + 10 * i), float((i * i * 7919) % 5000), 1.0]
    return {"id": stroke_id, "tool": "pen", "color": "#112233", "w": 3.0, "p": flat, "dev": "", **extra}


def text(stroke_id: str, words: str, x: float = 0) -> Dict[str, Any]:
    return {
        "id": stroke_id,
        "tool": "text",
        "color": "#112233",
        "w": 1.0,
        "p": [float(x), 0.0, 0.0, float(x + 200), 40.0, 0.0],
        "dev": "",
        "x": words,
        "fs": 18.0,
    }


def add(*strokes: Dict[str, Any]) -> Dict[str, Any]:
    return {"op": "add", "strokes": list(strokes)}


def restore(*strokes: Dict[str, Any]) -> Dict[str, Any]:
    return {"op": "restore", "strokes": list(strokes)}


def update(*strokes: Dict[str, Any]) -> Dict[str, Any]:
    return {"op": "update", "strokes": list(strokes)}


def remove(*ids: str) -> Dict[str, Any]:
    return {"op": "remove", "ids": list(ids)}


def mask(stroke_id: str, *chains: List[float]) -> Dict[str, Any]:
    return {"op": "mask", "masks": [{"id": stroke_id, "m": [list(chain) for chain in chains]}]}


def tag(*tags: Dict[str, Any]) -> Dict[str, Any]:
    """``{"id", "grp"?, "lock"?}``：只改给了的，None 是去掉。"""
    return {"op": "tag", "tags": list(tags)}


def rename(name: str) -> Dict[str, Any]:
    return {"op": "meta", "meta": {"name": name}}


CLEAR: Dict[str, Any] = {"op": "clear"}


@contextlib.contextmanager
def full_disk(limit: int = FULL) -> Iterator[None]:
    """磁盘满：这个进程写的文件都不能超过 ``limit`` 字节，超过的那次写入由系统报错。

    不真的写满磁盘，也不认实现：写文件的是 Python、SQLite 还是别的语言，都会在写的时候失败。"""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


def files_under(root: Path) -> Dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def by_id(strokes: Optional[List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    return {one["id"]: one for one in strokes or []}
