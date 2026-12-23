"""Mac 应用的窗口往页面里说话（whiteboard/page.py）：页面脚本还没到时等着，到了再显示消息、问文件夹。

这里用真的页面，窗口用浏览器代替；窗口那一侧的各种情况在 tests/test_startup.py。
"""

from __future__ import annotations

import pytest

from e2e.support import new_page
from whiteboard.page import HAS_BOARDS, Page, PageError


class Window:
    """像 pywebview 的窗口一样载入地址、执行脚本；页面脚本扣住，问到第三次才放行。"""

    def __init__(self, page):
        self.page, self.held, self.questions = page, [], 0
        page.route("**/static/js/app.js*", lambda route: self.held.append(route))

    def load_url(self, url):
        self.questions = 0
        self.page.goto(url, wait_until="commit")

    def evaluate_js(self, script):
        self.questions += 1
        if self.questions >= 3:
            while self.held:
                self.held.pop().continue_()
        return self.page.evaluate(script)


def test_the_page_is_asked_only_once_its_script_has_run(browser, server):
    tab = new_page(browser)
    mac = Page()
    mac.window = window = Window(tab)
    mac.load(server.port)
    mac.ask("(app.ui.message(['无法打开存储目录', '/Volumes/外置盘/白板'], 'close', 6000), null)")
    assert window.questions >= 3
    assert "无法打开存储目录" in tab.locator("#notices").inner_text()
    assert mac.ask("app.ui.dropFolder(app.state.id)", HAS_BOARDS) == ""

    # 换了存储目录重新载入：同样等新页面，不问旧的
    tab.evaluate("window.old = true")
    mac.load(server.port)
    assert mac.ask("window.old === undefined") is True
    assert mac.ask("app.ui.boards.length", HAS_BOARDS) >= 1
    assert window.questions >= 3
    with pytest.raises(PageError, match="脚本出错"):
        mac.ask("app.nothing.here")
