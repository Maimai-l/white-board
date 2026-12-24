"""iPad App 自己带着页面，Mac 不在时接着写（docs/backlog/041 的第 1 步）。

App 是假的（fake_app.py）：页面由它给，请求和连接由它转给 Mac。真的 App 在模拟器里另外查
（tools/ipad_offline/check.sh）。
"""

from __future__ import annotations

import base64
import io
import time

import pytest
from PIL import Image

from e2e.fake_app import FakeApp
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    draw,
    gone,
    new_board,
    new_page,
    open_gallery,
    open_mac,
    prepare,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import pdf_base64

BOARD = "() => __t.board().id"
LAST = "() => !!window.whiteboard && whiteboard.pendingRestored"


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
        page.evaluate("async () => { await whiteboard.cache.get('last'); }")  # 前面的写库排在它前面
    page.close()
    return context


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
    page = context.new_page()
    page.goto(app.url.replace("/?role=ipad", "/_app/unsent"))  # 同一个来源、不跑页面
    page.evaluate(
        """async (id) => {
          const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
          const db = await wait(indexedDB.open("inksync:"));
          await wait(db.transaction("kv", "readwrite").objectStore("kv").delete(`board:${id}`));
          db.close();
        }""",
        second,
    )
    page.close()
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
    with page.expect_file_chooser() as chooser:
        page.click(".lib-import")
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
