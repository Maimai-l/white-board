"""iPad App 里配对的样子：连接面板、白板库、设置（docs/backlog/032 的「配对」）。

App 是假的（fake_app.py）：它写在 ``window.whiteboardApp`` 里的配对状态由这里给，页面让它做的事记在 ``__pairAsked``。
真的扫码、同步在模拟器里查（tools/ipad_offline/check.sh）。
"""

from __future__ import annotations

import json
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

import pytest

from e2e.support import IPAD_UA, gone, new_page, open_gallery, open_mac, prepare, wait_online
from e2e.test_ipad_away import make_app  # noqa: F401 —— 夹具
from e2e.test_pdf_paging import paper_pdf

PAIRED = {
    "name": "MacBook Pro.local",
    "here": True,
    "synced": 0,
    "seen": 0,
    "total": 0,
    "left": 0,
    "full": False,
    "downloads": True,
    "held": 0,
}


def tell(page, **state):
    """App 说配对变成了什么样。"""
    page.evaluate("(state) => { Object.assign(window.whiteboardApp, state); window.whiteboardApp.changed(); }", state)


def paired(**more):
    return {"own": False, "paired": {**PAIRED, "synced": time.time() - 5, **more}}


def open_app(browser, app, **state):
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.context.add_init_script(app.shim)
    page.context.add_init_script(f"window.whiteboardApp && Object.assign(window.whiteboardApp, {json.dumps(state)});")
    prepare(page)
    page.goto(app.url)
    wait_online(page)
    return page


def asked(page):
    return page.evaluate(
        "() => (window.__pairAsked || []).map(({ type, on }) => (on === undefined ? type : [type, on]))"
    )


def panel(page):
    page.locator("#status").click()
    return page.get_by_role("dialog", name="连接", exact=True)


def message(page, text):
    page.locator(".notice", has_text=text).wait_for()


def upload_doc(port, name):
    url = f"http://127.0.0.1:{port}/api/doc?name={quote(name)}.pdf"
    with urlopen(Request(url, data=paper_pdf(1), method="POST")) as reply:
        return json.loads(reply.read())["board"]["id"]


def rows(scope):
    return [text.replace("\n", " ") for text in scope.locator(".device-row, .more-row").all_inner_texts()]


def test_nothing_but_pairing_before_the_first_mac(browser, server, make_app):  # noqa: F811
    """还没有配对，用的是 iPad 自己的白板库：连接面板只有配对，不说已连接。"""
    port = server.port
    page = open_app(browser, make_app(port), own=True, paired=None)
    assert page.locator("#status").get_attribute("aria-label") == "未连接"
    shown = panel(page)
    assert rows(shown) == ["配对 Mac"]
    shown.get_by_role("button", name="配对 Mac").click()
    assert asked(page) == ["pair"]
    gone(page, ".panel-status")


def test_a_mac_that_is_not_paired_keeps_its_rows(browser, server, make_app):  # noqa: F811
    """直接连着一台没有配对的 Mac：原来的几行都在，多一行配对；设置里也有。"""
    port = server.port
    page = open_app(
        browser, make_app(port), own=False, paired=None, mac={"host": "studio.local", "port": port, "name": "Studio"}
    )
    found = rows(panel(page))
    assert "配对 Studio" in found and "换一台 Mac…" in found
    page.keyboard.press("Escape")
    open_gallery(page)
    page.locator(".gallery").get_by_role("button", name="设置", exact=True).click()
    settings = page.locator(".lib-settings")
    assert settings.locator(".settings-title").all_inner_texts()[:2] == ["已配对设备", "连接"]
    settings.get_by_role("button", name="配对 Studio").click()
    assert asked(page) == ["pair"]


def test_the_panel_follows_the_paired_mac(browser, server, make_app):  # noqa: F811
    """Mac 在时能前往；不在时写着上次同步和重试，图标也变了；它回来，开着的面板跟着变。"""
    port = server.port
    mac = open_mac(browser, port)
    page = open_app(browser, make_app(port), **paired())
    shown = panel(page)
    shown.get_by_role("button", name="前往").wait_for()
    assert rows(shown)[0].startswith("MacBook Pro")
    assert not shown.get_by_role("button", name="换一台 Mac…").count()

    tell(page, **paired(here=False))
    assert rows(shown) == ["MacBook Pro 上次同步 刚刚 重试"]
    assert page.locator("#status").get_attribute("aria-label") == "未连接"
    shown.get_by_role("button", name="重试").click()
    assert asked(page) == ["pairSync"]

    tell(page, **paired(here=False, held=2))
    assert rows(shown) == ["MacBook Pro 2 块白板未能同步 重试"]

    tell(page, **paired())
    shown.get_by_role("button", name="前往").wait_for()
    assert page.locator("#status").get_attribute("aria-label") == "已连接到 MacBook Pro"
    mac.context.close()


def test_the_library_counts_the_first_sync(browser, server, make_app):  # noqa: F811
    """刚配对：说一声，边栏里写着同步到第几块，同步完就没有了。"""
    port = server.port
    page = open_app(browser, make_app(port), own=True, paired=None)
    open_gallery(page)
    line = page.locator(".lib-sync")
    assert line.is_hidden()
    tell(page, own=False, paired={**PAIRED, "here": False, "seen": 32, "total": 240})
    page.evaluate("() => window.whiteboardApp.pairedNow()")
    message(page, "已与 MacBook Pro 配对")
    assert line.inner_text() == "正在同步 32 / 240"
    tell(page, **paired(seen=240, total=240))
    assert line.is_hidden()


@pytest.mark.parametrize("view", ["网格", "列表"])
def test_a_document_that_is_not_here_yet_says_so(browser, server, make_app, view):  # noqa: F811
    """Mac 不在，PDF 还没有下载：有标记，点了说明怎么办，不打开；别的照样打开。"""
    port = server.port
    app = make_app(port)
    doc = upload_doc(port, "期末复习讲义")
    here = upload_doc(port, "第三章")  # 最后导入的开着
    app.absent = {doc}
    page = open_app(browser, app, **paired(here=False))
    open_gallery(page)
    if view == "列表":
        page.click(".lib-view")
        page.click('.menu .menu-item:has-text("列表")')
    item = page.locator(f'.board-item[data-board="{doc}"]')
    item.get_by_role("img", name="未下载").wait_for()
    item.locator(".board-card").click()
    message(page, "连接 MacBook Pro 后可下载")
    assert page.evaluate("() => __t.board().id") == here
    assert page.locator(".gallery").is_visible()


def test_settings_manage_the_paired_mac(browser, server, make_app):  # noqa: F811
    """设置里：上次同步、移除、要不要自动下载、占多少空间、App 的版本。"""
    port = server.port
    page = open_app(browser, make_app(port), **paired(full=True, left=3))
    open_gallery(page)
    page.locator(".gallery").get_by_role("button", name="设置", exact=True).click()
    settings = page.locator(".lib-settings")
    assert settings.locator(".settings-title").all_inner_texts()[:3] == ["已配对设备", "PDF", "iPad App"]
    assert rows(settings)[0] == "MacBook Pro 上次同步 刚刚"
    settings.get_by_text("18 MB").wait_for()
    settings.get_by_text("iPad 储存空间不足").wait_for()

    settings.get_by_role("switch", name="自动下载 PDF").click()
    assert asked(page) == [["pairDownloads", False]]

    settings.get_by_role("button", name="MacBook Pro 的更多操作").click()
    page.get_by_role("menuitem", name="移除…").click()
    ask = page.get_by_role("alertdialog", name="移除 MacBook Pro")
    assert "两端的白板均会保留" in ask.inner_text()
    ask.get_by_role("button", name="取消").click()
    gone(page, ".dialog")
    assert asked(page) == [["pairDownloads", False]]
    settings.get_by_role("button", name="MacBook Pro 的更多操作").click()
    page.get_by_role("menuitem", name="移除…").click()
    ask.get_by_role("button", name="移除", exact=True).click()
    assert asked(page)[-1] == "pairRemove"


RELEASE = {"version": "1.4.0", "build": "20261221.091700", "ipa": True}
# 每画一帧记一次「更新」在不在；中间让 App 说几次同步有了变化
FRAMES = """async () => {
  const seen = [];
  for (let i = 0; i < 30; i += 1) {
    if (i % 5 === 0) window.whiteboardApp.changed();
    await new Promise(requestAnimationFrame);
    seen.push([...document.querySelectorAll(".lib-settings a")].filter((a) => a.textContent === "更新" && a.offsetWidth).length);
  }
  return seen;
}"""


@pytest.mark.parametrize("state", [paired(), {"own": False, "paired": None}], ids=["paired", "not-paired"])
def test_the_update_button_stays_while_syncing(browser, server, make_app, state):  # noqa: F811
    """同步一有变化设置就重画：版本旁边的「更新」一直在，不一闪一闪（用户 2026-12-28）。"""
    page = open_app(browser, make_app(server.port), **state)
    page.route("**/ipad/version", lambda route: route.fulfill(json=RELEASE))
    open_gallery(page)
    page.locator(".gallery").get_by_role("button", name="设置", exact=True).click()
    page.locator(".lib-settings").get_by_role("link", name="更新", exact=True).wait_for()
    # 之后的请求一直不回：回得快的机器上，同一帧里就补上了，看不出闪
    page.unroute("**/ipad/version")
    page.route("**/ipad/version", lambda route: None)
    seen = page.evaluate(FRAMES)
    assert min(seen) == max(seen) == 1, seen


def test_the_camera_app_hands_the_code_to_the_app(browser, server):
    """用系统相机扫了二维码，在 Safari 里打开：给一个打开 App 的按钮，码不留在地址里。"""
    port = server.port
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    prepare(page)
    page.goto(f"http://127.0.0.1:{port}/#pair=abc-DEF_123")
    wait_online(page)
    page.get_by_role("button", name="在白板 App 中打开").wait_for()
    assert "pair" not in page.url


def test_a_computer_has_no_app_to_open(browser, server):
    port = server.port
    page = new_page(browser)
    prepare(page)
    page.goto(f"http://127.0.0.1:{port}/#pair=abc")
    wait_online(page)
    assert "pair" not in page.url
    assert not page.get_by_role("button", name="在白板 App 中打开").count()
