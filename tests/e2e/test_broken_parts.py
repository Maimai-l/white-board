"""附属模块坏了，白板照样能打开、书写、同步、保存（docs/backlog/033-silent-data-loss.md 的 B3）。

坏有两种：文件取不到（服务端回 500），文件到了、建的时候抛错。以前哪一种都让整个页面起不来：取不到一个
脚本，浏览器一个都不跑；构造时抛错，后面的连接、画布都没建。坏掉的入口点了要有提示，不能没反应。
"""

from __future__ import annotations

import time

import pytest

from e2e.more import BUTTON as MORE_BUTTON
from e2e.screen import count, shot
from e2e.support import (
    IPAD_UA,
    TABLET_UA,
    draw,
    new_page,
    open_mac,
    reload,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import drop_pdf

BOARD = (300, 250, 900, 600)
LINE = [(400, 300), (480, 360), (560, 320), (640, 420)]
MAC_PARTS = [
    "ui-boards.js",
    "ui-settings.js",
    "mac-strip.js",
    "lasso.js",
    "text-tool.js",
    "mac-hover.js",
    "page-scrubber.js",
    "ui-export.js",
    "ui-import.js",
    "ui-feedback.js",
    "recorder.js",
]
IPAD_PARTS = [
    "ui-boards.js",
    "ui-settings.js",
    "ui-touch.js",
    "pkpicker.js",
    "ruler-view.js",
    "lasso.js",
    "text-tool.js",
    "ui-feedback.js",
]
THROW = " throw new Error('broken');"


def refuse(page, *files):
    """这些文件一直回 500。"""
    for file in files:
        page.route(f"**/static/js/{file}", lambda route: route.fulfill(status=500, body="broken"))


def throw_in(page, file, line):
    """文件取得到，里面 ``line`` 这一行后面抛错。"""

    def change(route):
        body = route.fetch().text()
        assert line in body
        route.fulfill(body=body.replace(line, line + THROW, 1), content_type="text/javascript")

    page.route(f"**/static/js/{file}", change)


def mac_page(browser):
    return new_page(browser, viewport=(1200, 800))


def ipad_page(browser, user_agent=IPAD_UA):
    return new_page(browser, user_agent=user_agent, touch=True)


def go(page, server, role="mac"):
    page.goto(f"http://127.0.0.1:{server.port}/?role={role}")
    wait_online(page, timeout=15_000)


def notice(page, text):
    page.locator(".notice", has_text=text).first.wait_for(timeout=5000)


def ink(page):
    return count(shot(page, BOARD))


def write_sync_and_keep(page, other):
    """写一笔：自己看得见，另一台设备收到，刷新之后还在。"""
    before = page.evaluate("() => __t.strokeCount()")
    draw(page, LINE)
    wait_strokes(page, before + 1)
    wait_strokes(other, before + 1)
    wait_delivered(page)
    assert ink(page) > 100
    reload(page)
    wait_strokes(page, before + 1)
    page.wait_for_function("() => !document.querySelector('.notice.leaving')")
    assert ink(page) > 100


def wait_log(caplog, *needles):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        if any(all(needle in record.getMessage() for needle in needles) for record in caplog.records):
            return
        time.sleep(0.05)
    raise AssertionError(f"日志里没有 {needles}：{[record.getMessage() for record in caplog.records]}")


# 这里的用例都故意让一部分载入不了或者抛错；载入不了时应用自己会在控制台报一条，见 parts.js
pytestmark = pytest.mark.page_errors("载入失败，别的照常", "建的时候出错，别的照常")


# ------------------------------------------------------------ 核心照常


@pytest.mark.webkit
def test_with_every_part_refused_the_mac_still_writes_syncs_and_keeps(browser, server, caplog):
    other = open_mac(browser, server.port)
    page = mac_page(browser)
    refuse(page, *MAC_PARTS)
    go(page, server)
    notice(page, "无法载入白板库")
    wait_log(caplog, "附属模块坏了", "lasso", "library")
    write_sync_and_keep(page, other)


@pytest.mark.webkit
def test_with_every_part_refused_the_ipad_still_writes_syncs_and_keeps(browser, server, caplog):
    other = open_mac(browser, server.port)
    page = ipad_page(browser)
    refuse(page, *IPAD_PARTS)
    go(page, server, "ipad")
    notice(page, "无法载入")
    # 笔具盘没有了，普通工具栏还在：能换工具
    page.click('#toolbar button[title="橡皮擦"]')
    page.click('#toolbar button[title="钢笔"]')
    write_sync_and_keep(page, other)


@pytest.mark.parametrize(
    ("file", "line"),
    [
        ("lasso.js", "    this.handler = this.claimHandler();"),
        ("text-tool.js", "    this.prefs = this.loadPrefs();"),
        ("mac-hover.js", "    lasso.svg.prepend(this.ring);"),
        ("mac-strip.js", '    this.note = el("span", { class: "strip-note" });'),
        ("page-scrubber.js", "    this.sheets = [];"),
        ("recorder.js", "    this.onChange = null;"),
        ("ui-feedback.js", "    this.notes = new Map();"),
    ],
)
def test_a_part_that_throws_while_being_built_leaves_the_rest_working(browser, server, caplog, file, line):
    other = open_mac(browser, server.port)
    page = mac_page(browser)
    throw_in(page, file, line)
    go(page, server)
    wait_log(caplog, "附属模块坏了", "broken")
    write_sync_and_keep(page, other)
    # 没坏的照常：白板库打得开
    page.click('button[aria-label="白板库"]')
    page.wait_for_selector(".gallery.library")


@pytest.mark.parametrize(
    ("file", "line"),
    [("ui-touch.js", '    this.cornerBack = this.may("manage");'), ("pkpicker.js", "      super._build();")],
)
def test_a_broken_ipad_frame_leaves_the_board_working(browser, server, caplog, file, line):
    """左上角一条和笔具盘是建界面时当场建的。"""
    other = open_mac(browser, server.port)
    page = ipad_page(browser)
    throw_in(page, file, line)
    go(page, server, "ipad")
    wait_log(caplog, "broken")
    if file == "pkpicker.js":
        notice(page, "无法载入笔具盘")
        page.click('#toolbar button[title="橡皮擦"]')
        page.click('#toolbar button[title="钢笔"]')
        assert page.locator("#pk-host").count() == 0
    write_sync_and_keep(page, other)


def test_a_file_lost_once_is_fetched_again(browser, server):
    """Wi-Fi 抖了一下，一个文件没取到：自己重新载入一次，不缺东西，也不提示。"""
    page = mac_page(browser)
    failures = []

    def once(route):
        if failures:
            route.continue_()
        else:
            failures.append(route.request.url)
            route.abort()

    page.route("**/static/js/lasso.js", once)
    go(page, server)
    assert failures
    page.click('button[aria-label="选择"]')
    page.wait_for_function("() => __t.tool() === 'lasso'")
    assert page.locator(".notice").count() == 0


# ------------------------------------------------------------ 坏掉的入口


def test_mac_entries_whose_part_is_missing_say_so(browser, server):
    page = mac_page(browser)
    refuse(page, *MAC_PARTS)
    go(page, server)
    page.locator(".notice").first.click()
    entries = [
        ('button[aria-label="白板库"]', "无法打开白板库"),
        ('button[aria-label="导出"]', "无法导出"),
        ('button[aria-label="白板设置"]', "无法打开白板设置"),
        ('button[aria-label="选择"]', "无法使用选择工具"),
        ('button[aria-label="文字"]', "无法使用文字工具"),
    ]
    for button, says in entries:
        page.click(button)
        notice(page, says)
        page.locator(".notice", has_text=says).click()
    # 用不了的工具不会停在手里
    assert page.locator('#toolbar .tool[aria-checked="true"]').get_attribute("aria-label") == "钢笔"
    page.keyboard.press("t")
    notice(page, "无法使用文字工具")


def test_tablet_entries_whose_part_is_missing_say_so(browser, make_server):
    """没有笔具盘的平板：「更多」和工具都在普通工具栏上。"""
    server = make_server(prepare=lambda config: config.remote_permissions.update(manage=True, export=True))
    page = ipad_page(browser, TABLET_UA)
    refuse(page, "ui-touch.js", "lasso.js")
    go(page, server, "ipad")
    page.locator(".notice").first.click()
    page.click('#toolbar button[title="更多"]')
    page.wait_for_selector(".panel:has-text('无法显示更多选项')")
    page.keyboard.press("Escape")
    page.click('#toolbar button[title="套索"]')
    notice(page, "无法使用套索")


@pytest.mark.parametrize("missing", ["ui-settings.js", "ui-touch.js", "lasso.js", "ruler-view.js", "ui-feedback.js"])
def test_ipad_picker_works_around_a_missing_part(browser, server, missing):
    page = ipad_page(browser)
    refuse(page, missing)
    go(page, server, "ipad")
    page.wait_for_selector("#pk-host .pk-picker")
    page.locator(".notice").first.click()
    if missing == "lasso.js":
        page.click('#pk-host button[aria-label="马克笔"]')
        page.click('#pk-host button[aria-label="套索"]')
        notice(page, "无法使用套索")
        # 笔具盘也回到原来那支，不是看着选了套索、写出来是马克笔
        page.wait_for_selector('#pk-host button[aria-label="马克笔"][aria-pressed="true"]')
    elif missing == "ruler-view.js":
        for _ in range(2):  # 第二次点还是打开，不是关掉
            page.click('#pk-host button[aria-label="尺子"]')
            notice(page, "无法显示尺子")
            page.locator(".notice", has_text="无法显示尺子").click()
            page.wait_for_selector(".notice", state="detached")
    elif missing == "ui-feedback.js":
        for entry, says in (("提交反馈…", "无法提交反馈"), ("拷贝最近的日志", "无法拷贝日志")):
            page.click(MORE_BUTTON)
            page.click(f'#pk-host .more-row:has-text("{entry}")')
            notice(page, says)
    else:
        page.click(MORE_BUTTON)
        shown = "无法显示更多选项" if missing == "ui-touch.js" else "形状识别"
        page.wait_for_selector(f"#pk-host .pk-pop[data-open]:has-text('{shown}')")
        assert "null" not in page.locator("#pk-host .pk-pop").inner_text()


@pytest.mark.page_errors("出错，别的照常")
@pytest.mark.parametrize(
    "file, line, button, says",
    [
        ("ui-boards.js", "  async openBoards(nav = null) {", "白板库", "无法打开白板库"),
        ("ui-boards.js", "  renderBoards({ opening = true } = {}) {", "白板库", "无法打开白板库"),
        ("ui-settings.js", "  openPanel(kind, anchor) {", "白板设置", "无法打开白板设置"),
        ("ui-settings.js", "    this.panel = state;", "白板设置", "无法打开白板设置"),
    ],
    ids=["library", "library-halfway", "settings", "settings-halfway"],
)
def test_an_entry_that_fails_when_clicked_says_so(browser, server, caplog, file, line, button, says):
    """载入时没事，点开才抛错（033 的 B36）：说一句打不开，不留半个面板，接着能写。"""
    page = mac_page(browser)
    throw_in(page, file, line)
    go(page, server)
    assert page.locator(".notice").count() == 0
    for _ in range(2):  # 再点一次也一样
        page.click(f'button[aria-label="{button}"]')
        notice(page, says)
        page.locator(".notice", has_text=says).click()
        page.wait_for_selector(".notice", state="detached")
    assert page.locator(".panel, .gallery").count() == 0
    wait_log(caplog, "附属模块坏了", "broken")
    draw(page, LINE, pointer_type="mouse")
    wait_strokes(page, 1)


def test_an_export_dialog_that_fails_to_open_says_so(browser, server, caplog):
    page = mac_page(browser)
    throw_in(page, "ui-export.js", "    this.host = host;")
    go(page, server)
    assert page.locator(".notice").count() == 0
    page.click('button[aria-label="导出"]')
    notice(page, "无法导出")
    wait_log(caplog, "附属模块坏了", "broken")


def test_an_import_dialog_that_fails_to_open_says_so_and_leaves_no_file_behind(browser, server):
    page = mac_page(browser)
    refuse(page, "ui-import.js")
    go(page, server)
    deleted = []
    page.on("request", lambda r: deleted.append(r.url) if r.method == "DELETE" else None)
    drop_pdf(page, "讲义.pdf", 3)
    notice(page, "无法打开 讲义.pdf")
    assert any("/api/doc/stage/" in url for url in deleted)


def test_text_is_not_lost_when_there_is_no_clipboard(browser, server):
    """剪贴板在套索那里，套索没载入时文字框的剪切不能把字删掉。"""
    page = mac_page(browser)
    refuse(page, "lasso.js")
    go(page, server)
    page.click('button[aria-label="文字"]')
    page.mouse.click(700, 300)
    page.wait_for_selector(".text-editor", state="visible")
    page.keyboard.type("牛顿第二定律")
    page.keyboard.press("Escape")
    wait_strokes(page, 1)
    before = ink(page)
    page.mouse.click(720, 310, button="right")
    page.click(".menu-item:has-text('剪切')")
    notice(page, "无法拷贝")
    wait_strokes(page, 1)
    assert before > 100
