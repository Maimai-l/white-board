"""换一份界面、打不开自动退回、一键退回（docs/backlog/045-web-hotfix.md 的第 1 步）：起真的服务端，用浏览器打开。

界面包由 tests/web_bundle.py 做：现在的界面改几处。看标题就知道页面上是哪一份。
"""

from __future__ import annotations

import time

import pytest

from e2e.support import (
    draw,
    open_gallery,
    open_mac,
    open_touch,
    new_page,
    prepare,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from web_bundle import APP, INDEX, NET, PAD, install, make, swap, titled, zipped
from whiteboard import app as mac_app
from whiteboard import webwatch
from whiteboard.server import WATCH_KEY, WEB_KEY

LINE = [(400, 300), (460, 340), (520, 300)]
# 一打开就报错的界面
THROWS = {APP: swap("async function start() {", 'async function start() {\n  throw new Error("坏的补丁");')}


def titled_and(title, edits):
    return {**titled(title), **edits}


def until(page, check, timeout=30.0):
    """等 ``check()`` 成立。页面的请求由同一个线程放行，所以边等边让 Playwright 处理它们。"""
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "没有等到"
        page.wait_for_timeout(50)


def wait_title(page, title, timeout=30_000):
    page.wait_for_function("(title) => document.title === title", arg=title, timeout=timeout)


def ready(page, title, strokes):
    """这一份界面真的能用：连着，笔迹一笔不少。"""
    wait_title(page, title)
    wait_online(page, timeout=15_000)
    wait_strokes(page, strokes, timeout=15_000)


class Beats:
    """看守报来的每一次。"""

    def __init__(self, server, monkeypatch):
        watch = server.app[WATCH_KEY]
        self.all, heard = [], watch.heard

        async def listen(report):
            self.all.append(report)
            return await heard(report)

        monkeypatch.setattr(watch, "heard", listen)

    def links(self, kind):
        return sum(beat["page"]["link"] == kind for beat in self.all)


def window_url(server):
    """Mac 应用自己的窗口打开的地址。"""
    return f"http://127.0.0.1:{server.port}/?role=mac&window=inset"


def used_before(page):
    """这台设备以前打开过白板。"""
    page.add_init_script(
        "localStorage.getItem('whiteboard.opened') || localStorage.setItem('whiteboard.opened', '以前的')"
    )
    return page


@pytest.fixture
def quick(monkeypatch):
    """少等一会儿。只给"该退回"的用例用：不该退回的照平时的秒数，机器慢也不会误报。"""
    monkeypatch.setattr(webwatch, "IDLE", 3)
    monkeypatch.setattr(webwatch, "STUCK", 4)


def patch(server):
    """服务端现在用的是第几个补丁，出厂的是 None。"""
    current = server.app[WEB_KEY].current
    return current and current.patch


@pytest.mark.webkit
def test_open_pages_move_to_the_new_interface(browser, server, tmp_path):
    """装上一份改了一个字的（两个目录各改一处）：开着的两台设备换过去，笔迹都在，还能写。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port, picker=True)
    draw(ipad, LINE)
    wait_strokes(mac, 1)
    wait_delivered(ipad)
    edits = {**titled("白版"), PAD: lambda text: text + '\ndocument.documentElement.dataset.pad = "new";\n'}
    assert install(server, zipped(make(tmp_path / "one", 1, edits))) == 1
    for page in (mac, ipad):
        ready(page, "白版", 1)
        assert page.evaluate("() => document.documentElement.dataset.pad") == "new"
    draw(ipad, [(x, y + 100) for x, y in LINE])
    wait_strokes(mac, 2)


def test_a_window_that_opened_is_not_watched_again(browser, server, tmp_path):
    """Mac 窗口起来了以后，首页和平时一样，不再带看守；没有界面包时从来没有。"""
    url = window_url(server)
    page = new_page(browser, viewport=(1200, 800))
    plain = page.request.get(url).text()
    assert "/api/web/watch" not in plain
    install(server, make(tmp_path / "one", 1, titled("白版")))
    assert "/api/web/watch" in page.request.get(url).text()
    page.goto(url)
    until(page, lambda: "/api/web/watch" not in page.request.get(url).text())
    build = server.app[WEB_KEY].build
    assert page.request.get(url).text() == plain.replace("<title>白板<", "<title>白版<").replace(
        f'data-build="{build[:-2]}"', f'data-build="{build}"'
    )


def test_every_device_is_watched_until_it_opened_there(browser, server, tmp_path, monkeypatch):
    """一台设备起来了，它以后不用再看；另一台照样看。"""
    install(server, make(tmp_path / "one", 1, titled("白版")))
    beats = Beats(server, monkeypatch)
    first, second = new_page(browser), new_page(browser)
    for page in (first, second):
        seen = len(beats.all)
        page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
        until(page, lambda seen=seen: any(beat["page"]["up"] for beat in beats.all[seen:]))
    seen = len(beats.all)
    first.reload()
    ready(first, "白版", 0)
    assert first.evaluate("() => performance.getEntriesByName(location.origin + '/api/web/watch').length") == 0
    assert len(beats.all) == seen


@pytest.mark.webkit
def test_a_broken_interface_goes_back_by_itself(browser, server, tmp_path, quick):
    """一打开就报错的：两台设备自动回到上一份，还能写字，笔迹不少；这个补丁不再用。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)
    wait_delivered(ipad)
    broken = make(tmp_path / "two", 2, titled_and("第二版", THROWS))
    install(server, broken)
    wait_title(mac, "第二版")
    for page in (mac, ipad):
        ready(page, "第一版", 1)
    draw(ipad, [(x, y + 100) for x, y in LINE])
    wait_strokes(mac, 2)
    with pytest.raises(ValueError, match="不再用"):
        install(server, broken)


BROKEN = {
    "语法错误": {APP: swap("async function start() {", "async function start( {")},
    "少一个文件": {APP: swap('from "./ui.js"', 'from "./nowhere.js"')},
    "另一个目录里的": {PAD: swap("export class InkPad", 'throw new Error("坏的手写板");\nexport class InkPad')},
    "收到白板时出错": {PAD: swap("  onSnapshot(msg) {", '  onSnapshot(msg) {\n    throw new Error("画不出来");')},
    "首页是空的": {INDEX: b""},
    "一收到消息就报错": {NET: swap("  _receive(msg) {", '  _receive(msg) {\n    throw new Error("看不懂");')},
    "握手写错了": {NET: swap("      v: PROTOCOL,", "      v: 99,")},
    "从来不连": {NET: swap("    const ws = new WebSocket(", "    return;\n    const ws = new WebSocket(")},
    "连错了地方": {NET: swap("${location.host}/ws", "${location.host}/nowhere")},
    "连上了不说话": {NET: swap("      ws.send(JSON.stringify(this._hello()));\n", "")},
}


@pytest.mark.parametrize("edits", BROKEN.values(), ids=BROKEN)
def test_every_kind_of_broken_page_returns_to_the_original(browser, server, tmp_path, quick, edits):
    """没有上一份就回到应用自带的。"""
    install(server, make(tmp_path / "one", 1, edits))
    page = prepare(browser.new_page())
    page.goto(window_url(server), wait_until="commit")
    until(page, lambda: patch(server) is None)
    page.wait_for_load_state()
    ready(page, "白板", 0)
    draw(page, LINE)
    wait_strokes(page, 1)


def test_a_page_that_hangs_is_given_up_too(browser, server, tmp_path, quick):
    """页面卡死：它自己动不了，由看守在另一个线程里报。之后打开的都是原来的。

    WebKit 上看守也出不了声，Mac 窗口由应用自己看（tests/test_webhang.py，真的窗口在测试 Mac 上看过）。"""
    install(server, make(tmp_path / "one", 1, {APP: lambda text: text + "\nfor (;;) {}\n"}))
    stuck = browser.new_context().new_page()
    stuck.goto(window_url(server), wait_until="commit")
    page = new_page(browser)
    until(page, lambda: patch(server) is None)
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    ready(page, "白板", 0)


# ---------------------------------------------------------------- 不该退回的


def test_no_time_passes_while_nobody_looks(server, tmp_path, quick, browser):
    """没有页面打开、只有别的程序来取过首页：不算打不开。"""
    install(server, make(tmp_path / "one", 1, titled_and("第一版", THROWS)))
    page = new_page(browser)
    for _ in range(3):
        page.request.get(f"http://127.0.0.1:{server.port}/")
    # 比该退回的时间长得多：换成一个真的打开的页面，它要从头数起
    page.wait_for_function("(ms) => performance.now() > ms", arg=(webwatch.IDLE + 2) * 1000)
    assert patch(server) == 1


def test_a_lost_connection_is_not_a_broken_page(browser, server, tmp_path, quick, make_gate, monkeypatch):
    """iPad 打开到一半断了线：断着的时间一秒都不算，连上以后才接着看。用坏的界面试：要是算进去，早就退回了。"""
    install(server, make(tmp_path / "one", 1, titled_and("第一版", THROWS)))
    beats, gate = Beats(server, monkeypatch), make_gate(server.port)
    page = used_before(prepare(browser.new_context().new_page()))
    failed = []
    page.on("requestfailed", lambda request: failed.append(1) if "/api/web/watch" in request.url else None)
    page.goto(f"http://127.0.0.1:{gate.port}/?role=ipad")
    until(page, lambda: beats.all)
    gate.refuse()
    until(page, lambda: len(failed) > webwatch.IDLE * 2)
    before = len(beats.all)
    assert patch(server) == 1
    gate.restore()
    until(page, lambda: len(beats.all) > before)
    assert beats.all[before]["idle"] <= beats.all[before - 1]["idle"] + 1 < webwatch.IDLE
    ready(page, "白板", 0)


def test_a_slow_machine_is_not_a_broken_page(browser, server, tmp_path, monkeypatch):
    """文件一个一个慢慢到，两个之间不到限时、加起来远超过：从头数，起来了就留着新的。"""
    monkeypatch.setattr(webwatch, "IDLE", 4)
    monkeypatch.setattr(webwatch, "WAITING", 5)
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    beats = Beats(server, monkeypatch)
    page = new_page(browser)
    held = {}
    # 前两个是一起载入的，后两个是附属模块的（parts.js），页面在等
    names = ("ui-dialogs.js", "notices.js", "text-editor.js", "library-days.js")
    page.route(lambda url: url.endswith(names), lambda route: held.setdefault(route.request.url.split("/")[-1], route))
    page.goto(window_url(server), wait_until="commit")
    until(page, lambda: len(held) == len(names))
    for name in names:
        seen = len(beats.all)
        until(page, lambda seen=seen: len(beats.all) >= seen + 4)
        held[name].continue_()
    ready(page, "第一版", 0)
    assert len(beats.all) > webwatch.IDLE + webwatch.WAITING and patch(server) == 1


def test_waiting_for_the_board_is_not_a_broken_page(browser, server, tmp_path, quick, monkeypatch):
    """Mac 读那块白板很慢（在 iCloud 里还没下载）：页面连上了，一直没拿到白板，不怪新界面。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    beats = Beats(server, monkeypatch)
    page = new_page(browser)
    page.route_web_socket("**/ws", lambda ws: None)  # 连得上，什么都不回
    page.goto(window_url(server))
    until(page, lambda: beats.links("wait") > webwatch.IDLE * 2)
    assert patch(server) == 1


def test_waiting_for_the_board_has_an_end(browser, server, tmp_path, monkeypatch):
    """问了一直没有回答，也不能永远等着：可能是新界面问错了，服务端没听懂。"""
    monkeypatch.setattr(webwatch, "WAITING", 4)
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    page = new_page(browser)
    page.route_web_socket("**/ws", lambda ws: None)
    page.goto(window_url(server))
    until(page, lambda: patch(server) is None)


def test_a_blocked_websocket_is_not_a_broken_page(browser, server, tmp_path, quick, monkeypatch):
    """网页取得到，WebSocket 连不上（代理、防火墙拦了）：换回应用自带的一样连不上，不退回。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    beats = Beats(server, monkeypatch)
    page = new_page(browser)
    page.route_web_socket("**/ws", lambda ws: ws.close())
    page.goto(window_url(server))
    until(page, lambda: beats.links("no") > webwatch.IDLE * 2)
    assert patch(server) == 1


@pytest.mark.parametrize("name", ["ui.js", "ui-export.js"], ids=["核心的", "附属的"])
def test_one_very_slow_file_is_not_a_broken_page(browser, server, tmp_path, quick, monkeypatch, name):
    """只剩一个文件，一直没到：还在下载，不算没有动静。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    beats, held = Beats(server, monkeypatch), []
    page = new_page(browser)
    page.route(f"**/static/js/{name}", lambda route: held.append(route))
    page.goto(window_url(server), wait_until="commit")
    until(page, lambda: held and len(beats.all) > webwatch.IDLE * 3)
    assert patch(server) == 1
    page.unroute(f"**/static/js/{name}")
    ready(page, "第一版", 0)


def test_a_board_that_is_gone_is_not_a_broken_page(browser, server, tmp_path, quick, monkeypatch):
    """收藏的地址里那块白板已经删了：Mac 说没有，页面说清楚了，界面是好的。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    beats = Beats(server, monkeypatch)
    page = new_page(browser)
    page.goto(f"{window_url(server)}&board=gone")
    until(page, lambda: any(beat["page"]["up"] for beat in beats.all))
    assert patch(server) == 1 and server.unopened_interface is None


def counted_only_when_released(page, server, beats):
    """坏的界面，本来早该退回：``wbHold`` 期间一秒都不数，放开就数到了。"""
    page.goto(window_url(server))
    until(page, lambda: len(beats.all) > webwatch.IDLE * 3)
    assert patch(server) == 1 and not any(beat["idle"] or beat["stuck"] for beat in beats.all)
    page.evaluate("() => wbRelease()")
    until(page, lambda: patch(server) is None)


def test_a_hidden_page_does_not_count(browser, server, tmp_path, quick, monkeypatch):
    install(server, make(tmp_path / "one", 1, titled_and("第一版", THROWS)))
    page = new_page(browser)
    page.add_init_script("""
      let hidden = true;
      Object.defineProperty(document, "hidden", { get: () => hidden });
      window.wbRelease = () => { hidden = false; };
    """)
    counted_only_when_released(page, server, Beats(server, monkeypatch))


def test_time_spent_asleep_does_not_count(browser, server, tmp_path, quick, monkeypatch):
    """电脑每过一会儿就睡着：醒来时钟跳了一大截，那一秒不算。看守的计时在 Worker 里，钟也在那里拨。"""
    install(server, make(tmp_path / "one", 1, titled_and("第一版", THROWS)))
    page = new_page(browser)
    page.add_init_script("""
      const Real = window.Blob, channel = new BroadcastChannel("clock");
      const clock = `
        const now = Date.now, every = setInterval;
        let slept = 0, asleep = true;
        Date.now = () => now() + slept;
        new BroadcastChannel("clock").onmessage = () => { asleep = false; };
        self.setInterval = (act, ms) => every(() => { if (asleep) slept += 60000; act(); }, ms);
        `;
      window.Blob = function (parts, options) { return new Real([clock, ...parts], options); };
      window.wbRelease = () => channel.postMessage(1);
    """)
    counted_only_when_released(page, server, Beats(server, monkeypatch))


def test_a_device_that_never_worked_does_not_decide(browser, server, tmp_path, quick, monkeypatch):
    """没打开过白板的设备打不开（多半是浏览器太旧）：不退回。打开过的打不开，才退回。"""
    install(server, make(tmp_path / "one", 1, titled_and("第一版", THROWS)))
    beats = Beats(server, monkeypatch)
    old = new_page(browser)
    old.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    until(old, lambda: any(beat["idle"] >= webwatch.IDLE for beat in beats.all))
    seen = len(beats.all)
    assert patch(server) == 1
    ipad = used_before(new_page(browser))
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    ready(ipad, "白板", 0)
    assert patch(server) is None and len({beat["key"] for beat in beats.all[seen:]}) == 1


def test_a_file_lost_on_the_way_is_fetched_again_first(browser, server, tmp_path, quick):
    """Wi-Fi 丢了核心的脚本，页面自己试过几次也没好：先重新载入一次再说，这一次好了就留着。"""
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    page = new_page(browser)
    lost = []

    def lose(route):
        lost.append(1)
        route.abort()

    page.route("**/static/js/app.js", lose)
    page.goto(window_url(server), wait_until="commit")
    # 载入一次、页面自己重新载入三次（index.html 的 MAX_RELOADS），之后停下
    until(page, lambda: len(lost) == 4)
    page.unroute("**/static/js/app.js")
    ready(page, "第一版", 0)
    assert patch(server) == 1


# ---------------------------------------------------------------- 做到一半的事


def feedback(page):
    open_gallery(page)
    page.click('.lib-nav:has-text("设置")')
    page.get_by_role("button", name="提交反馈…").click()
    page.fill(".feedback-dialog textarea", "写到一半")
    return lambda: page.locator(".feedback-dialog textarea").input_value(), lambda: page.keyboard.press("Escape")


def search(page):
    open_gallery(page)
    page.fill(".board-search", "写到一半")
    return lambda: page.locator(".board-search").input_value(), lambda: page.fill(".board-search", "")


def text_box(page):
    page.keyboard.press("t")
    page.mouse.click(400, 300)
    page.keyboard.type("写到一半")
    return lambda: page.locator("[contenteditable=true]").inner_text().strip(), lambda: page.mouse.click(900, 600)


@pytest.mark.parametrize("start", [feedback, search, text_box], ids=["反馈", "搜索", "文字框"])
def test_words_not_sent_yet_are_kept(browser, server, tmp_path, start):
    """写到一半时换了界面：不重新载入；写完、关掉以后才换。"""
    page = open_mac(browser, server.port)
    words, finish = start(page)
    again = []
    page.on("websocket", lambda ws: again.append(ws))
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    until(page, lambda: again)
    wait_online(page)  # 重新连上了，知道自己旧了
    page.wait_for_function("(until) => performance.now() > until", arg=page.evaluate("() => performance.now()") + 3000)
    assert words() == "写到一半" and page.title() == "白板"
    finish()
    wait_title(page, "第一版")
    wait_online(page)


# ---------------------------------------------------------------- 一键退回


class Window:
    """Mac 应用的窗口：重新载入就是让那个页面重新打开。"""

    def __init__(self, page):
        self.page, self.urls = page, []

    def load_url(self, url):
        self.urls.append(url)

    def follow(self):
        until(self.page, lambda: self.urls)
        self.page.goto(self.urls.pop())


@pytest.mark.webkit
def test_the_help_menu_brings_both_devices_back(browser, server, tmp_path):
    """「恢复上一版界面」：两台设备回到上一份，再点一次回到应用自带的，之后就是灰的。"""
    api = mac_app.NativeApi(server.config, server)
    server.on_interface = api._interface_switched
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    install(server, make(tmp_path / "two", 2, titled("第二版")))
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    draw(ipad, LINE)
    wait_strokes(mac, 1)
    wait_delivered(ipad)
    api.window = api._page.window = Window(mac)
    for title in ("第一版", "白板"):
        assert api._can_restore()
        api._menu_restore()
        ready(ipad, title, 1)
        api.window.follow()
        ready(mac, title, 1)
    assert not api._can_restore()
    draw(ipad, [(x, y + 100) for x, y in LINE])
    wait_strokes(mac, 2)


def test_the_help_menu_works_when_the_page_does_not(browser, server, tmp_path):
    """Mac 上的页面坏得连重新载入都不会：窗口由应用重新载入。"""
    api = mac_app.NativeApi(server.config, server)
    server.on_interface = api._interface_switched
    install(server, make(tmp_path / "one", 1, titled_and("第一版", {APP: b"window.whiteboardUp = () => true;"})))
    page = new_page(browser, viewport=(1200, 800))
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_title(page, "第一版")
    api.window = api._page.window = Window(page)
    api._menu_restore()
    api.window.follow()
    ready(page, "白板", 0)


# ---------------------------------------------------------------- 不会一半新一半旧


def test_a_page_caught_in_the_middle_ends_up_with_one_of_them(browser, server, tmp_path):
    """页面取到一半时换了界面：首页是旧的，后面的脚本是新的。它自己重新载入，最后整套都是新的。"""
    page = new_page(browser, viewport=(1200, 800))
    held = []
    page.route("**/inksync/version.js", lambda route: route.continue_() if held else held.append(route))
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac", wait_until="commit")
    until(page, lambda: held)
    install(server, make(tmp_path / "one", 1, titled("第一版")))
    assert page.title() == "白板"
    held[0].continue_()
    ready(page, "第一版", 0)
    assert patch(server) == 1
