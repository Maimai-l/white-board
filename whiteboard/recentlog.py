"""最近一段时间的日志：拷贝日志和提交反馈都从这里取（docs/backlog/030-feedback-and-logs.md）。"""

from __future__ import annotations

import logging
import logging.handlers
import re
import time
from pathlib import Path
from typing import List, Optional

from . import resources

log = logging.getLogger(__name__)

WINDOW = 30 * 60.0  # 取多久的（秒）

_STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?= )")
# 日志、反馈和报错里都不能有令牌：GitHub 的各种令牌、请求头里的凭据、网址里的用户名密码、图片的名字
_SECRETS = (
    (re.compile(r"\b(?:gh[a-z]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,})"), "<令牌>"),
    (re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?(?:bearer|token|basic)\s+)[^\s'\"]+"), r"\1<令牌>"),
    (re.compile(r"(https?://)[^\s/@]+@"), r"\1<令牌>@"),
    # 图片的名字就是取图的钥匙（routes/pictures.py）：留前 8 位，够对上是哪一张
    (re.compile(r"(?<![0-9a-f])([0-9a-f]{8})[0-9a-f]{32}(?![0-9a-f])"), r"\1…"),
)


def redact(text: str) -> str:
    for pattern, instead in _SECRETS:
        text = pattern.sub(instead, text)
    return text


def _handler() -> Optional[logging.handlers.RotatingFileHandler]:
    """这个进程正在写的日志文件。只认自己写的那份：从源码运行时没有文件，``log_path()`` 那里可能是另一个应用的。"""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            return handler
    return None


def _read(handler: logging.handlers.RotatingFileHandler) -> str:
    """旧的在前，接成一份。读的时候拿着处理器的锁，正好换文件也不会漏一段或者重一段。"""
    path = Path(handler.baseFilename)
    older = [path.with_name(f"{path.name}.{n}") for n in range(handler.backupCount, 0, -1)]
    parts: List[bytes] = []
    handler.acquire()
    try:
        handler.flush()
        for item in (*older, path):
            if item.exists():
                parts.append(item.read_bytes())
    finally:
        handler.release()
    return b"".join(parts).decode("utf-8", "replace")


def recent(until: Optional[float] = None, seconds: float = WINDOW) -> str:
    """``until``（默认现在）之前 ``seconds`` 秒的日志，令牌已经去掉。读不了时返回空串，原因记进日志。

    没有时间的行（报错的调用栈）跟着上一行走。时间按本地的写法比：日志里只有本地时间。
    """
    until = time.time() if until is None else until
    handler = _handler()
    if handler is None:
        log.info("recentlog.recent：这次运行没有写日志文件")
        return ""
    try:
        text = _read(handler)
    except OSError as exc:
        log.warning("recentlog.recent：日志读不了：%s", exc)
        return ""
    stamp = resources.log_formatter().datefmt or ""
    first, last = (time.strftime(stamp, time.localtime(at)) for at in (until - seconds, until))
    kept: List[str] = []
    inside = False
    for line in text.splitlines():
        found = _STAMP.match(line)
        if found:
            inside = first <= found.group() <= last
        if inside:
            kept.append(line)
    return redact("".join(f"{line}\n" for line in kept))
