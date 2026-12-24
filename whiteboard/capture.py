"""把白板自己的窗口画成一张图，附在反馈里（docs/backlog/030-feedback-and-logs.md）。

用 WKWebView 自己的截图接口：只画自己的网页，不碰屏幕上别的东西，所以不要「屏幕录制」的授权。主窗口没有系统标题栏，
网页就是整个窗口，图里只少了红绿灯。
"""

from __future__ import annotations

import logging
import sys
import threading
from typing import Any, Dict, Optional

log = logging.getLogger(__name__)

WAIT = 5.0  # 最多等多久（秒）；截不到就不附，不能让提交窗口一直打不开

# 主窗口（pywebview 的 Window），由 app.run 放进来；只跑服务端时没有
window: Any = None


def _web_view(view: Any, kind: Any) -> Any:
    if view is None or view.isKindOfClass_(kind):
        return view
    for child in view.subviews():
        found = _web_view(child, kind)
        if found is not None:
            return found
    return None


def window_png() -> Optional[bytes]:
    """主窗口现在的样子（PNG）。截不到返回 None，原因记进日志。会等主线程，不能在主线程上调用。"""
    target = window
    if sys.platform != "darwin" or target is None:
        return None
    try:
        import AppKit
        import WebKit
        from PyObjCTools import AppHelper

        done = threading.Event()
        box: Dict[str, Any] = {}

        def finish(image: Any, error: Any) -> None:
            box.update(image=image, error=error)
            done.set()

        def start() -> None:
            try:
                web = _web_view(target.native.contentView(), WebKit.WKWebView)
                if web is None:
                    raise RuntimeError("窗口里没有网页")
                web.takeSnapshotWithConfiguration_completionHandler_(None, finish)
            except Exception as exc:  # noqa: BLE001 - 交给等着的线程记日志
                finish(None, exc)

        AppHelper.callAfter(start)
        if not done.wait(WAIT):
            log.warning("capture.window_png：%g 秒没有截到", WAIT)
            return None
        if box["image"] is None:
            log.warning("capture.window_png：没有截到：%s", box["error"])
            return None
        # 编码放在这个线程里做，不占主线程
        bitmap = AppKit.NSBitmapImageRep.imageRepWithData_(box["image"].TIFFRepresentation())
        return bytes(bitmap.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None))
    except Exception:  # noqa: BLE001 - 截不到照样能提交
        log.exception("capture.window_png：截图出错")
        return None
