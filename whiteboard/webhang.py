"""Mac 窗口里的页面卡死了没有，和卡死以后怎么换掉它（docs/backlog/045-web-hotfix.md 第 5 条）。

看新界面打不打得开靠 webwatch 插在页面里的看守，但在 WebKit 上页面的主线程一卡死，看守也发不出消息：Worker 里的请求
要经过页面的主线程（在测试 Mac 上见过，Chromium 不是这样）。服务端那边只看到没有声音，和断线分不开。

窗口是应用自己的，可以直接问它：``evaluateJavaScript`` 卡死的页面一直不回答，别的情况都会很快回答，和网络、窗口有没有
显示出来都没有关系。电脑睡着、应用自己的主线程没空的那几秒不算。网页的 ``alert()`` 开着时脚本停着，和卡死分不开，所以界面
启动时不能弹 ``alert()``（界面里本来就不用）。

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
# 救不回来时的提示：出了什么事，能怎么办
NO_ANSWER = ("白板没有响应", "退出后重新打开白板")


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

    def end(self) -> bool:
        """结束网页进程，之后才载入得了新页面。没有公开的办法；做不成（以后的系统里没有这个方法了）返回 False。"""
        done, ended = threading.Event(), []

        def act() -> None:
            try:
                self._view()._killWebContentProcessAndResetState()
                ended.append(True)
            finally:
                done.set()

        self.on_main(act)
        done.wait(PATIENCE)
        return bool(ended)

    def tell(self, title: str, note: str) -> None:
        """系统的提示框：网页卡死了，页面上显示不了东西。"""

        def act() -> None:
            import AppKit

            alert = AppKit.NSAlert.alloc().init()
            alert.setMessageText_(title)
            alert.setInformativeText_(note)
            alert.addButtonWithTitle_("好")
            alert.runModal()

        self.on_main(act)


def view_of(window: Any) -> Optional[CocoaView]:
    return CocoaView(window) if sys.platform == "darwin" and window is not None else None


def _silent(view: CocoaView, limit: float, over: Callable[[], bool] = lambda: False) -> float:
    """问页面一声，等它回答：连续 ``limit`` 秒没有回答就返回这个秒数，回答了、``over()`` 了返回 0。

    电脑睡过去的、应用自己的主线程没空的（正开着菜单、刚启动）不算。"""
    answered = threading.Event()
    view.ask(answered.set)
    silent = 0.0
    while not over():
        alive = threading.Event()
        view.on_main(alive.set)
        before = time.time()
        if answered.wait(STEP):
            return 0.0
        if alive.is_set() and time.time() - before < STEP * 3:
            silent += STEP
        if silent >= limit:
            return silent
    return 0.0


def reload(view: Optional[CocoaView], load: Callable[[], None], always: bool) -> None:
    """换了界面以后重新载入窗口。页面没有反应的先结束它；``always`` 为 False 时只管卡死的，好的页面自己会换，
    所以多等一会儿（STUCK）：它可能只是正忙，结束了会丢掉没提交的字。

    结束不了、重新载入了还是没有反应的，让用户重新打开应用。"""
    stuck = view is not None and _silent(view, PATIENCE if always else STUCK)
    if not stuck:
        if always:
            load()
        return
    log.warning("webhang.reload：页面 %.0f 秒没有反应，结束网页进程再载入", stuck)
    ended = view.end()
    load()
    if not ended or _silent(view, PATIENCE):
        log.error("webhang.reload：卡死的窗口救不回来（结束网页进程：%s）", "做成了" if ended else "没做成")
        view.tell(*NO_ANSWER)


def watch(
    view: CocoaView,
    unopened: Callable[[], Optional[int]],
    hung: Callable[[int, float], None],
    closed: threading.Event,
) -> None:
    """看着窗口，直到新界面打开了、换掉了或者窗口关了。

    ``unopened()`` 是还没在 Mac 窗口里打开过的补丁号，没有就是 ``None``；连续 :data:`~whiteboard.webwatch.STUCK` 秒没有
    反应时调用 ``hung(补丁号, 秒数)``。"""
    while (patch := unopened()) is not None and not closed.is_set():
        silent = _silent(view, STUCK, lambda: closed.is_set() or unopened() != patch)  # noqa: B023 - 当场就用完
        if silent:
            hung(patch, silent)
        closed.wait(STEP)
