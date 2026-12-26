"""Mac 上的白板没开、睡着了、中途退出时，页面不卡死（docs/backlog/027-offline-and-remote-sync.md）。

用户：「目前如果电脑没开 ipad 上就卡死。」页面和服务端之间隔着一道闸（gate.py），能模拟三种情况：
应用退出（拒绝连接）、连得上不回应、已有的连接变成半开（Mac 睡着时就是这样，谁也不会通知页面）。
"""

from __future__ import annotations

import pytest

from e2e.support import IPAD_UA, TABLET_UA, draw, new_page, open_mac, stroke_count, wait_online, wait_strokes
from e2e.test_doc_pages import drop_pdf, page_point, wait_doc

# 整个文件都在 WebKit 上再跑一遍（make webkit）
pytestmark = pytest.mark.webkit

LOST = "找不到 Mac"
# 从 Mac 没了到页面说出来：页面自己的时限（net.js 的 SILENCE_LIMIT、index.html 的 STALL）加几秒余地。
# 改之前 Chromium 要 80 秒，iPad 上的 WebKit 一直等不到
NOTICED = 20_000
# Mac 回来之后最多多久自动连上：一次连接的时限加最长的重试间隔
BACK = 12_000


def open_ipad(browser, port, user_agent=IPAD_UA):
    page = new_page(browser, user_agent=user_agent, touch=True)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def wait_lost(page, timeout=NOTICED):
    page.wait_for_selector(f"text={LOST}", timeout=timeout)


def start_loading(browser, gate):
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{gate.port}/?role=ipad", wait_until="commit")
    return page


# ----------------------------------------------------------- 页面到了一半


@pytest.mark.parametrize(
    "stuck_on", ["/static/js/app.js", "/static/css/base.css", "/inksync/pad.js", "/static/js/lasso.js"]
)
@pytest.mark.page_errors("载入失败，别的照常")
def test_a_page_that_stops_loading_halfway_says_so_and_comes_back_by_itself(browser, server, make_gate, stuck_on):
    """页面到了、脚本或样式没到，Mac 就睡着了：以前是一片空白，Mac 回来也不会好。"""
    gate = make_gate(server.port)
    gate.freeze_on = stuck_on
    page = start_loading(browser, gate)
    wait_lost(page)
    assert page.get_by_role("button", name="重试").is_visible()

    gate.restore()
    wait_online(page, timeout=BACK)
    page.wait_for_selector(f"text={LOST}", state="detached")
    draw(page, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(page, 1)


@pytest.mark.page_errors("载入失败，别的照常")
def test_a_page_whose_scripts_are_refused_says_so_and_retry_loads_it(browser, server, make_gate):
    """页面刚到，应用就退出了：脚本马上取不到。Mac 回来之后点「重试」马上载入。"""
    gate = make_gate(server.port)
    gate.freeze_on = "/static/js/app.js"
    page = start_loading(browser, gate)
    page.wait_for_function("() => window.whiteboardBoot && document.querySelector('script[type=module]')")
    gate.refuse()
    wait_lost(page, timeout=5000)  # 明确被拒绝，不用等时限

    gate.restore()
    page.get_by_role("button", name="重试").click()
    wait_online(page, timeout=5000)


# ----------------------------------------------------------- 开着的白板


def test_a_mac_that_goes_silent_is_noticed_and_the_ink_is_sent_when_it_is_back(browser, server, make_gate):
    """Mac 睡着：连接不报错也不断开。页面自己发现，照常能写，Mac 回来自动连上、补发。"""
    gate = make_gate(server.port)
    mac = open_mac(browser, server.port)
    page = open_ipad(browser, gate.port)
    draw(page, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(mac, 1)

    gate.freeze()
    draw(page, [(300, 400), (360, 440), (430, 400)])  # 页面还不知道断了
    wait_lost(page)
    draw(page, [(300, 500), (360, 540), (430, 500)])  # 知道断了，照样能写
    wait_strokes(page, 3)
    assert stroke_count(mac) == 1

    gate.restore()
    wait_strokes(mac, 3, timeout=BACK)
    wait_strokes(page, 3)
    page.wait_for_function("() => whiteboard.net.outbox.length === 0")


def test_it_connects_soon_after_the_mac_is_back_even_in_the_middle_of_an_attempt(browser, server, make_gate):
    """重连的那一下正好没有回音：浏览器要等一到四分钟才放弃，以前 Mac 早回来了 iPad 还没连上。"""
    gate = make_gate(server.port)
    mac = open_mac(browser, server.port)
    page = open_ipad(browser, gate.port)
    gate.freeze()
    wait_lost(page)
    hanging = "() => whiteboard.net.ws && whiteboard.net.ws.readyState === WebSocket.CONNECTING"
    page.wait_for_function(hanging, timeout=5000)
    gate.restore()
    wait_online(page, timeout=BACK)
    draw(page, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(mac, 1)


def test_quitting_the_app_shows_a_message_and_a_retry_button(browser, server, make_gate):
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port)
    gate.refuse()
    wait_lost(page, timeout=6000)
    page.click('button[aria-label="未连接"]')
    retry = page.locator(".panel-status").get_by_role("button", name="重试")
    assert retry.is_visible()
    gate.restore()
    retry.click()
    wait_online(page, timeout=BACK)
    retry.wait_for(state="detached")
    assert page.locator('button[aria-label^="已连接到"]').is_visible()


def test_things_only_the_mac_can_do_say_the_mac_is_missing(browser, make_server, make_gate):
    """断线时在白板库里新建、切换：以前点了没有任何反应。"""
    server = make_server(prepare=lambda config: config.remote_permissions.update(manage=True))
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port, TABLET_UA)
    gate.refuse()
    wait_lost(page, timeout=6000)
    page.locator(".notice").click()  # 点掉断线时的那一条
    page.wait_for_selector(".notice", state="detached")
    page.click('button[aria-label="白板库"]')
    page.click(".lib-new")
    page.click('.kind-tile:has-text("向下延伸")')
    wait_lost(page, timeout=3000)


def test_pages_turned_while_the_mac_is_gone_get_their_picture_when_it_is_back(browser, server, make_gate):
    """文档白板断线时照样能翻页；没取到的页图在连上之后补取，不用重新打开。"""
    gate = make_gate(server.port)
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", 8)
    mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    page = open_ipad(browser, gate.port)
    page.wait_for_function("() => whiteboard.state.layers.filter((l) => l.sheet).length === 8")

    has_picture = "(index) => !!whiteboard.renderer.images.get(index)"
    page_point(page, 0)
    page.wait_for_function(has_picture, arg=0)
    gate.freeze()
    page_point(page, 6)
    page.wait_for_function("() => whiteboard.renderer.images.entries.has(6)")
    wait_lost(page)
    draw(page, [(500, 300), (560, 340), (630, 300)])
    wait_strokes(page, 1)
    assert not page.evaluate(has_picture, 6)

    gate.restore()
    page.wait_for_function(has_picture, arg=6, timeout=BACK)
    wait_strokes(mac, 1)


def test_a_board_that_should_reload_waits_until_the_mac_answers(browser, server, make_gate):
    """Mac 换了新版本，页面要重新载入，这时 Mac 又没了：开着的白板留着，不换成一页打不开。"""
    gate = make_gate(server.port)
    page = open_ipad(browser, gate.port)
    page.evaluate("() => { window.__same = true; }")
    gate.freeze()
    gate.requests.clear()
    page.evaluate("() => whiteboard.emit('outdated', { server: 'newer' })")
    wait_lost(page)
    assert page.evaluate("() => window.__same") is True
    draw(page, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(page, 1)
    gate.restore()
    page.wait_for_function("() => !window.__same", timeout=BACK)
    wait_online(page)
    wait_strokes(page, 1)
