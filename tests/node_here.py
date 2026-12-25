"""这台机器上的 node：页面代码的一部分在 node 里测。

PATH 上没有的，用 Playwright 自带的那个。浏览器测试和 bug 重放在 CI 里跑在 Playwright 的 Python 镜像中，那里面
PATH 上没有 node：只认 PATH 的话，用 node 的测试在那里全部跳过，看着却和通过一样。
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Optional


def node_path() -> Optional[str]:
    """node 的路径；哪里都没有时返回 None。"""
    found = shutil.which("node")
    if found:
        return found
    playwright = importlib.util.find_spec("playwright")
    if playwright is None or not playwright.origin:
        return None
    return shutil.which(str(Path(playwright.origin).parent / "driver" / "node"))
