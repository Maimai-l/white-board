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

from e2e.fake_app import ROOT, FakeApp
from e2e.support import (
    IPAD_UA,
    LIBRARY,
    draw,
    gone,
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
    assert not found["whiteboard"] and app.unsent() == []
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


# 各版本打开一次就留下的（2026-12-24 逐个版本跑起来看的，1.0.0 到 1.3.2）：localStorage 的键，库 → 键
LEFT_BY = {
    "1.0": (["whiteboard.client", "whiteboard.tool"], {"whiteboard": ["last", "warmup", "pending"]}),
    "1.1 到 1.3.0": (["inksync:client", "whiteboard.tool"], {"inksync:": ["last", "warmup", "pending"]}),
    "1.3.1 起": (["inksync:client", "whiteboard.tool"], {"inksync:": ["last", "warmup", "op:1"]}),
    "只剩库": ([], {"inksync:": ["last", "op:1"]}),
    "只剩设置": (["whiteboard.tool"], {"inksync:": ["op:1"]}),
}
SERVICE = (["inksync:client", "inksync:views"], {"inksync:": ["board:u1-q1", "used", "warmup", "op:1", "pending"]})
FILL = """async ([settings, databases]) => {
  const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  localStorage.clear();
  for (const { name } of await indexedDB.databases()) await wait(indexedDB.deleteDatabase(name));
  for (const key of settings) localStorage.setItem(key, "x");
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
        assert found["whiteboard"], version
        # 1.0 的库另有名字，这一版还不搬（docs/backlog/041 的「以后」）：说一声，不删
        assert (len(found["unsent"]), found["legacy"]) == ((0, True) if version == "1.0" else (1, False)), version
        step(page, "clear")
        assert page.evaluate(DATABASES) == (["whiteboard"] if version == "1.0" else []), version
    page.evaluate(FILL, SERVICE)
    found = step(page, "look")
    assert (found["whiteboard"], found["unsent"], found["keys"], found["settings"]) == (False, [], [], {})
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
