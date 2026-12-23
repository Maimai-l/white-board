"""Mac 窗口里的白板页面：载入、等它真的准备好、在上面显示消息。

pywebview 的 ``loaded`` 说明不了页面能用：Mac 上它到的时候，页面脚本可能还没跑完（``whiteboard``
还不存在），也可能是上一个页面的。所以每次载入在地址里带上第几次，问页面时先让它自己核对：
是不是这一次载入的、要用的东西在不在。不是就过一会儿再问，直到 :data:`LIMIT` 秒。
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from collections import deque
from typing import Any, Deque

log = logging.getLogger(__name__)

# 等页面准备好最多这么多秒；没等到时每隔 STEP 秒再问
LIMIT, STEP = 30.0, 0.1
# 收到服务端的白板列表以后，才知道现在在哪块白板、哪个文件夹
HAS_BOARDS = "app.state.id && app.ui.boards.length"


class PageError(RuntimeError):
    """页面没准备好，或者页面上的脚本出错。"""


def page_url(port: int, platform: str = sys.platform, load: int = 0) -> str:
    """主窗口里打开的地址。Mac 上 window=inset 让页面给红绿灯让出位置；``load`` 是第几次重新载入。"""
    url = f"http://127.0.0.1:{port}/?role=mac"
    if platform == "darwin":
        url += "&window=inset"
    return url + (f"&load={load}" if load else "")


class Page:
    def __init__(self) -> None:
        self.window: Any = None
        self.loads = 0  # 重新载入过几次
        self._closed = threading.Event()
        self._unsaid: Deque[Any] = deque()
        self._lock = threading.Lock()
        self._speaking = False

    def load(self, port: int) -> None:
        self.loads += 1
        self.window.load_url(page_url(port, load=self.loads))
        self.speak()

    def close(self) -> None:
        """窗口关了，别再等了。"""
        self._closed.set()

    def ask(self, expression: str, needs: str = "true") -> Any:
        """在准备好的页面上算 ``expression``（里面的 ``app`` 是 ``whiteboard``），返回它的值。

        ``needs`` 是还要成立的条件。等不到或者脚本出错时抛 :class:`PageError`。"""
        deadline = time.monotonic() + LIMIT
        last: Any = None
        while True:
            # 核对和执行在同一段脚本里：中间换了页面也不会做到别的页面上去
            script = (
                "(() => { const app = window.whiteboard;"
                f" if ((new URLSearchParams(location.search).get('load') || '0') !== '{self.loads}') return null;"
                f" if (!(app && app.ui && ({needs}))) return null;"
                f" try {{ return {{ value: {expression} }}; }} catch (err) {{ return {{ error: String(err) }}; }} }})()"
            )
            try:
                answer = self.window.evaluate_js(script)
            except Exception as exc:  # noqa: BLE001 - 正在换页面时会失败，接着等；等不到时一起报告
                answer, last = None, exc
            if isinstance(answer, dict):
                if "error" in answer:
                    raise PageError(f"页面上的脚本出错：{answer['error']}")
                return answer.get("value")
            if self._closed.wait(STEP):
                raise PageError("窗口已经关了")
            if time.monotonic() > deadline:
                raise PageError(f"页面 {LIMIT:.0f} 秒没有准备好（{last or '没有别的错误'}）")

    # ------------------------------------------------------------------ 消息

    def say(self, text: Any) -> None:
        """页面准备好之后显示一条消息：一句，或者几行的列表。不等它显示出来。"""
        with self._lock:
            self._unsaid.append(text)
        self.speak()

    def speak(self) -> None:
        """把还没显示的消息显示出来。没显示成的留着，下次载入或下一条消息时再试。"""
        with self._lock:
            if self._speaking or not self._unsaid:
                return
            self._speaking = True
        threading.Thread(target=self._say_all, name="page-messages", daemon=True).start()

    def _say_all(self) -> None:
        while True:
            with self._lock:
                if not self._unsaid:
                    self._speaking = False
                    return
                text = self._unsaid[0]
            try:
                self.ask(f"(app.ui.message({json.dumps(text, ensure_ascii=False)}, 'close', 6000), null)")
            except PageError as exc:
                log.warning("page._say_all：还没能显示 %s：%s", text, exc)
                with self._lock:
                    self._speaking = False
                return
            with self._lock:
                self._unsaid.popleft()
