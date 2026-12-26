"""退出 Mac 应用时还有白板没存上：先问用户。

内容这时只在内存里，退出就没了。页面上的提示见 app.js 的 sayNotSaved。
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

log = logging.getLogger("whiteboard.unsaved")

TITLE = "退出将丢失没有保存的内容"
ADVICE = {
    "full": "磁盘空间不足\n清理磁盘空间后将自动保存",
    "error": "无法写入存储目录\n请检查存储目录所在的磁盘",
}


def may_quit(reason: Optional[str]) -> bool:
    """弹系统的提示框，返回用户是不是仍要退出。要在主线程上调用。

    ``reason`` 见同步内核的 ``Hub.unsaved``。弹不出来的照常退出：不能让应用关不掉。"""
    if sys.platform != "darwin":
        return True
    try:
        import AppKit

        AppKit.NSApp.activateIgnoringOtherApps_(True)
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(TITLE)
        alert.setInformativeText_(ADVICE.get(reason or "", ADVICE["error"]))
        alert.setAlertStyle_(AppKit.NSAlertStyleWarning)
        alert.addButtonWithTitle_("取消")  # 第一个是默认的，按回车不会丢内容
        leave = alert.addButtonWithTitle_("退出")
        leave.setHasDestructiveAction_(True)
        return alert.runModal() != AppKit.NSAlertFirstButtonReturn
    except Exception:  # noqa: BLE001 - 见上
        log.exception("unsaved.may_quit：提示框没有弹出来")
        return True
