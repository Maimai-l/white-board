"""iPad App 自己带着页面，Mac 不在时接着写（docs/backlog/041 的第 1 步）。

App 是假的（fake_app.py）：页面由它给，请求和连接由它转给 Mac。真的 App 在模拟器里另外查
（tools/ipad_offline/check.sh）。
"""

from __future__ import annotations

import base64
import io
import json
import time

import pytest
from PIL import Image
from playwright.sync_api import Error

from e2e.fake_app import ROOT, FakeApp
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    board_menu,
    draw,
    fire,
    gone,
    menu_pick,
    new_board,
    new_page,
    open_gallery,
    open_mac,
    poll_page,
    prepare,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import pdf_base64
from e2e.test_embed import draw_embedded, open_qb, qb_server  # noqa: F401 —— qb_server 是夹具

BOARD = "() => __t.board().id"
LAST = "() => !!window.__t && __t.offline() && !!__t.board().id"


@pytest.fixture
def make_app(tmp_path):
    apps = []

    def make(port, **more):
        apps.append(FakeApp(port, tmp_path, **more))
        return apps[-1]

    yield make
    for app in apps:
        app.stop()


def open_app(browser, app, *, context=None, online=True):
    """在 iPad 上打开 App。``context``：接着用上次那台 iPad 的浏览器存储；不给就是空的。"""
    if context is None:
        page = new_page(browser, user_agent=IPAD_UA, touch=True)
        page.context.add_init_script(app.shim)
    else:
        page = context.new_page()
    prepare(page)
    page.goto(app.url)
    if online:
        wait_online(page)
    else:
        page.wait_for_function(LAST)
    return page


def lines(page, count, x=120):
    """写 ``count`` 笔，等都显示出来。"""
    before = page.evaluate("() => __t.strokeCount()")
    for i in range(count):
        top = 120 + (i % 20) * 26
        draw(page, [(x, top), (x + 60, top + 8), (x + 130, top)])
    wait_strokes(page, before + count)


def pick(page, board):
    open_gallery(page)
    page.locator(f'{LIBRARY} .board-item[data-board="{board}"] .board-card').tap()


def pick_and_wait(page, board):
    pick(page, board)
    page.wait_for_function("(id) => __t.board().id === id", arg=board)
    gone(page, ".gallery")


def ids(page):
    return page.evaluate("() => __t.strokes().map((s) => s.id)")


def all_confirmed(app):
    """等 App 的文件里没有还没送到的了（回执到了之后，删除和存白板内容一起做）。"""
    end = time.monotonic() + 15
    while app.unsent() and time.monotonic() < end:
        time.sleep(0.05)
    assert app.unsent() == []


def leave(page, killed=False):
    """划掉 App：先到后台，再没了（``killed``：直接没了）。返回这台 iPad 的浏览器存储。"""
    context = page.context
    if not killed:
        page.evaluate(
            """() => {
              Object.defineProperty(document, "hidden", { value: true });
              document.dispatchEvent(new Event("visibilitychange"));
            }"""
        )
        page.evaluate(  # 前面的写库排在这次读的前面
            """async () => {
              const db = await new Promise((done) => { const r = indexedDB.open("inksync:"); r.onsuccess = () => done(r.result); });
              await new Promise((done) => { db.transaction("kv").objectStore("kv").count().onsuccess = done; });
              db.close();
            }"""
        )
    page.close()
    return context


def store(context, app, code, value=None):
    """没有打开白板的时候看、改 App 网页的库：``code`` 里 ``kv()`` 是那张表，``wait`` 等一个请求。"""
    page = context.new_page()
    page.goto(app.url.replace("/?role=ipad", "/inksync/version.js"))  # 同一个来源、不跑页面
    found = page.evaluate(
        """async ([code, value]) => {
          const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
          const db = await wait(indexedDB.open("inksync:"));
          const kv = () => db.transaction("kv", "readwrite").objectStore("kv");
          const run = new (async () => {}).constructor("kv", "wait", "value", code);
          const found = await run(kv, wait, value);
          await wait(kv().count()); // 前面写的都落下了才轮到它
          db.close();
          return found ?? null;
        }""",
        [code, value],
    )
    page.close()
    return found


@pytest.fixture
def away(browser, make_server, make_app):
    """iPad 连着 Mac 看过两块白板、各写了两笔，然后 Mac 关了。返回 (App, iPad 的页面, 两块白板的编号, Mac 的端口)。"""
    server = make_server()
    app = make_app(server.port)
    page = open_app(browser, app)
    first = new_board(page, "大白板")
    lines(page, 2)
    second = new_board(page, "大白板")
    lines(page, 2, x=300)
    wait_delivered(page)
    server.stop()
    page.wait_for_function("() => __t.offline()")
    return app, page, (first, second), server.port


def test_the_last_board_opens_without_the_mac_and_can_be_written_on(browser, away):
    app, page, (first, second), _ = away
    context = leave(page)
    started = time.monotonic()
    page = open_app(browser, app, context=context, online=False)
    page.wait_for_function("(id) => __t.board().id === id && __t.strokeCount() === 2", arg=second, timeout=3000)
    assert time.monotonic() - started < 3
    lines(page, 1, x=500)
    # 换到另一块看过的，也能写
    pick_and_wait(page, first)
    wait_strokes(page, 2)
    lines(page, 1, x=500)
    # 再打开时是最后看的那块，两块上写的都在
    page = open_app(browser, app, context=leave(page), online=False)
    page.wait_for_function("(id) => __t.board().id === id && __t.strokeCount() === 3", arg=first)
    pick_and_wait(page, second)
    wait_strokes(page, 3)


def test_twenty_strokes_written_away_from_the_mac_arrive_once(browser, away, make_server):
    app, page, (_, second), port = away
    lines(page, 20, x=500)
    page = open_app(browser, app, context=leave(page), online=False)
    wait_strokes(page, 22)
    assert len(app.unsent()) == 20
    make_server(port=port)
    mac = open_mac(browser, port)
    wait_delivered(page)
    wait_strokes(mac, 22)
    assert sorted(ids(mac)) == sorted(ids(page)) and len(set(ids(mac))) == 22
    assert mac.evaluate(BOARD) == second
    # Mac 确认收到了，文件里那一份才删；再打开也不会又送一遍
    page = open_app(browser, app, context=leave(page))
    all_confirmed(app)
    wait_delivered(page)
    assert len(ids(mac)) == 22


def test_a_crash_right_after_switching_boards_still_opens_something(browser, away):
    """刚换到一块、内容还没存下就没了：再打开时是再前面那块，不是一片空白。"""
    app, page, (first, second), _ = away
    context = leave(page)
    store(context, app, "await wait(kv().delete(value))", f"board:{second}")
    page = open_app(browser, app, context=context, online=False)
    page.wait_for_function("(id) => __t.board() && __t.board().id === id", arg=first)
    lines(page, 1, x=500)


def test_ink_on_two_boards_reaches_both(browser, away, make_server):
    """离线时在两块上都写了，最后停在第一块：连上以后两块都有，Mac 也换到了 iPad 上看的那一块。"""
    app, page, (first, second), port = away
    lines(page, 3, x=500)
    pick_and_wait(page, first)
    lines(page, 4, x=500)
    make_server(port=port)
    mac = open_mac(browser, port)
    wait_delivered(page)
    assert page.evaluate(BOARD) == first
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    wait_strokes(mac, 6)
    page.wait_for_function("() => !document.querySelector('[aria-disabled]')")
    pick_and_wait(page, second)
    wait_strokes(page, 5)
    wait_strokes(mac, 5)


def test_ink_finished_while_another_device_switches_can_be_seen_away_from_the_mac(browser, make_server, make_app):
    """正写着一笔，别的设备换了白板；写完跟着换过去。之后 Mac 不在：换回来，那一笔看得到。"""
    server = make_server()
    app = make_app(server.port)
    page = open_app(browser, app)
    mac = open_mac(browser, server.port)
    first = new_board(mac, "大白板")
    page.wait_for_function("(id) => __t.board().id === id", arg=first)
    fire(page, "down", 200, 200)
    fire(page, "move", 260, 210)
    second = new_board(mac, "大白板")
    page.wait_for_function("() => __t.messagesHeld() > 0")
    fire(page, "move", 320, 200)
    fire(page, "up", 320, 200, pressure=0)
    page.wait_for_function("(id) => __t.board().id === id", arg=second)
    wait_delivered(page)
    server.stop()
    page.wait_for_function("() => __t.offline()")
    pick_and_wait(page, first)
    wait_strokes(page, 1)


def test_ink_another_device_erased_meanwhile_does_not_come_back(browser, make_server, make_app):
    """这台还记着没送到的一笔其实送到过，后来在 Mac 上删了。离线时换到那块又贴了出来：连上以后没有它。"""
    server = make_server()
    app = make_app(server.port)
    page = open_app(browser, app)
    first = new_board(page, "大白板")
    lines(page, 2)
    wait_delivered(page)
    back = app.lose_mac()
    page.wait_for_function("() => __t.offline()")
    lines(page, 1, x=500)
    left = app.unsent()
    back()
    wait_online(page)
    wait_delivered(page)
    mac = open_mac(browser, server.port)
    wait_strokes(mac, 3)
    mac.evaluate("(ids) => __t.removeStrokes(ids)", [left[0]["op"]["strokes"][0]["id"]])
    wait_strokes(page, 2)
    new_board(page, "大白板")
    lines(page, 1)
    wait_delivered(page)
    all_confirmed(app)

    back = app.lose_mac()
    page.wait_for_function("() => __t.offline()")
    context = leave(page)
    with app.kept.open("a", encoding="utf-8") as kept:  # 回执到了、还没来得及从文件里删就没了
        kept.write("\n" + json.dumps({"put": left}) + "\n")
    page = open_app(browser, app, context=context, online=False)
    pick_and_wait(page, first)
    wait_strokes(page, 3)
    mac.evaluate("(id) => __t.chooseBoard(id)", first)
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    back()
    wait_online(page)
    wait_strokes(page, 2)
    assert mac.evaluate("() => __t.strokeCount()") == 2


def test_ink_not_yet_saved_with_its_board_shows_when_switching_to_it(browser, away):
    """写完就没了，白板的内容没来得及存，只记下了没送到的那几笔。之后离线换到那块：那几笔也在。"""
    app, page, (first, second), _ = away
    pick_and_wait(page, first)
    before = page.evaluate("() => __t.strokeCount()")
    context = leave(page)
    old = store(context, app, "return wait(kv().get(value))", f"board:{first}")
    page = open_app(browser, app, context=context, online=False)
    lines(page, 2, x=500)
    pick_and_wait(page, second)
    context = leave(page)
    store(context, app, "await wait(kv().put(value[1], value[0]))", [f"board:{first}", old])
    page = open_app(browser, app, context=context, online=False)
    assert page.evaluate(BOARD) == second
    pick_and_wait(page, first)
    wait_strokes(page, before + 2)


@pytest.mark.page_errors("parts ruler 载入失败")
def test_a_broken_part_does_not_stop_the_app_away_from_the_mac(browser, away):
    """自己带的页面里有一部分载入不了：不说成找不到 Mac，白板照样打得开、写得了。"""
    app, page, (_, second), _ = away
    context = leave(page)
    context.route("**/static/js/ruler-view.js", lambda route: route.abort())
    page = open_app(browser, app, context=context, online=False)
    assert page.evaluate(BOARD) == second
    assert not page.locator("#mac-lost").count()
    lines(page, 1, x=500)


def test_unsent_ink_is_read_again_when_the_store_fails_once(browser, make_server, make_app):
    """打开时网页的库一时读不出来：过一会儿再读，没送到的照样送到，不等到下次打开。"""
    server = make_server()
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    prepare(page)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad&home=1")
    wait_online(page)
    new_board(page, "大白板")
    wait_delivered(page)
    server.stop()
    page.wait_for_function("() => __t.offline()")
    lines(page, 3)
    context = leave(page)
    make_server(port=server.port)
    context.add_init_script(
        """(() => {
          const { getAll } = IDBObjectStore.prototype;
          let broken = 1;
          IDBObjectStore.prototype.getAll = function (range) {
            if (range && range.lower === "op:" && broken-- > 0) throw new DOMException("Connection to Indexed Database server lost", "UnknownError");
            return getAll.apply(this, arguments);
          };
        })();"""
    )
    page = context.new_page()
    prepare(page)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad&home=1")
    wait_online(page)
    wait_delivered(page)
    wait_strokes(open_mac(browser, server.port), 3)


@pytest.fixture
def switched(browser, away, make_server):
    """离线时换到了第一块、写了一笔，Mac 上开着的还是第二块。返回 (App, iPad 的页面, 两块白板, 让 Mac 回来)。

    两块上原来各有两笔。
    """
    app, page, boards, port = away
    pick_and_wait(page, boards[0])
    lines(page, 1, x=500)

    def back(withhold=True):
        if withhold:
            app.withhold("sel")
        make_server(port=port)
        page.wait_for_function("() => __t.joined()", timeout=15_000)
        return open_mac(browser, port)

    return app, page, boards, back


def counts(page, boards):
    """在 Mac 上依次打开这几块，各有几笔（都不能重复）。"""
    found = []
    for board in boards:
        if page.evaluate(BOARD) != board:
            page.evaluate("(id) => __t.chooseBoard(id)", board)
            page.wait_for_function("(id) => __t.board().id === id", arg=board)
        assert len(set(ids(page))) == len(ids(page))
        found.append(len(ids(page)))
    return found


def shown(page):
    """从现在起记下画面上换过哪几块，``page.evaluate("window.shown")`` 取。"""
    page.evaluate(
        """() => {
          window.shown = [__t.board().id];
          const look = () => {
            if (shown.at(-1) !== __t.board().id) shown.push(__t.board().id);
            requestAnimationFrame(look);
          };
          look();
        }"""
    )


def test_ink_written_while_the_mac_catches_up_stays_on_the_board_in_view(switched):
    """离线时换过白板，Mac 回来时先给它自己那块：不显示，写的都留在正看着的这块上，Mac 换过来。"""
    app, page, (first, second), back = switched
    shown(page)
    mac = back()
    assert mac.evaluate(BOARD) == second
    app.sent.clear()
    lines(page, 3, x=700)
    # 别人在 Mac 那块上写的不画到这块上，这里正写着的也不画到那块上
    mac.evaluate("() => { __t.fire('pointerdown', 300, 300); __t.fire('pointermove', 340, 320); }")
    mac.wait_for_function("() => __t.writing()")
    lines(page, 1, x=850)
    assert "live" not in app.sent and page.evaluate("() => __t.othersWriting()") == 0
    mac.evaluate("() => __t.fire('pointerup', 340, 320)")
    app.let_go()
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    lines(page, 2, x=300)
    wait_delivered(page)
    assert page.evaluate("window.shown") == [first]
    wait_strokes(mac, 9)
    assert counts(mac, (first, second)) == [9, 3]


def test_reopening_the_app_keeps_the_board_picked_away_from_the_mac(browser, switched, make_server):
    """离线时换过白板，App 又重新打开过，Mac 才回来：还是那一块。"""
    app, page, (first, second), back = switched
    page = open_app(browser, app, context=leave(page), online=False)
    assert page.evaluate(BOARD) == first
    shown(page)
    make_server(port=app.mac_port)
    page.wait_for_function("() => __t.joined()", timeout=15_000)
    mac = open_mac(browser, app.mac_port)
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    lines(page, 1, x=700)
    wait_delivered(page)
    assert page.evaluate("window.shown") == [first]
    assert counts(mac, (first, second)) == [4, 2]
    # 换好了就不再算数：Mac 之后换到哪块，这里再打开就是哪块
    context = leave(page)
    mac.wait_for_function("(id) => __t.board().id === id", arg=second)
    page = open_app(browser, app, context=context)
    page.wait_for_function("(id) => __t.board().id === id", arg=second)


def test_losing_the_mac_again_while_it_catches_up(switched):
    app, page, (first, second), back = switched
    shown(page)
    mac = back()
    lines(page, 1, x=700)
    app.withheld = None  # 压着的那条跟着旧的连接没了
    app.cut()
    lines(page, 1, x=850)
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    wait_delivered(page)
    assert page.evaluate("window.shown") == [first]
    assert counts(mac, (first, second)) == [5, 2]


def test_another_device_switches_while_the_mac_catches_up(switched):
    app, page, (first, second), back = switched
    shown(page)
    mac = back()
    third = new_board(mac, "大白板")
    lines(page, 1, x=700)
    app.let_go()
    mac.wait_for_function("(id) => __t.board().id === id", arg=first)
    lines(page, 1, x=850)
    wait_delivered(page)
    assert page.evaluate("window.shown") == [first]
    assert counts(mac, (first, second, third)) == [5, 2, 0]


def test_picking_another_board_while_the_mac_catches_up(switched):
    """等的时候自己又换了一块：那块来了就换过去，中间写的留在原来看着的那块。"""
    app, page, (first, second), back = switched
    shown(page)
    mac = back()
    third = new_board(mac, "大白板")
    lines(page, 1, x=700)
    pick(page, second)
    end = time.monotonic() + 5
    while app.sent.count("sel") < 2 and time.monotonic() < end:  # 停下来时已经请过一次，这是自己点的
        page.wait_for_timeout(20)
    assert app.sent.count("sel") == 2
    app.let_go()
    gone(page, ".gallery")
    assert page.evaluate("window.shown") == [first, second]
    lines(page, 1, x=850)
    wait_delivered(page)
    mac.wait_for_function("(id) => __t.board().id === id", arg=second)
    assert counts(mac, (first, second, third)) == [4, 3, 0]


def test_a_mac_that_never_switches_is_followed_in_the_end(switched):
    """请 Mac 换白板一直没有回应：过一会儿显示 Mac 上那块，之前写的留在原来那块。"""
    app, page, (first, second), back = switched
    mac = back()
    lines(page, 1, x=700)
    page.wait_for_function("(id) => __t.board().id === id", arg=second, timeout=15_000)
    wait_online(page)
    lines(page, 1, x=850)
    wait_delivered(page)
    assert app.sent.count("sel") == 1
    app.withheld = None
    assert counts(mac, (first, second)) == [4, 3]


def test_a_board_deleted_on_the_mac_meanwhile_is_not_waited_for(browser, switched, make_server):
    """离线时换到的那块在 Mac 上已经移到回收站：马上显示 Mac 上那块，不停在这里等。"""
    app, page, (first, second), back = switched
    port, app.mac_port = app.mac_port, 1  # 这台 iPad 还不在同一个网络里
    make_server(port=port)
    mac = open_mac(browser, port)
    open_gallery(mac)
    board_menu(mac, first)
    menu_pick(mac, "移到回收站")
    gone(mac, f'.board-item[data-board="{first}"]')
    app.mac_port = port
    page.wait_for_function("(id) => __t.board().id === id", arg=second, timeout=8000)
    wait_online(page)
    assert "sel" not in app.sent


def test_a_device_that_may_not_switch_boards_follows_the_mac(switched, monkeypatch):
    """这台设备没有「管理白板」的权限（期间在 Mac 上关掉了）：显示 Mac 上那块。"""
    app, page, (first, second), back = switched
    monkeypatch.setattr("whiteboard.routes.access.granted", lambda request: ["export"])
    back(withhold=False)
    page.wait_for_function("(id) => __t.board().id === id", arg=second, timeout=5000)
    assert "sel" not in app.sent
    wait_delivered(page)


def test_unsent_ink_survives_losing_the_web_storage(browser, away, make_server):
    """网页存的东西全没了（系统清过）：没送到的照样补到 Mac。"""
    app, page, (_, second), port = away
    lines(page, 20, x=500)
    leave(page).close()
    make_server(port=port)
    page = open_app(browser, app)  # 新的浏览器存储，什么都没有
    wait_delivered(page)
    mac = open_mac(browser, port)
    assert mac.evaluate(BOARD) == second
    wait_strokes(mac, 22)
    assert len(set(ids(mac))) == 22
    all_confirmed(app)


def step(page, name, value=None):
    """在这个来源的页面里跑 ipad/Whiteboard/move.js 的一步，和 OldPages.swift 一样。"""
    code = (ROOT / "ipad/Whiteboard/move.js").read_text("utf-8")
    run = "([code, step, input]) => new (async () => {}).constructor('step', 'input', code)(step, input)"
    return json.loads(page.evaluate(run, [code, name, json.dumps(value or {})]))


def move(old, new, app, *, clear=True):
    """搬一次家：先后和 OldPages.move 一样。``clear=False``：搬到删旧的之前就没了。"""
    found = step(old, "look")
    if found["unsent"]:
        with app.kept.open("a", encoding="utf-8") as kept:
            kept.write("\n" + json.dumps({"put": found["unsent"]}) + "\n")
    for key in found["keys"]:
        step(new, "write", {**step(old, "read", {"key": key}), "key": key})
    step(new, "settle", {"settings": found["settings"]})
    if clear:
        step(old, "clear")
    return found


def test_ink_from_before_the_update_moves_over_once(browser, make_server, make_app):
    """升级之前页面从 Mac 载入，没送到的在那个地址下。搬过来，搬到一半没了再搬一次：都在，Mac 上不重复。"""
    server = make_server()
    app = make_app(server.port)
    before = new_page(browser, user_agent=IPAD_UA, touch=True)
    before.context.add_init_script(app.shim)  # 只在 App 自己的地址下起作用
    prepare(before)
    before.goto(f"http://127.0.0.1:{server.port}/?role=ipad&home=1")
    wait_online(before)
    board = new_board(before, "大白板")
    lines(before, 2)
    wait_delivered(before)
    server.stop()
    before.wait_for_function("() => __t.offline()")
    lines(before, 5, x=300)
    context = leave(before)

    make_server(port=server.port)
    old, new = context.new_page(), context.new_page()
    old.goto(f"http://127.0.0.1:{server.port}/ipad/version")  # 同一个地址，不是白板的页面
    new.goto(f"http://127.0.0.1:{app.port}/_app/unsent")
    # 页面关掉时没来得及进库的几笔在 localStorage 里：把其中一笔挪过去
    old.evaluate(
        """async () => {
          const db = await new Promise((done) => { const r = indexedDB.open("inksync:"); r.onsuccess = () => done(r.result); });
          const store = db.transaction("kv", "readwrite").objectStore("kv");
          const items = await new Promise((done) => { const r = store.getAll(IDBKeyRange.bound("op:", "op:~")); r.onsuccess = () => done(r.result); });
          localStorage.setItem("inksync:left:x", JSON.stringify([items[0]]));
          await new Promise((done) => { store.delete(`op:${items[0].cid}`).onsuccess = done; });
          db.close();
        }"""
    )
    assert len(move(old, new, app, clear=False)["unsent"]) == 5
    assert len(move(old, new, app)["unsent"]) == 5, "没搬完之前旧的都还在"
    assert step(old, "look")["unsent"] == [] and step(old, "look")["keys"] == []

    page = open_app(browser, app, context=context)
    assert page.evaluate(BOARD) == board
    wait_strokes(page, 7)
    wait_delivered(page)
    mac = open_mac(browser, server.port)
    wait_strokes(mac, 7)
    assert len(set(ids(mac))) == 7
    all_confirmed(app)


def test_half_an_emoji_does_not_stop_the_move(browser, make_server):
    """旧地址下的文字框里有半个表情（落单的代理项）：搬出来的换成 U+FFFD，整段 App 的 JSON 都读得了。"""
    server = make_server()
    page = browser.new_context().new_page()
    page.goto(f"http://127.0.0.1:{server.port}/ipad/version")
    page.evaluate(
        r"""async () => {
          const wait = (r) => new Promise((done) => { r.onsuccess = () => done(r.result); });
          const open = indexedDB.open("inksync:", 1);
          open.onupgradeneeded = () => open.result.createObjectStore("kv");
          const store = (await wait(open)).transaction("kv", "readwrite").objectStore("kv");
          const op = (x) => ({ op: "add", strokes: [{ id: "t", tool: "text", x }] });
          store.put({ cid: "a", n: 1, board: "b", op: op("半\ud83d 整😀 \\ud83d") }, "op:a");
          store.put({ meta: { id: "b", name: "\udc00" }, strokes: [] }, "board:b");
          await wait(store.put("b", "last"));
          localStorage.setItem("inksync:\ud83d", "\ud83d");
        }"""
    )
    # Python 的 json 认落单的，App 的不认：看原文
    code = (ROOT / "ipad/Whiteboard/move.js").read_text("utf-8")
    run = "([code, step, input]) => new (async () => {}).constructor('step', 'input', code)(step, input)"
    found = page.evaluate(run, [code, "look", "{}"])
    json.dumps(json.loads(found), ensure_ascii=False).encode("utf-8")  # 有落单的就编不了
    assert json.loads(found)["unsent"][0]["op"]["strokes"][0]["x"] == "半\ufffd 整😀 \\ud83d"
    assert json.loads(found)["settings"] == {"inksync:\ufffd": "\ufffd"}
    assert step(page, "read", {"key": "board:b"})["value"]["meta"]["name"] == "\ufffd"


def test_ink_that_cannot_be_read_is_not_taken_for_none(browser, make_server):
    """旧地址下页面关掉时留下的那几笔读不出来：说出来、不接着搬，不然删旧的时候就一起删了。"""
    server = make_server()
    page = browser.new_context().new_page()
    page.goto(f"http://127.0.0.1:{server.port}/ipad/version")
    page.evaluate(
        """() => {
          localStorage.setItem("whiteboard.tool", "pen");
          localStorage.setItem("inksync:left:x", '[{"cid":"a"');
        }"""
    )
    with pytest.raises(Error, match="inksync:left:x"):
        step(page, "look")


def blank(context, port):
    """旧地址下的一张空白页，那边的服务在不在都行：App 里是 ``loadHTMLString``。"""
    page = context.new_page()
    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body="<!DOCTYPE html>"))
    page.goto(f"http://127.0.0.1:{port}/")
    return page


def test_the_move_leaves_another_service_alone(browser, make_server, make_app, make_gate, qb_server):  # noqa: F811
    """外壳也打开过别的手写服务（examples/qb-server），它的库和白板同名：搬家不能把那边没送到的发给白板的 Mac，更不能删。"""
    gate = make_gate(qb_server["port"])
    page = open_qb(browser, gate.port, "42")
    context = page.context
    count = "() => pad.snapshot().strokes.length"
    draw_embedded(page, [(100, 400), (160, 440), (230, 400)])
    page.wait_for_function("() => pad.status === 'online' && pad.snapshot().strokes.length === 1")
    gate.refuse()
    page.wait_for_function("() => pad.status === 'offline'")
    for i in range(3):
        draw_embedded(page, [(100, 460 + 40 * i), (160, 470 + 40 * i), (230, 460 + 40 * i)])
    page.wait_for_function("() => pad.snapshot().strokes.length === 4")
    page.close()

    server = make_server()
    app = make_app(server.port)
    context.add_init_script(app.shim)
    old, new = blank(context, gate.port), context.new_page()
    new.goto(f"http://127.0.0.1:{app.port}/_app/unsent")
    found = move(old, new, app)
    assert not found["ours"] and app.unsent() == []
    old.close()
    new.close()
    page = open_app(browser, app, context=context)
    assert page.evaluate("() => __t.allSent()")
    page.close()

    gate.restore()
    page = context.new_page()
    page.goto(f"http://127.0.0.1:{gate.port}/")
    page.wait_for_function("() => window.pad && pad.status === 'online' && pad.snapshot().strokes.length > 0")
    assert page.evaluate(count) == 4


# 各版本打开一次就留下的（2026-12-24 逐个版本跑起来看的，1.0.0 到 1.3.2）：localStorage 的键（没有冒号的，前面都是
# "whiteboard."），库 → 键
LEFT_BY = {
    "1.0": (["client", "tool"], {"whiteboard": ["last", "warmup", "pending"]}),
    "1.1 到 1.3.0": (["inksync:client", "tool"], {"inksync:": ["last", "warmup", "pending"]}),
    "1.3.1 起": (["inksync:client", "tool"], {"inksync:": ["last", "warmup", "op:1"]}),
    "只剩库": ([], {"inksync:": ["last", "op:1"]}),
    "只剩设置": (["tool"], {"inksync:": ["op:1"]}),
}
SERVICE = (["inksync:client", "inksync:views"], {"inksync:": ["board:u1-q1", "used", "warmup", "op:1", "pending"]})
FILL = """async ([settings, databases]) => {
  const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  localStorage.clear();
  for (const { name } of await indexedDB.databases()) await wait(indexedDB.deleteDatabase(name));
  for (const key of settings) localStorage.setItem(key.includes(":") ? key : `whiteboard.${key}`, "x");
  const item = { cid: "1", n: 1, board: "a", op: { op: "add", strokes: [] } };
  for (const [name, keys] of Object.entries(databases)) {
    const request = indexedDB.open(name, 1);
    request.onupgradeneeded = () => request.result.createObjectStore("kv");
    const db = await wait(request);
    for (const key of keys) {
      await wait(db.transaction("kv", "readwrite").objectStore("kv").put(key === "pending" ? [item] : key === "op:1" ? item : "a", key));
    }
    db.close();
  }
}"""
DATABASES = "async () => (await indexedDB.databases()).map(({ name }) => name).sort()"


def test_every_released_version_is_recognized_when_moving(browser, make_server):
    """认不出旧地址是白板，没送到的就不搬：每个发布过的版本留下的都要认得，别的服务的一样都不动。"""
    page = blank(browser.new_context(), make_server().port)
    for version, left in LEFT_BY.items():
        page.evaluate(FILL, left)
        found = step(page, "look")
        assert found["ours"], version
        # 1.0 的库另有名字，这一版还不搬（docs/backlog/041 的「以后」）：说一声，不删
        assert (len(found["unsent"]), found["legacy"]) == ((0, True) if version == "1.0" else (1, False)), version
        step(page, "clear")
        assert page.evaluate(DATABASES) == (["whiteboard"] if version == "1.0" else []), version
    page.evaluate(FILL, SERVICE)
    found = step(page, "look")
    assert (found["ours"], found["unsent"], found["keys"], found["settings"]) == (False, [], [], {})
    step(page, "clear")
    assert page.evaluate(DATABASES) == ["inksync:"]
    page.context.close()


STORED = """async (id) => {
  const db = await new Promise((done) => { const r = indexedDB.open("inksync:"); r.onsuccess = () => done(r.result); });
  const board = await new Promise((done) => {
    const r = db.transaction("kv").objectStore("kv").get(`board:${id}`);
    r.onsuccess = () => done(r.result);
  });
  db.close();
  return !!board && board.strokes.length > 0;
}"""


def test_the_library_opens_right_after_the_update_without_the_mac(browser, make_server, make_app):
    """刚升级、搬了家，还没连上过 Mac，不知道这台设备有哪些权限：看过的白板照样从白板库里换。"""
    server = make_server()
    app = make_app(server.port)
    before = new_page(browser, user_agent=IPAD_UA, touch=True)
    before.context.add_init_script(app.shim)
    prepare(before)
    before.goto(f"http://127.0.0.1:{server.port}/?role=ipad&home=1")
    wait_online(before)
    first = new_board(before, "大白板")
    lines(before, 2)
    assert poll_page(before, STORED, first)
    second = new_board(before, "大白板")
    lines(before, 1)
    wait_delivered(before)
    context = leave(before)
    server.stop()
    old, new = blank(context, server.port), context.new_page()
    new.goto(f"http://127.0.0.1:{app.port}/_app/unsent")
    move(old, new, app)
    page = open_app(browser, app, context=context, online=False)
    assert page.evaluate(BOARD) == second
    pick_and_wait(page, first)
    wait_strokes(page, 2)


def test_moving_does_not_replace_what_is_newer(browser, make_server, make_app):
    """新的地址下已经有这块白板、而且用得更晚：留新的。设置也一样，已经有的不动。"""
    server = make_server()
    app = make_app(server.port)
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{app.port}/_app/unsent")
    step(page, "write", {"key": "board:a", "value": {"meta": {"name": "新"}}, "used": 20})
    step(page, "write", {"key": "board:a", "value": {"meta": {"name": "旧"}}, "used": 10})
    step(page, "write", {"key": "last", "value": "a", "used": 0})
    step(page, "write", {"key": "last", "value": "b", "used": 0})
    step(page, "settle", {"settings": {"inksync:x": "新"}})
    step(page, "settle", {"settings": {"inksync:x": "旧", "inksync:y": "旧"}})
    assert step(page, "read", {"key": "board:a"}) == {"value": {"meta": {"name": "新"}}, "used": 20}
    assert step(page, "read", {"key": "last"})["value"] == "a"
    assert step(page, "look")["settings"] == {"inksync:x": "新", "inksync:y": "旧"}


def test_ink_the_mac_already_had_is_not_added_again(browser, make_server, make_app):
    """Mac 收到了，回执没到，iPad 上的 App 就没了，网页的库也清掉了。之后 Mac 上删了一笔：再连上不会又冒出来。"""
    server = make_server()
    app = make_app(server.port)
    page = open_app(browser, app)
    board = new_board(page, "大白板")
    wait_delivered(page)
    page.evaluate("() => __t.delayAcks(3600000)")
    lines(page, 3)
    mac = open_mac(browser, server.port)
    assert mac.evaluate(BOARD) == board
    wait_strokes(mac, 3)
    assert len(app.unsent()) == 3
    leave(page).close()
    kept = ids(mac)[1:]
    mac.evaluate("(id) => __t.removeStrokes([id])", ids(mac)[0])
    wait_strokes(mac, 2)
    wait_delivered(mac)
    page = open_app(browser, app)
    wait_delivered(page)
    wait_strokes(page, 2)
    assert ids(mac) == kept
    all_confirmed(app)


def test_a_board_never_opened_here_cannot_be_opened_away_from_the_mac(browser, make_server, make_app):
    server = make_server()
    mac = open_mac(browser, server.port)
    unseen = new_board(mac, "大白板")
    seen = new_board(mac, "大白板")
    app = make_app(server.port)
    page = open_app(browser, app)
    page.wait_for_function("(id) => __t.board().id === id", arg=seen)
    wait_delivered(page)
    open_gallery(page)
    card = page.locator(f'.board-item[data-board="{unseen}"]')
    assert card.get_attribute("aria-disabled") is None
    server.stop()
    page.wait_for_selector(f'.board-item[data-board="{unseen}"][aria-disabled="true"]')
    page.locator(f'.board-item[data-board="{seen}"]:not([aria-disabled])').wait_for()
    assert float(card.locator(".board-card").evaluate("(n) => getComputedStyle(n).opacity")) < 0.6
    card.locator(".board-card").tap()
    page.get_by_text("连接 Mac 后才能打开").wait_for()
    assert page.evaluate(BOARD) == seen
    assert page.query_selector(LIBRARY)
    # 重新打开也一样；连上之后又能打开
    page = open_app(browser, app, context=leave(page), online=False)
    open_gallery(page)
    page.wait_for_selector(f'.board-item[data-board="{unseen}"][aria-disabled="true"]')
    make_server(port=server.port)
    page.wait_for_selector(f'.board-item[data-board="{unseen}"]:not([aria-disabled])', timeout=15_000)
    page.locator(f'.board-item[data-board="{unseen}"] .board-card').tap()
    page.wait_for_function("(id) => __t.board().id === id", arg=unseen)


def import_file(page, name, content):
    before = page.evaluate(BOARD)
    open_gallery(page)
    page.click(".lib-new")
    page.click(".lib-new")
    with page.expect_file_chooser() as chooser:
        page.click('.lib-new-panel button:has-text("导入 PDF 或图片…")')
    kind = "application/pdf" if name.endswith(".pdf") else "image/png"
    chooser.value.set_files({"name": name, "mimeType": kind, "buffer": content})
    page.wait_for_function("(id) => __t.board().id !== id && __t.board().kind === 'doc'", arg=before, timeout=20_000)


def test_files_reach_the_mac_through_the_app(browser, make_server, make_app):
    """封面、导入 PDF、导入图片、反馈：App 的协议收不到 Blob 和 FormData，内容照样要到得了 Mac。"""
    server = make_server()
    app = make_app(server.port)
    page = open_app(browser, app)
    lines(page, 1)
    wait_delivered(page)
    pdf = base64.b64decode(pdf_base64(1))
    import_file(page, "一页.pdf", pdf)
    picture = io.BytesIO()
    Image.new("RGB", (60, 40), (20, 90, 200)).save(picture, "PNG")
    import_file(page, "图.png", picture.getvalue())
    sent = {path.split("?")[0]: (kind, body) for path, kind, body in app.posts}
    assert sent["/api/doc/stage"] == ("application/pdf", pdf)
    assert sent["/api/doc"] == ("image/png", picture.getvalue())
    thumbs = [value for path, value in sent.items() if path.startswith("/api/thumb/")]
    assert thumbs and all(kind == "image/png" and body.startswith(b"\x89PNG") for kind, body in thumbs)


def test_a_picture_added_away_from_the_mac_reaches_it_later(browser, away, make_server):
    """Mac 不在时放的图片：马上看得见，Mac 回来以后送到，内容不是空的，Mac 上也看得见。"""
    app, page, _, port = away
    body = io.BytesIO()
    Image.new("RGB", (300, 200), (20, 90, 200)).save(body, "PNG")
    page.evaluate("([data]) => __t.putPicture(data, 400, 500)", [base64.b64encode(body.getvalue()).decode()])
    make_server(port=port)
    wait_delivered(page)
    with page.expect_response(lambda answer: "/api/pictures/" in answer.url and answer.ok, timeout=20_000):
        page.reload()
    sent = [content for path, _, content in app.posts if path.startswith("/api/pictures")]
    assert sent and set(sent) == {body.getvalue()}  # 刷新时可能再传一次，没有影响
    mac = open_mac(browser, port)
    mac.wait_for_function("() => __t.pictures().length === 1", timeout=20_000)


def test_a_different_version_on_the_mac_does_not_reload_or_lose_ink(browser, make_server, make_app):
    """App 带的页面和 Mac 不是同一个版本：不反复重新载入（重新载入还是这一份），照样写、照样同步。"""
    server = make_server()
    app = make_app(server.port, build="older")
    page = open_app(browser, app)
    page.evaluate("() => { window.stayed = true; }")
    board = new_board(page, "大白板")
    lines(page, 2)
    wait_delivered(page)
    server.stop()
    page.wait_for_function("() => __t.offline()")
    lines(page, 2, x=300)
    make_server(port=server.port)
    wait_delivered(page)
    mac = open_mac(browser, server.port)
    assert mac.evaluate(BOARD) == board
    wait_strokes(mac, 4)
    assert page.evaluate("() => window.stayed") is True
