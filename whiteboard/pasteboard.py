"""Mac 的剪贴板。菜单里拷贝东西不能靠网页：网页只有在用户点它的那一下里才能拷贝。"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)


def write(text: str) -> bool:
    """把文字放进剪贴板。成不了时返回 False，原因记进日志。"""
    if sys.platform != "darwin":
        log.warning("pasteboard.write：只有 Mac 上能用")
        return False
    try:
        import AppKit

        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        return bool(board.setString_forType_(text, AppKit.NSPasteboardTypeString))
    except Exception:  # noqa: BLE001 - 拷贝不了就提示一句，应用照常用
        log.exception("pasteboard.write：没有放进剪贴板")
        return False
