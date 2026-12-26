"""提交反馈和拷贝日志的界面（docs/backlog/030-feedback-and-logs.md 的「验收」）。

像用户一样点、打字，看页面上的提示、设置里的列表，和假的 GitHub（tests/fake_github.py）收到了什么。
iPad 的页面带着转发头，服务端不把它当成这台 Mac 自己的。
"""

from __future__ import annotations

import io
import logging
import logging.handlers
import re
import threading
import time

import pytest
from PIL import Image

from e2e.more import close_more, open_more
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    draw,
    go_offline,
    go_online,
    new_page,
    open_gallery,
    open_mac,
    prepare,
    wait_online,
    wait_strokes,
)
from e2e.ui_check import mac_window
from fake_github import CODE, TOKEN, FakeGitHub
from whiteboard import capture, feedback, ghsend, resources

FAR = {"X-Forwarded-For": "192.0.2.7"}
DIALOG = ".feedback-dialog"
LOG_NAME = "最近 30 分钟的日志"
SENDING, SENT = "正在提交反馈", "已提交反馈"
WHEN_ONLINE, WHEN_LOGGED_IN, WHEN_CONNECTED = "联网后自动提交", "登录 GitHub 后自动提交", "连上 Mac 后自动提交"


def picture(size=(900, 600), color=(20, 90, 200)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


MAC_WINDOW = picture()


@pytest.fixture
def github(tmp_path, monkeypatch):
    with FakeGitHub(tmp_path / "github") as github:
        monkeypatch.setenv(ghsend.GH_ENV, github.gh)
        monkeypatch.setattr(feedback, "RETRY_AFTER", (0.2,))
        monkeypatch.setattr(feedback, "GLANCE", 0.1)
        yield github


@pytest.fixture(autouse=True)
def logfile(tmp_path):
    """应用自己写的日志文件，和打包运行时一样。"""
    root = logging.getLogger()
    path = tmp_path / "Whiteboard.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=1 << 20, backupCount=2, encoding="utf-8")
    handler.setFormatter(resources.log_formatter())
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield path
    root.removeHandler(handler)
    root.setLevel(level)
    handler.close()


def write_log(path, seconds_ago, text):
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - seconds_ago))
    with path.open("a", encoding="utf-8") as out:
        out.write(f"{stamp} INFO    whiteboard: {text}\n")


@pytest.fixture
def window(monkeypatch):
    """Mac 窗口的截图：``window["png"]`` 是它现在的样子，``window["taken"]`` 截的那一刻调用。"""
    now = {"png": MAC_WINDOW, "taken": lambda: None}

    def take():
        now["taken"]()
        return now["png"]

    monkeypatch.setattr(capture, "window_png", take)
    return now


@pytest.fixture
def start(make_server, github, window):
    return lambda port=None: make_server(port=port)


def mac(browser, port):
    return mac_window(browser, port, (1200, 800))


def ipad(browser, port):
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.set_extra_http_headers(FAR)
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    return page


def notice(page, text):
    return page.locator(".notice:not(.leaving)", has_text=text)


def notices(page):
    return page.locator(".notice:not(.leaving)").all_inner_texts()


def settings(page):
    open_gallery(page)
    page.click(f'{LIBRARY} .lib-nav:has-text("设置")')
    return page.locator(".lib-settings .settings-section", has=page.get_by_role("heading", name="反馈", exact=True))


def open_dialog(page):
    """打开提交窗口：Mac 从白板库的设置，iPad 从笔具盘的「…」。"""
    if page.locator("#topbar").count():
        group = page.locator(".lib-settings")
        (settings(page) if not group.count() else group).get_by_role("button", name="提交反馈…").click()
    else:
        open_more(page).get_by_role("button", name="提交反馈…").click()
    page.wait_for_selector(DIALOG)
    return page.locator(DIALOG)


def submit(page, text, untick=()):
    dialog = open_dialog(page)
    dialog.get_by_label("反馈内容").fill(text)
    for name in untick:
        dialog.get_by_role("checkbox", name=name).uncheck()
    dialog.get_by_role("button", name="提交", exact=True).click()
    page.wait_for_selector(DIALOG, state="detached")


def eventually(condition, what, timeout=20):
    end = time.monotonic() + timeout
    while not (value := condition()):
        assert time.monotonic() < end, f"等不到：{what}"
        time.sleep(0.02)
    return value


def only(github):
    """分支上只有一份反馈，评论也只有一条：它的文件。"""
    eventually(lambda: github.comments, "评论")
    ((folder, files),) = github.folders().items()
    (comment,) = github.comments
    assert comment.startswith(f"`{folder}/`")
    return files


def size_of(png):
    return Image.open(io.BytesIO(png)).size


# ------------------------------------------------------------------- 正常提交


def test_a_report_from_the_mac(browser, start, github, logfile):
    write_log(logfile, 300, "五分钟以前的一行")
    page = mac(browser, start().port)
    github.held["look"] = threading.Event()
    submit(page, "写字时卡住了\n第二行")
    notice(page, SENDING).wait_for()
    page.evaluate(
        "(text) => { [...document.querySelectorAll('.notice')].find((n) => n.innerText === text).same = 1 }", SENDING
    )
    github.held.pop("look").set()
    notice(page, SENT).wait_for()
    assert page.evaluate("() => document.querySelector('.notice:not(.leaving)').same") == 1, "同一条提示原地变化"
    notice(page, SENT).wait_for(state="detached", timeout=10_000)
    files = only(github)
    assert files["report.md"].decode().startswith("写字时卡住了\n第二行\n")
    assert "五分钟以前的一行" in files["log.txt"].decode()
    assert files["screen.png"] == MAC_WINDOW
    # 发出去的不留在列表里，写过的字也不留
    assert page.locator(".feedback-waiting").count() == 0
    assert open_dialog(page).get_by_label("反馈内容").input_value() == ""


@pytest.mark.webkit
def test_a_report_from_the_ipad(browser, start, github):
    page = ipad(browser, start().port)
    draw(page, [(300, 300), (420, 360), (520, 300)])
    wait_strokes(page, 1)
    submit(page, "笔迹断了")
    notice(page, SENT).wait_for()
    files = only(github)
    report = files["report.md"].decode()
    assert report.startswith("笔迹断了\n") and "- 设备：iPad" in report and "1 笔" in report
    assert "log.txt" in files
    # 截的是画布：有刚写的那一笔，没有提交窗口
    shot = Image.open(io.BytesIO(files["screen.png"])).convert("L")
    assert shot.width == page.viewport_size["width"]
    assert 100 < sum(shot.histogram()[:90]) < 20_000


@pytest.mark.parametrize(("name", "file"), [("屏幕截图", "screen.png"), (LOG_NAME, "log.txt")])
def test_what_is_unticked_is_not_sent(browser, start, github, name, file):
    page = mac(browser, start().port)
    submit(page, "只要一样", untick=[name])
    assert set(only(github)) == {"report.md", "log.txt", "screen.png"} - {file}


def test_no_screenshot_no_row(browser, start, github, window):
    """截不到窗口时没有截图那一行，照样能提交。"""
    window["png"] = None
    page = mac(browser, start().port)
    dialog = open_dialog(page)
    assert dialog.get_by_role("checkbox").count() == 1
    dialog.get_by_label("反馈内容").fill("没有图")
    dialog.get_by_role("button", name="提交", exact=True).click()
    assert set(only(github)) == {"report.md", "log.txt"}


# ------------------------------------------------------------------- 提交窗口


@pytest.mark.webkit
def test_the_dialog_keeps_what_was_written(browser, start, github):
    page = ipad(browser, start().port)
    dialog = open_dialog(page)
    button = dialog.get_by_role("button", name="提交", exact=True)
    assert button.is_disabled(), "没写字不能提交"
    words = dialog.get_by_label("反馈内容")
    words.fill("  \n ")
    assert button.is_disabled(), "只有空白也算没写"
    words.fill("写到一半")
    assert button.is_enabled()
    dialog.get_by_role("checkbox", name=LOG_NAME).uncheck()
    dialog.get_by_role("button", name="取消").click()
    page.wait_for_selector(DIALOG, state="detached")
    dialog = open_dialog(page)
    assert dialog.get_by_label("反馈内容").input_value() == "写到一半"
    assert not dialog.get_by_role("checkbox", name=LOG_NAME).is_checked()
    page.keyboard.press("Escape")
    page.wait_for_selector(DIALOG, state="detached")
    # 页面重新载入（应用重新打开）之后也还在
    page.reload()
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    page.wait_for_function(
        "() => new Promise((done) => { const r = indexedDB.open('whiteboard-feedback'); r.onsuccess = () => { r.result.close(); done(true); }; })"
    )
    dialog = open_dialog(page)
    page.wait_for_function("() => document.querySelector('.feedback-dialog textarea').value === '写到一半'")
    assert not github.requests


@pytest.mark.webkit
def test_choosing_a_word_with_return_does_not_submit(browser, start, github):
    """输入法选词的回车、取消组字的 Esc 都不关窗口、不提交；平常的回车是换行。"""
    page = ipad(browser, start().port)
    words = open_dialog(page).get_by_label("反馈内容")
    words.fill("写字时")
    for key in ("Enter", "Escape"):
        words.evaluate(
            """(node, key) => { for (const extra of [{ isComposing: true }, { keyCode: 229 }])
                 node.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...extra })); }""",
            key,
        )
    words.press("End")
    words.press("Enter")
    words.press_sequentially("abc")
    assert words.input_value() == "写字时\nabc"
    assert page.locator(DIALOG).is_visible() and not notices(page)


@pytest.mark.webkit
def test_the_screenshot_can_be_enlarged(browser, start):
    page = ipad(browser, start().port)
    dialog = open_dialog(page)
    page.wait_for_function("() => document.querySelector('.feedback-thumb img')?.naturalWidth > 0")
    small = dialog.locator(".feedback-thumb img").bounding_box()
    dialog.get_by_role("button", name="放大屏幕截图").click()
    large = page.get_by_role("dialog", name="屏幕截图").locator("img")
    assert large.bounding_box()["width"] > small["width"] * 8
    page.keyboard.press("Escape")
    large.wait_for(state="detached")
    assert dialog.is_visible(), "Esc 只关放大的图"
    dialog.get_by_role("button", name="放大屏幕截图").click()
    page.mouse.click(20, 20)
    large.wait_for(state="detached")
    assert dialog.is_visible()


def test_the_mac_screenshot_is_taken_before_the_dialog_opens(browser, start, window):
    seen = []
    page = mac(browser, start().port)
    page.expose_function("__opened", lambda: seen.append("dialog"))
    page.evaluate(
        "() => new MutationObserver(() => document.querySelector('.feedback-dialog') && __opened())"
        ".observe(document.body, { childList: true, subtree: true })"
    )

    window["taken"] = lambda: seen.append("screen")
    open_dialog(page)
    eventually(lambda: (page.evaluate("() => 1"), "dialog" in seen)[1], "窗口打开")
    assert seen[0] == "screen"


# ------------------------------------------------------------------- 发不出去


def test_offline_it_waits_in_the_list_and_survives_a_restart(browser, start, github):
    github.online = False
    server = start()
    page = mac(browser, server.port)
    submit(page, "第一行\n第二行")
    notice(page, WHEN_ONLINE).wait_for()
    row = page.locator(".feedback-waiting")
    row.wait_for()
    assert row.inner_text().split("\n") == ["第一行", "等待网络"]

    server.stop()
    page.context.close()
    page = mac(browser, start(server.port).port)
    settings(page)
    page.locator(".feedback-waiting", has_text="第一行").wait_for()
    assert not github.folders()
    github.online = True
    page.wait_for_selector(".feedback-waiting", state="detached")
    assert only(github)["report.md"].decode().startswith("第一行")
    assert not notice(page, SENT).count(), "已经说过联网后自动提交，发出去不再提示"


def test_when_only_the_comment_failed_only_the_comment_is_sent_again(browser, start, github):
    github.failing["comment"] = 502
    page = mac(browser, start().port)
    submit(page, "评论失败")
    notice(page, WHEN_ONLINE).wait_for()
    assert len(github.folders()) == 1 and not github.comments
    github.failing.clear()
    page.wait_for_selector(".feedback-waiting", state="detached")
    only(github)


def test_one_that_cannot_be_sent_does_not_hold_up_the_others(browser, start, github):
    page = mac(browser, start().port)
    github.held["blob"] = threading.Event()
    submit(page, "卡住的一份")
    notice(page, SENDING).wait_for()
    eventually(lambda: "blob" in github.requests, "第一份开始发")
    stuck = github.held.pop("blob")
    submit(page, "后面的一份")
    notice(page, SENT).wait_for()
    assert len(github.comments) == 1 and "后面的一份" in github.comments[0]
    stuck.set()
    eventually(lambda: len(github.comments) == 2, "第一份也送到")


# ------------------------------------------------------------------- 登录


LOGIN = ".feedback-login"


def login_from_the_list(page):
    page.locator(".feedback-waiting").get_by_role("button", name="登录…").click()
    return page.locator(LOGIN)


def opened(page):
    """Mac 窗口交给系统浏览器打开的网址。"""
    return page.evaluate("() => (window.__asked.open_external || []).map(([url]) => url)")


def buttons(dialog):
    return dialog.get_by_role("button").all_inner_texts()


def test_logging_in_sends_what_was_waiting(browser, start, github, logfile):
    github.logged_in = False
    port = start().port
    page, tablet = mac(browser, port), ipad(browser, port)
    settings(page)
    submit(tablet, "从平板交的")
    # iPad 上同一句，没有按钮；按钮在 Mac 的提示和列表里
    notice(tablet, WHEN_LOGGED_IN).wait_for()
    assert notice(tablet, WHEN_LOGGED_IN).get_by_role("button").count() == 0
    asked = notice(page, WHEN_LOGGED_IN)
    asked.wait_for()
    row = page.locator(".feedback-waiting", has_text="从平板交的")
    assert row.get_by_role("button").inner_text() == "登录…"
    asked.get_by_role("button", name="登录…").click()
    dialog = page.get_by_role("dialog", name="登录 GitHub")
    dialog.get_by_text(CODE).wait_for()
    assert dialog.get_by_text("在 GitHub 网页中输入验证码").is_visible()
    assert buttons(dialog) == ["取消", "拷贝并打开 GitHub"]
    # 一个按钮做两件事，然后同一个窗口等着
    page.evaluate(
        "() => { window.copied = []; addEventListener('copy', () => window.copied.push(`${getSelection()}`)); }"
    )
    dialog.get_by_role("button", name="拷贝并打开 GitHub").click()
    dialog.get_by_text("正在等待登录…").wait_for()
    assert page.evaluate("() => window.copied") == [CODE]
    (url,) = opened(page)
    assert "/login/device" in url
    assert dialog.get_by_text(CODE).is_visible()
    assert buttons(dialog) == ["取消", "重新打开 GitHub"]
    dialog.get_by_role("button", name="重新打开 GitHub").click()
    assert opened(page) == [url, url]
    github.approve_login()
    dialog.wait_for(state="detached")
    notice(page, "已登录 GitHub").wait_for()
    row.wait_for(state="detached")
    only(github)
    assert not notice(page, SENT).count() and not notice(tablet, SENT).count()
    assert not notice(tablet, "已登录 GitHub").count()
    asked.wait_for(state="detached")
    for one in (page, tablet):
        assert TOKEN not in one.content()
    assert TOKEN not in logfile.read_text("utf-8")


def test_cancelling_the_login_only_closes_the_window(browser, start, github):
    github.logged_in = False
    page = mac(browser, start().port)
    submit(page, "登录失效")
    dialog = login_from_the_list(page)
    dialog.get_by_text(CODE).wait_for()
    dialog.get_by_role("button", name="取消").click()
    dialog.wait_for(state="detached")
    waiting = page.locator(".feedback-waiting", has_text="登录失效")
    assert waiting.is_visible()
    # 验证码还有效：关了窗口以后在网页上做完，照样发出去
    github.approve_login()
    notice(page, "已登录 GitHub").wait_for()
    waiting.wait_for(state="detached")
    only(github)


def test_a_login_that_was_not_finished(browser, start, github):
    github.logged_in = False
    page = mac(browser, start().port)
    submit(page, "登录失效")
    dialog = login_from_the_list(page)
    dialog.get_by_role("button", name="拷贝并打开 GitHub").click()
    dialog.get_by_text("正在等待登录…").wait_for()
    github.approve_login(ok=False)
    dialog.get_by_role("heading", name="登录未完成").wait_for()
    assert dialog.get_by_text("验证码已失效").is_visible()
    assert not dialog.get_by_text(CODE).count()
    assert buttons(dialog) == ["取消", "重新登录"]
    assert page.locator(".feedback-waiting").count() == 1
    dialog.get_by_role("button", name="重新登录").click()
    dialog.get_by_text(CODE).wait_for()
    github.approve_login()
    dialog.wait_for(state="detached")
    only(github)


def test_login_without_the_github_cli(browser, start, github, monkeypatch, tmp_path):
    github.logged_in = False
    page = mac(browser, start().port)
    submit(page, "没有装")
    page.locator(".feedback-waiting").get_by_role("button", name="登录…").wait_for()
    monkeypatch.setenv(ghsend.GH_ENV, str(tmp_path / "没有这个文件"))
    dialog = login_from_the_list(page)
    dialog.get_by_role("heading", name="需要安装 GitHub CLI").wait_for()
    assert dialog.get_by_text("安装后重新登录").is_visible()
    assert buttons(dialog) == ["取消", "下载"]
    dialog.get_by_role("button", name="下载").click()
    assert opened(page) == ["https://cli.github.com"]
    page.keyboard.press("Escape")
    dialog.wait_for(state="detached")
    assert page.locator(".feedback-waiting").count() == 1


def test_login_without_a_network(browser, start, github):
    github.logged_in = False
    page = mac(browser, start().port)
    submit(page, "没有网络")
    page.route("**/api/feedback/login?*", lambda route: route.fulfill(status=503, json={"error": "network"}))
    dialog = login_from_the_list(page)
    dialog.get_by_role("heading", name="无法连接 GitHub").wait_for()
    assert dialog.get_by_text("检查网络连接后重试").is_visible()
    assert buttons(dialog) == ["取消", "重试"]
    page.unroute("**/api/feedback/login?*")
    dialog.get_by_role("button", name="重试").click()
    dialog.get_by_text(CODE).wait_for()


# ------------------------------------------------------------------- 没有存下


REFUSALS = [
    (507, "full", "Mac 存储空间不足"),
    (500, "unwritable", "无法存储反馈"),
    (429, "too-many", "待提交的反馈已达 50 份"),
]


@pytest.mark.webkit
@pytest.mark.parametrize("device", [mac, ipad])
@pytest.mark.parametrize(("status", "reason", "says"), REFUSALS)
def test_when_the_mac_cannot_save_it_the_window_stays(browser, start, github, device, status, reason, says):
    page = device(browser, start().port)
    page.route("**/api/feedback?*", lambda route: route.fulfill(status=status, json={"error": reason}))
    dialog = open_dialog(page)
    dialog.get_by_label("反馈内容").fill("别丢了")
    dialog.get_by_role("checkbox", name=LOG_NAME).uncheck()
    send = dialog.get_by_role("button", name="提交", exact=True)
    send.click()
    why = dialog.get_by_role("alert")
    why.get_by_text(says, exact=True).wait_for()
    assert notices(page) == []
    assert dialog.get_by_label("反馈内容").input_value() == "别丢了"
    assert not dialog.get_by_role("checkbox", name=LOG_NAME).is_checked()
    at, button, rows = why.bounding_box(), send.bounding_box(), dialog.locator(".feedback-ticks").bounding_box()
    if device is mac:
        assert at["x"] < button["x"] and at["y"] < button["y"] + button["height"] / 2 < at["y"] + at["height"]
    else:
        assert at["y"] >= rows["y"] + rows["height"]
    page.unroute("**/api/feedback?*")
    send.click()
    page.wait_for_selector(DIALOG, state="detached")
    assert only(github)["report.md"].decode().startswith("别丢了")


# ------------------------------------------------------------------- iPad 没有连着 Mac


@pytest.mark.webkit
def test_on_the_ipad_without_the_mac_it_waits_for_the_mac(browser, start, github, logfile):
    page = ipad(browser, start().port)
    write_log(logfile, 29 * 60, "交的时候还算最近的一行")
    go_offline(page)
    # 没连上时拷贝日志是灰的
    assert open_more(page).get_by_role("button", name="拷贝最近的日志").is_disabled()
    close_more(page)
    page.evaluate(
        "() => { const now = Date.now; let skew = 0; Date.now = () => now() + skew; window.later = (ms) => (skew = ms); }"
    )
    submit(page, "断开时写的")
    notice(page, WHEN_CONNECTED).wait_for()
    page.evaluate("() => later(5 * 60 * 1000)")  # 过了五分钟才连上
    go_online(page)
    files = only(github)
    assert files["report.md"].decode().startswith("断开时写的")
    submitted = re.search(r"时间：(.+)", files["report.md"].decode()).group(1)
    age = time.time() - time.mktime(time.strptime(submitted, "%Y-%m-%d %H:%M:%S"))
    assert 290 < age < 400, "记的是提交的时间"
    assert "交的时候还算最近的一行" in files["log.txt"].decode(), "日志是提交那时之前的 30 分钟"
    assert size_of(files["screen.png"])[0] > 500
    notice(page, WHEN_CONNECTED).wait_for(state="detached")
    assert not notices(page), "已经说过的不再提示"


@pytest.mark.webkit
def test_ink_and_a_report_both_survive_closing_the_page(browser, start, github, make_gate):
    """Mac 退出时写的笔迹和交的反馈都存在 iPad 上，页面关了再打开，两样都到，各一份。"""
    gate = make_gate(start().port)
    page = ipad(browser, gate.port)
    gate.refuse()
    page.wait_for_function("() => __t.offline()")
    draw(page, [(300, 300), (420, 360), (520, 300)])
    wait_strokes(page, 1)
    submit(page, "页面关掉也要在")
    notice(page, WHEN_CONNECTED).wait_for()
    assert page.wait_for_function("async () => (await __t.savedUnsent()) === 1")
    context = page.context
    page.close()
    assert not github.requests
    gate.restore()
    again = prepare(context.new_page())
    again.set_extra_http_headers(FAR)
    again.goto(f"http://127.0.0.1:{gate.port}/?role=ipad")
    wait_online(again, timeout=15_000)
    files = only(github)
    assert files["report.md"].decode().startswith("页面关掉也要在") and "screen.png" in files
    other = mac(browser, gate.port)
    wait_strokes(other, 1)


def test_a_mac_that_stops_answering(browser, start, github, make_gate):
    """连接看着还在、其实已经没有回音：窗口照样马上关，等页面发现断了，提示变成连上以后再交。只交一份。"""
    gate = make_gate(start().port)
    page = ipad(browser, gate.port)
    dialog = open_dialog(page)
    dialog.get_by_label("反馈内容").fill("Mac 睡着了")
    gate.freeze()
    dialog.get_by_role("button", name="提交", exact=True).click()
    page.wait_for_selector(DIALOG, state="detached", timeout=3000)
    notice(page, SENDING).wait_for()
    notice(page, WHEN_CONNECTED).wait_for(timeout=30_000)
    gate.restore()
    only(github)
    page.wait_for_function("() => __t.joined()", timeout=15_000)
    page.reload()
    wait_online(page)
    assert len(github.folders()) == len(github.comments) == 1


def test_a_lost_answer_does_not_make_a_second_report(browser, start, github):
    """Mac 收下了、返回丢在路上：同一个编号再交一次，还是一份。"""
    page = ipad(browser, start().port)
    lost = []

    def drop(route):
        if route.request.method == "POST" and not lost:
            lost.append(route.fetch().status)
            route.abort()
        else:
            route.continue_()

    page.route("**/api/feedback?*", drop)
    submit(page, "只要一份")
    files = only(github)
    assert lost == [200] and files["report.md"].decode().startswith("只要一份")
    page.wait_for_function(
        """() => new Promise((done) => { const open = indexedDB.open('whiteboard-feedback'); open.onsuccess = () => {
             const get = open.result.transaction('items').objectStore('items').count();
             get.onsuccess = () => { open.result.close(); done(get.result === 0); }; }; })""",
        polling=100,
    )
    assert len(github.folders()) == len(github.comments) == 1


# 这台设备上还能存这么多字节：超过的那次写入整个退掉，和浏览器的配额用完时一样。
# 调试接口的 Storage.overrideQuotaForOrigin 拦不住 IndexedDB（Chromium 159 上试过），所以在页面里数
ALMOST_FULL = """(free) => {
  const sizes = new Map();
  const size = (value) => value instanceof ArrayBuffer ? value.byteLength
    : ArrayBuffer.isView(value) ? value.byteLength
    : value && typeof value === 'object' ? Object.values(value).reduce((sum, one) => sum + size(one), 0)
    : typeof value === 'string' ? value.length * 2 : 8;
  const name = (store, key) => `${store.transaction.db.name}/${store.name}/${key}`;
  const { put, delete: remove } = IDBObjectStore.prototype;
  IDBObjectStore.prototype.put = function (value, ...key) {
    sizes.set(name(this, key[0] ?? value[this.keyPath]), size(value));
    const request = put.call(this, value, ...key);
    if ([...sizes.values()].reduce((a, b) => a + b, 0) > free) {
      sizes.delete(name(this, key[0] ?? value[this.keyPath]));
      this.transaction.abort();
    }
    return request;
  };
  IDBObjectStore.prototype.delete = function (key) {
    sizes.delete(name(this, key));
    return remove.call(this, key);
  };
}"""


def test_a_full_device_keeps_the_words_and_leaves_room_for_ink(browser, start, github):
    """这台设备的存储空间快满了：反馈不存截图，留出地方给还没同步的笔迹。"""
    page = ipad(browser, start().port)
    draw(page, [(300, 300), (420, 360), (520, 300)])
    wait_strokes(page, 1)
    page.evaluate(ALMOST_FULL, 1 << 20)
    go_offline(page)
    submit(page, "空间不足")
    notice(page, WHEN_CONNECTED).wait_for()
    assert "未保留截图" in notices(page)[0]
    draw(page, [(300, 500), (420, 560), (520, 500)])
    wait_strokes(page, 2)
    page.wait_for_function("async () => (await __t.savedUnsent()) === 1")
    # 页面没了也还在
    context, port = page.context, page.evaluate("() => location.port")
    page.close()
    context.set_offline(False)
    again = prepare(context.new_page())
    again.set_extra_http_headers(FAR)
    again.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(again)
    wait_strokes(again, 2)
    assert set(only(github)) == {"report.md", "log.txt"}


# ------------------------------------------------------------------- 拷贝日志


def pasted(page):
    """剪贴板里的文字：像用户一样粘贴到提交窗口的输入框里看。"""
    dialog = page.locator(DIALOG)
    if not dialog.count():
        dialog = open_dialog(page)
    words = dialog.get_by_label("反馈内容")
    words.fill("")
    words.press("ControlOrMeta+v")
    page.wait_for_function("() => document.querySelector('.feedback-dialog textarea').value")
    return words.input_value()


@pytest.mark.webkit
def test_copying_the_log_on_the_ipad(browser, start, logfile):
    write_log(logfile, 40 * 60, "四十分钟以前的一行")
    write_log(logfile, 300, "五分钟以前的一行")
    port = start().port
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.set_extra_http_headers(FAR)
    # 白板在 iPad 上是 http 地址，没有 navigator.clipboard
    page.add_init_script("Object.defineProperty(navigator, 'clipboard', { value: undefined })")
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    page.wait_for_selector("#pk-host .pk-picker", timeout=20000)
    row = open_more(page).get_by_role("button", name="拷贝最近的日志")
    row.click()
    notice(page, "已拷贝最近的日志").wait_for()
    text = pasted(page)
    for words in ("版本：", "设备：iPad", "白板：白板，0 笔", "五分钟以前的一行"):
        assert words in text
    assert "四十分钟以前的一行" not in text


def test_copying_the_log_from_the_mac_settings(browser, start, logfile):
    write_log(logfile, 40 * 60, "四十分钟以前的一行")
    write_log(logfile, 300, "五分钟以前的一行")
    port = start().port
    # Mac 应用的窗口由应用自己拷（NativeApi.copy_log，见 tests/test_appmenu.py）
    page = mac(browser, port)
    settings(page).get_by_role("button", name="拷贝").click()
    notice(page, "已拷贝最近的日志").wait_for()
    assert page.evaluate("() => window.__asked.copy_log.length") == 1
    # 在 Mac 上用浏览器打开的，由页面拷
    page = open_mac(browser, port)
    settings(page).get_by_role("button", name="拷贝").click()
    notice(page, "已拷贝最近的日志").wait_for()
    text = pasted(page)
    assert "设备：Mac" in text and "五分钟以前的一行" in text and "四十分钟以前的一行" not in text


@pytest.mark.webkit
def test_the_log_row_follows_the_connection(browser, start):
    """开着「更多」时断开、连上，那一行当场变灰、变回来。"""
    page = ipad(browser, start().port)
    row = open_more(page).get_by_role("button", name="拷贝最近的日志")
    page.wait_for_function("(n) => !n.disabled", arg=row.element_handle())
    go_offline(page)
    page.wait_for_function("(n) => n.disabled", arg=row.element_handle())
    go_online(page)
    page.wait_for_function("(n) => !n.disabled", arg=row.element_handle())
