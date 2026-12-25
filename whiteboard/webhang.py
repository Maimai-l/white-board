"""Mac 窗口里的页面卡死了没有，和卡死以后怎么换掉它（docs/backlog/045-web-hotfix.md 第 5 条）。

看新界面打不打得开靠 webwatch 插在页面里的看守，但在 WebKit 上页面的主线程一卡死，看守也发不出消息：Worker 里的请求
要经过页面的主线程（在测试 Mac 上见过，Chromium 不是这样）。服务端那边只看到没有声音，和断线分不开。

窗口是应用自己的，可以直接问它：``evaluateJavaScript`` 卡死的页面一直不回答，别的情况都会很快回答，和网络、窗口有没有
显示出来都没有关系。电脑睡着、应用自己的主线程没空的那几秒不算。

卡死的页面重新载入也不行：载入同样要它的主线程来做，得先结束那个网页进程。
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Callable, Optional

from .webwatch import STUCK

log = logging.getLogger(__name__)

# 每隔多少秒看一次；要换掉页面时，等它回答多少秒算卡死
STEP, PATIENCE = 1.0, 3.0


class CocoaView:
    """窗口里的 WKWebView。都从别的线程调用，真正的动作在主线程上做。"""

    def __init__(self, window: Any):
        self.window = window

    def _view(self) -> Any:
        from webview.platforms import cocoa

        return cocoa.BrowserView.instances[self.window.uid].webview

    def on_main(self, action: Callable[[], None]) -> None:
        from PyObjCTools import AppHelper

        def act() -> None:
            try:
                action()
            except Exception:  # noqa: BLE001 - 窗口正在关：当成没有回答，不能让异常进事件循环
                log.exception("webhang.on_main：没有做成")

        AppHelper.callAfter(act)

    def ask(self, answered: Callable[[], None]) -> None:
        """页面有反应就调用 ``answered``；网页进程没了也会马上回答（带着错误）。问不了的不算卡死。"""

        def act() -> None:
            try:
                self._view().evaluateJavaScript_completionHandler_("1", lambda _result, _error: answered())
            except Exception:
                answered()
                raise

        self.on_main(act)

    def end(self) -> None:
        """结束网页进程，之后才载入得了新页面。没有公开的办法。"""
        done = threading.Event()

        def act() -> None:
            try:
                self._view()._killWebContentProcessAndResetState()
            finally:
                done.set()

        self.on_main(act)
        done.wait(PATIENCE)


def view_of(window: Any) -> Optional[CocoaView]:
    return CocoaView(window) if sys.platform == "darwin" and window is not None else None


def free(view: Optional[CocoaView]) -> None:
    """要重新载入窗口之前调用：页面卡死了就先结束它。"""
    if view is None:
        return
    answered = threading.Event()
    view.ask(answered.set)
    if not answered.wait(PATIENCE):
        log.warning("webhang.free：页面 %.0f 秒没有反应，结束网页进程再载入", PATIENCE)
        view.end()


def watch(
    view: CocoaView,
    unopened: Callable[[], Optional[int]],
    hung: Callable[[int, float], None],
    closed: threading.Event,
) -> None:
    """看着窗口，直到新界面打开了、换掉了或者窗口关了。

    ``unopened()`` 是还没在 Mac 上打开过的补丁号，没有就是 ``None``；连续 :data:`~whiteboard.webwatch.STUCK` 秒没有
    反应时调用 ``hung(补丁号, 秒数)``。"""
    while (patch := unopened()) is not None:
        answered = threading.Event()
        view.ask(answered.set)
        silent = 0.0
        while unopened() == patch and not answered.is_set():
            alive = threading.Event()
            view.on_main(alive.set)
            before = time.time()
            if closed.wait(STEP):
                return
            if answered.is_set():
                break
            # 睡过去的、应用自己没空的不算
            if alive.is_set() and time.time() - before < STEP * 3:
                silent += STEP
            if silent >= STUCK:
                hung(patch, silent)
                break
        if closed.wait(STEP):
            return
