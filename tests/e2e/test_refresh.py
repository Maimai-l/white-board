"""刚写完就刷新、页面崩了、同一个浏览器开着两个标签页：写的不丢，两边看到的一样（docs/backlog/033 的 A12、A24 到 A26）。"""

from __future__ import annotations

import logging

import pytest
from playwright.sync_api import Error as PlaywrightError

from e2e.support import (
    ENGINE,
    draw,
    open_mac,
    open_touch,
    poll_page,
    prepare,
    stroke_count,
    wait_delivered,
    wait_online,
    wait_strokes,
)
from e2e.test_doc_pages import drop_pdf
from e2e.test_embed import (
    CACHED_STROKES,
    EMBED_FIRE,
    EMBED_STAGE,
    draw_embedded,
    install_demo_app,
    open_demo,
    space_strokes,
)
from e2e.test_ink_kept import wait_saved
from e2e.test_lost_ink import HALF, UNSENT, begin, current, new_board, write_lines
from e2e.test_offline_text import START, both_with_a_box, start_editing, wait_words
from e2e.test_resize_guards import wait_log
from e2e.test_text import EDITOR

# 页面没有机会收尾就没了：刷新、标签页关掉（iPad 收回内存时也这样）、页面崩溃
LEAVE = ["refresh", "closed", *(["crashed"] if ENGINE == "chromium" else [])]

# 把一项一条的换成 1.3.0 存的那种，返回有几项
TO_ONE_LIST = """async () => {
  const [{ name }] = (await indexedDB.databases()).filter((db) => db.name.startsWith('inksync'));
  const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  const db = await wait(indexedDB.open(name));
  const store = db.transaction('kv', 'readwrite').objectStore('kv');
  const range = IDBKeyRange.bound('op:', 'op;');
  const items = (await wait(store.getAll(range))).sort((a, b) => a.n - b.n);
  store.delete(range);
  await wait(store.put(items.map(({ cid, board, op, epoch }) => ({ cid, board, op, epoch })), 'pending'));
  db.close();
  return items.length;
}"""


def leave_and_return(page, how):
    """页面没了，再打开同一个地址。返回新的页面。"""
    if how == "refresh":
        page.reload()
        wait_online(page)
        return page
    url, context = page.url, page.context
    if how == "crashed":
        with page.expect_event("crash"), pytest.raises(PlaywrightError):
            page.goto("chrome://crash")  # 不经过 pagehide，直接崩掉
    page.close()
    again = prepare(context.new_page())
    again.goto(url)
    wait_online(again)
    return again


# ------------------------------------------------- 没送到就没了


@pytest.mark.webkit
@pytest.mark.parametrize("how", LEAVE)
def test_ink_written_offline_is_there_after_the_page_is_gone(browser, server, how):
    """连不上 Mac 时写了三笔，刚抬笔页面就没了：再打开，三笔都在，也都送到了 Mac。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    ipad = leave_and_return(ipad, how)
    wait_strokes(ipad, 3)
    wait_strokes(mac, 3)
    wait_delivered(ipad)


@pytest.mark.webkit
def test_ink_whose_receipt_never_came_is_there_after_a_refresh(browser, server):
    """看着连着，其实早就断了：写的进了那条连接，没有回音。刷新之后都在。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.stayLocal()")
    write_lines(ipad)
    ipad.reload()
    wait_online(ipad)
    wait_strokes(mac, 3)
    wait_strokes(ipad, 3)


@pytest.mark.webkit
def test_a_stroke_not_lifted_yet_is_kept_by_a_refresh(browser, server):
    """笔还没抬起来页面就刷新了：写到哪算到哪。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    begin(ipad, HALF)
    ipad.reload()
    wait_online(ipad)
    wait_strokes(ipad, 1)
    wait_strokes(mac, 1)


@pytest.mark.webkit
def test_words_just_typed_offline_are_there_after_a_refresh(browser, server):
    """断线时改文字框，刚打完最后一个字就刷新。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("() => __t.cutOff()")
    start_editing(tablet)
    tablet.keyboard.press("ArrowRight")
    tablet.keyboard.type("和鸡蛋")
    tablet.wait_for_function(f"() => document.querySelector('{EDITOR}').innerText.endsWith('蛋')")
    tablet.reload()
    wait_online(tablet)
    for page in (mac, tablet):
        wait_words(page, [START + "和鸡蛋"])


# 打完字马上切走：系统收走页面之前，它的定时器一个都没再跑
TYPE_AND_LEAVE = """(text) => {
  document.execCommand('insertText', false, text);
  const next = setTimeout(() => {}, 0);
  Object.defineProperty(document, 'hidden', { value: true, configurable: true });
  document.dispatchEvent(new Event('visibilitychange'));
  for (let id = 0; id <= next; id += 1) clearTimeout(id);
}"""


@pytest.mark.skipif(ENGINE != "chromium", reason="只有 Chromium 能让页面崩掉：别的关法会经过 pagehide")
def test_words_typed_right_before_leaving_the_app_are_kept_when_the_system_ends_the_page(browser, server):
    """断线时打字，马上切到别的应用，iPad 把页面收走了（没有 pagehide）：再打开，最后几个字也在。"""
    mac, tablet = both_with_a_box(browser, server)
    tablet.evaluate("() => __t.cutOff()")
    start_editing(tablet)
    tablet.keyboard.press("ArrowRight")
    tablet.evaluate(TYPE_AND_LEAVE, "和鸡蛋")
    assert poll_page(tablet, "async () => (await __t.savedUnsent()) === 1"), "切走时没有存下来"
    tablet = leave_and_return(tablet, "crashed")
    for page in (mac, tablet):
        wait_words(page, [START + "和鸡蛋"])


def test_ink_written_and_undone_offline_stays_undone_after_a_refresh(browser, server):
    """断线时写了三笔、撤销一笔，马上刷新：记下的先后不乱，撤销的那笔不回来。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    ipad.evaluate("() => __t.undo()")
    places = ipad.evaluate("() => __t.strokePlaces()")
    ipad.reload()
    wait_online(ipad)
    wait_delivered(ipad)
    for page in (mac, ipad):
        page.wait_for_function("(want) => __t.strokePlaces() === want", arg=places)


def test_nothing_is_left_to_send_after_everything_arrived(browser, server):
    """都送到了，刷新之后不再发一遍；别的设备后来删掉的不会回来。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    write_lines(ipad)
    wait_strokes(mac, 3)
    wait_delivered(ipad)
    mac.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_strokes(ipad, 0)
    assert poll_page(ipad, "async () => (await __t.savedUnsent()) === 0", timeout=15_000)
    ipad.reload()
    wait_online(ipad)
    wait_delivered(ipad)
    assert stroke_count(ipad) == 0 and stroke_count(mac) == 0


UNSTORED = "没送到的操作记不进这台设备"
# 存不下的几种情况，在页面的脚本跑之前就这样：没有 IndexedDB（隐私浏览）、空间满了写不进去
BROKEN = {
    "missing": "indexedDB.open = () => { throw new DOMException('不让用', 'SecurityError'); };",
    "full": """IDBObjectStore.prototype.put = function () {
      this.transaction.abort();
      throw new DOMException('满了', 'QuotaExceededError');
    };""",
}


def open_broken(browser, server, how):
    """iPad 上的一个页面，浏览器从一开始就存不下东西。"""
    first = open_touch(browser, server.port)
    ipad = first.context.new_page()
    ipad.add_init_script(BROKEN[how])
    prepare(ipad).goto(first.url)
    first.close()
    wait_online(ipad)
    return ipad


@pytest.mark.webkit
@pytest.mark.parametrize("how", BROKEN)
def test_writing_goes_on_when_the_browser_cannot_store_anything(browser, server, caplog, how):
    """浏览器存不下东西：照样写、照样送到，日志里有一行，只有一行；刷新时没送到的也还在。"""
    caplog.set_level(logging.WARNING)
    mac, ipad = open_mac(browser, server.port), open_broken(browser, server, how)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    assert stroke_count(ipad) == 3
    wait_log(ipad, caplog, UNSTORED)
    ipad.reload()
    wait_online(ipad)
    wait_strokes(ipad, 3)
    wait_strokes(mac, 3)
    draw(ipad, [(540, 600), (640, 620)])
    wait_strokes(mac, 4)
    assert sum(UNSTORED in r.getMessage() for r in caplog.records) <= 2  # 刷新前后的两个页面各说一次


# 页面没了之前当场放进 localStorage 的有几份
SET_ASIDE = "() => Object.keys(localStorage).filter((key) => key.startsWith('inksync:left:')).length"


@pytest.mark.webkit
@pytest.mark.parametrize("how", BROKEN)
def test_what_arrived_is_forgotten_even_if_the_browser_cannot_store_anything(browser, server, how):
    """浏览器存不下东西，断线写的靠 localStorage 过了刷新：送到之后那一份也要清掉，不然以后会再做一遍。"""
    mac, ipad = open_mac(browser, server.port), open_broken(browser, server, how)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    ipad.reload()
    wait_online(ipad)
    wait_strokes(mac, 3)
    wait_delivered(ipad)
    assert poll_page(ipad, f"async () => ({SET_ASIDE})() === 0", timeout=15_000)


def test_a_clear_that_arrived_is_not_done_again_much_later(browser, server, monkeypatch):
    """浏览器存不下东西，断线时清空、刷新、送到。别人后来写的，下次打开时不能又被清掉。"""
    from inksync import hub

    monkeypatch.setattr(hub, "APPLIED_HISTORY", 5)  # 服务端只记得最近这么多步；调小，不用真写两万步
    mac, ipad = open_mac(browser, server.port), open_broken(browser, server, "missing")
    write_lines(ipad)
    wait_strokes(mac, 3)
    ipad.evaluate("() => __t.cutOff()")
    ipad.evaluate("() => __t.clearBoard()")
    ipad.reload()
    wait_online(ipad)
    wait_strokes(mac, 0)
    wait_delivered(ipad)
    for n in range(6):
        draw(mac, [(540, 200 + 40 * n), (640, 210 + 40 * n)])
    wait_strokes(ipad, 6)
    # 收拾是停笔几秒之后做的：等它存过一次白板的内容，或者没有可清的了
    assert poll_page(ipad, f"async () => ({SET_ASIDE})() === 0", timeout=15_000)
    ipad.reload()
    wait_online(ipad)
    wait_delivered(ipad)
    wait_strokes(ipad, 6)
    assert stroke_count(mac) == 6


# 切到后台再回来
HIDE_AND_SHOW = """() => {
  for (const value of [true, false]) {
    Object.defineProperty(document, 'hidden', { value, configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
  }
}"""


def test_going_to_the_background_again_and_again_keeps_one_copy(browser, server):
    """浏览器存不下东西、断着线，切到后台很多次：只留一份，不会把 localStorage 占满。"""
    mac, ipad = open_mac(browser, server.port), open_broken(browser, server, "full")
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    for _ in range(6):
        ipad.evaluate(HIDE_AND_SHOW)
    assert ipad.evaluate(SET_ASIDE) == 1
    ipad.reload()
    wait_online(ipad)
    wait_strokes(mac, 3)


FAIL_ONCE = """() => {
  const put = IDBObjectStore.prototype.put;
  let failed = false;
  IDBObjectStore.prototype.put = function (...args) {
    if (!failed && String(args[1]).startsWith('op:')) {
      failed = true;
      this.transaction.abort();
      throw new DOMException('只有这一次', 'UnknownError');
    }
    return put.apply(this, args);
  };
}"""


def test_a_stroke_that_could_not_be_stored_once_is_stored_with_the_next(browser, server):
    """浏览器只有一次没存下，接着写：之前那一笔跟着下一笔一起存下，不等停笔。"""
    ipad = open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    ipad.evaluate(FAIL_ONCE)
    write_lines(ipad)
    assert poll_page(ipad, "async () => (await __t.savedUnsent()) === 3", timeout=3000)


@pytest.mark.webkit
def test_the_store_is_opened_again_after_the_system_closed_it(browser, server):
    """iPad 切到后台再回来，手上的 IndexedDB 可能已经被系统关了：接着写的照样记得下。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    ipad.evaluate("() => __t.closeStore()")
    write_lines(ipad)
    assert poll_page(ipad, "async () => (await __t.savedUnsent()) === 3", timeout=3000)
    ipad.reload()
    wait_online(ipad)
    wait_strokes(mac, 3)


@pytest.mark.webkit
def test_ink_kept_by_the_previous_version_is_still_sent(browser, server):
    """1.3.0 把没送到的存成一条：换了新版本之后照样送到，之后不再留着。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    assert poll_page(ipad, "async () => (await __t.savedUnsent()) === 3")
    places = ipad.evaluate("() => __t.strokePlaces()")
    ipad.goto(f"http://127.0.0.1:{server.port}/inksync/util.js")  # 同一个来源、没有白板的页面
    assert ipad.evaluate(TO_ONE_LIST) == 3
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    wait_strokes(mac, 3)
    assert mac.evaluate("() => __t.strokePlaces()") == places
    assert poll_page(ipad, "async () => (await __t.savedUnsent()) === 0", timeout=15_000)


def test_ink_for_a_board_deleted_meanwhile_is_reported_after_a_refresh(browser, server):
    """断线时写的，刷新之后才连上，那块白板已经彻底删除：说出来。"""
    mac, ipad = open_mac(browser, server.port), open_touch(browser, server.port)
    old = current(mac)
    ipad.evaluate("() => __t.cutOff()")
    write_lines(ipad)
    new_board(mac)
    mac.evaluate("(id) => __t.purgeBoard(id)", old)
    mac.wait_for_function("(id) => !__t.boards().some((board) => board.id === id)", arg=old)
    ipad.reload()
    ipad.wait_for_selector(f'{UNSENT}:has-text("原来的白板已永久删除")')
    assert stroke_count(mac) == 0


# ------------------------------------------------- 两个标签页


@pytest.mark.webkit
def test_two_tabs_of_one_browser_both_stay_up_to_date(browser, server):
    """同一个浏览器开着两个标签页：各写各的，两边都收得到，也收得到 Mac 上写的。"""
    mac, first = open_mac(browser, server.port), open_touch(browser, server.port)
    second = prepare(first.context.new_page())
    second.goto(first.url)
    wait_online(second)
    for count, page in enumerate((mac, first, second), 1):
        page.bring_to_front()
        draw(page, [(540, 200 + 80 * count), (640, 220 + 80 * count)])
        for other in (mac, first, second):
            wait_strokes(other, count)


@pytest.mark.webkit
def test_a_second_tab_does_not_drop_what_the_first_has_not_sent(browser, server):
    """一个标签页有没送到的，另一个开着、写着、关掉，都不能把它从这台设备上抹掉。"""
    mac, first = open_mac(browser, server.port), open_touch(browser, server.port)
    first.evaluate("() => __t.cutOff()")
    write_lines(first)
    second = prepare(first.context.new_page())
    second.goto(first.url)
    wait_online(second)
    wait_strokes(second, 3)
    second.evaluate("() => __t.cutOff()")
    draw(second, [(540, 600), (640, 620)])
    second.close()
    first.bring_to_front()
    first.reload()
    wait_online(first)
    for page in (mac, first):
        wait_strokes(page, 4)


# ------------------------------------------------- 换题、插入一页


@pytest.mark.webkit
def test_ink_started_while_the_next_question_loads_stays_on_the_old_one(browser, server):
    """点了下一题，屏幕上还是这一题时就落笔：这一笔算这一题的。"""
    install_demo_app(server)
    pad = open_demo(browser, server.port)
    ready = "(id) => pad.board.id === id && pad.status === 'online'"
    for index, question in enumerate((2, 1), 1):  # 两题都打开过，本机都有缓存
        pad.click(f"[data-question='{question}']")
        pad.wait_for_function(ready, arg=f"q{question}")
        draw_embedded(pad, [(100, 300), (160, 340)])
        assert poll_page(pad, f"async () => (await ({CACHED_STROKES})('q{question}')) === 1", timeout=15_000), index
    pad.evaluate(
        f"""() => {{
          const fire = {EMBED_FIRE.strip()};
          document.querySelector("[data-question='2']").click();
          fire(['{EMBED_STAGE}', 'pointerdown', 100, 500, 1, 0.6]);
          fire(['{EMBED_STAGE}', 'pointermove', 160, 540, 1, 0.6]);
        }}"""
    )
    # 这次读排在页面自己那次的后面：它读完，页面也早就读好了，而笔还没抬
    assert poll_page(pad, f"async () => (await ({CACHED_STROKES})('q2')) === 1")
    for kind, x in (("pointermove", 230), ("pointermove", 300), ("pointerup", 300)):
        pad.evaluate(EMBED_FIRE, [EMBED_STAGE, kind, x, 500, 1, 0.6])
    pad.wait_for_function(ready, arg="q2")
    wait_saved(server, "q1", 2)
    wait_saved(server, "q2", 1)
    assert pad.evaluate("() => pad.snapshot().strokes.length") == 1


def test_undo_is_cleared_when_a_page_is_inserted(browser, server):
    """删掉第一页上的一笔，再在前面插入一页，每一页都往下挪了：撤销不能把那一笔放回挪动之前的位置。"""
    mac, tablet = open_mac(browser, server.port), open_touch(browser, server.port)
    before = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "讲义.pdf", 1)
    for page in (mac, tablet):
        page.wait_for_function("(was) => __t.board().id !== was && __t.board().kind === 'doc'", arg=before)
    draw(tablet, [(540, 400), (640, 420)])
    wait_strokes(mac, 1)
    tablet.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_strokes(mac, 0)
    wait_delivered(tablet)
    assert tablet.locator('button[aria-label="撤销"]').is_enabled()
    pages = "() => __t.pageCount()"
    was = tablet.evaluate(pages)
    mac.evaluate("""() => fetch(`/api/board/${__t.board().id}/pages`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'insert-before', page: 0 }) })""")
    tablet.wait_for_function(f"(was) => ({pages})() === was + 1", arg=was)
    tablet.wait_for_function("() => document.querySelector('button[aria-label=\"撤销\"]').disabled")
    tablet.keyboard.press("ControlOrMeta+z")
    assert stroke_count(tablet) == 0


def test_undo_survives_a_reconnect(browser, server, monkeypatch):
    """白板开了很多天，服务端给它换了新的凭据；内容没有换过，断线重连之后照样能撤销。"""
    from inksync import hub as inksync_hub

    tablet = open_touch(browser, server.port)
    draw(tablet, [(540, 400), (640, 420)])
    wait_delivered(tablet)
    monkeypatch.setattr(inksync_hub, "EPOCH_RENEW", -1)
    open_mac(browser, server.port)
    tablet.evaluate("() => __t.reconnect()")
    wait_online(tablet)
    wait_delivered(tablet)
    tablet.click('button[aria-label="撤销"]')
    wait_strokes(tablet, 0)


# ------------------------------------------------- 只读打开


READ_ONLY_PAGE = """<!doctype html><meta charset="utf-8"><main><div id="pad" style="height: 500px"></div></main>
<script type="module">
  import { createInkPad } from "/inksync/inkpad.js";
  window.rejected = [];
  window.pad = createInkPad(document.getElementById("pad"), { space: "demo", board: "q1", readonly: true });
  pad.on("rejected", ({ reason }) => rejected.push(reason));
</script>"""
# 从页面一开始就连不上
NO_SOCKET = """if (sessionStorage.cut) window.WebSocket = class {
  static OPEN = 1;
  readyState = 3;
  constructor() { setTimeout(() => this.onclose && this.onclose(), 5); }
  close() {}
};"""
SAVED_OPS = """async () => {
  const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  const db = await wait(indexedDB.open('inksync:demo'));
  const keys = await wait(db.transaction('kv').objectStore('kv').getAllKeys());
  db.close();
  return keys.filter((key) => String(key).startsWith('op:')).length;
}"""
PAD_READY = "() => window.pad && pad.status === 'online' && pad.board"


@pytest.fixture
def unsent(browser, server):
    """应用页面断线时写了三笔，都记在这台设备上；之后连得上了。"""
    install_demo_app(server)
    page = open_demo(browser, server.port)
    page.add_init_script(NO_SOCKET)
    page.evaluate("() => { sessionStorage.cut = 1; }")
    assert poll_page(page, f"async () => (await ({CACHED_STROKES})('q1')) >= 0")
    draw_embedded(page, [(100, 100), (200, 110)])
    assert poll_page(page, f"async () => (await ({CACHED_STROKES})('q1')) === 1", timeout=15_000)
    page.click("#undo")
    assert poll_page(page, f"async () => (await ({SAVED_OPS})()) === 0", timeout=15_000)
    page.reload()
    page.wait_for_function("() => window.pad && pad.board && pad.status === 'offline'")
    for y in (300, 400, 500):
        draw_embedded(page, [(100, y), (160, y + 20), (230, y)])
    assert poll_page(page, f"async () => (await ({SAVED_OPS})()) === 3")
    page.evaluate("() => sessionStorage.removeItem('cut')")
    return page


def answers_page(server):
    (server.config.data_dir / "apps" / "demo" / "answers.html").write_text(READ_ONLY_PAGE, "utf-8")
    return f"http://127.0.0.1:{server.port}/apps/demo/answers.html"


def back_to_writing(page, server):
    page.goto(f"http://127.0.0.1:{server.port}/apps/demo/")
    page.wait_for_function(PAD_READY)
    assert poll_page(page, f"async () => (await ({SAVED_OPS})()) === 0", timeout=15_000)
    return len(space_strokes(server, "demo", "q1"))


def test_a_read_only_page_leaves_unsent_ink_for_the_page_that_can_send_it(server, unsent):
    """断线写了三笔，之后先打开的是同一题的只读页面（例如「看答案」）：回到书写页，三笔都送到。"""
    unsent.goto(answers_page(server))
    unsent.wait_for_function(PAD_READY)
    unsent.evaluate("() => pad.destroy()")  # 离开时会把队列和存下的对一遍
    assert unsent.evaluate("() => rejected") == []
    assert unsent.evaluate(SAVED_OPS) == 3
    assert back_to_writing(unsent, server) == 3


def test_viewing_an_app_board_in_the_library_does_not_lose_its_unsent_ink(server, unsent):
    """同一个浏览器里，应用的白板有三笔没送到：在白板库里点开只读查看、关掉，回到应用三笔都送到。"""
    unsent.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(unsent)
    unsent.click('button[aria-label="白板库"]')
    unsent.click('.lib-side .lib-nav:has(.lib-nav-label:text-is("demo"))')
    unsent.click(".board-card.app-board")
    unsent.wait_for_selector(".app-viewer canvas")
    unsent.wait_for_function("() => __t.viewerStatus() === 'online'")
    unsent.keyboard.press("Escape")
    unsent.wait_for_function("() => document.querySelector('.app-viewer') === null")
    assert back_to_writing(unsent, server) == 3


def test_a_pad_switched_from_read_only_to_writing_sends_what_was_left(server, unsent):
    """同一块手写板先只读打开、再换成能写：上次没送到的这时送到。"""
    unsent.goto(answers_page(server))
    unsent.wait_for_function(PAD_READY)
    unsent.evaluate("() => pad.open('q1')")
    unsent.wait_for_function("() => pad.status === 'online' && pad.snapshot().strokes.length === 3")
    assert poll_page(unsent, f"async () => (await ({SAVED_OPS})()) === 0", timeout=15_000)
    assert len(space_strokes(server, "demo", "q1")) == 3


STROKES = "() => pad.snapshot().strokes.length"


@pytest.mark.parametrize("start", ["writing", "read-only"])
def test_writing_works_offline_after_a_read_only_view(server, unsent, start):
    """断着线，从只读换回能写的：不用等连上，马上就能接着写，之后都送到。"""
    unsent.evaluate("() => { sessionStorage.cut = 1; }")
    unsent.goto(answers_page(server) if start == "read-only" else unsent.url)
    unsent.wait_for_function("() => window.pad && pad.board && pad.status === 'offline'")
    if start == "writing":
        unsent.evaluate("() => { pad.open('q1', { readonly: true }).catch(() => {}); }")
    unsent.wait_for_function("() => pad.caps.write === false")
    before = unsent.evaluate(STROKES)
    draw_embedded(unsent, [(300, 100), (400, 110)])
    assert unsent.evaluate(STROKES) == before
    unsent.evaluate("() => { pad.open('q1').catch(() => {}); }")
    unsent.wait_for_function("() => pad.caps.write === true && pad.snapshot().strokes.length === 3")
    draw_embedded(unsent, [(300, 100), (400, 110)])
    assert unsent.evaluate(STROKES) == 4
    unsent.evaluate("() => sessionStorage.removeItem('cut')")
    assert back_to_writing(unsent, server) == 4


OPEN = "([id, options]) => pad.open(id, options).then(() => 'open', (err) => err.message)"


def test_writing_goes_on_when_a_read_only_view_cannot_be_opened(browser, server):
    """只读打开一块不存在的白板，失败了：还在原来那块上，照样能写、照样送到。"""
    install_demo_app(server)
    page = open_demo(browser, server.port)
    draw_embedded(page, [(100, 300), (200, 310)])
    assert page.evaluate(OPEN, ["missing", {"readonly": True}]) == "board"
    for y in (400, 500):
        draw_embedded(page, [(100, y), (200, y + 10)])
    assert page.evaluate(STROKES) == 3
    assert poll_page(page, f"async () => (await ({SAVED_OPS})()) === 0", timeout=15_000)
    assert len(space_strokes(server, "demo", "q1")) == 3


def test_a_read_only_view_stays_read_only_when_another_board_cannot_be_opened(browser, server):
    """只读看着一块，想打开另一块来写，失败了：还是只读。"""
    install_demo_app(server)
    open_demo(browser, server.port)  # 建好第 1 题
    page = open_demo(browser, server.port)
    page.goto(answers_page(server))
    page.wait_for_function(PAD_READY)
    assert page.evaluate(OPEN, ["missing", {}]) == "board"
    assert page.evaluate("() => pad.caps.write") is False
    draw_embedded(page, [(100, 300), (200, 310)])
    assert page.evaluate(STROKES) == 0


# 服务端的每句话都晚一点到，先后不变：第二次 open 总在第一次的回答之前发出去
SLOW_ANSWERS = """window.WebSocket = class extends WebSocket {
  set onmessage(listener) { super.onmessage = listener && ((event) => setTimeout(() => listener(event), 200)); }
  send(text) {
    super.send(text);
    if (JSON.parse(text).board === 'missing') window.asked = true;
  }
};"""


@pytest.mark.parametrize("writing", [True, False])
def test_the_answer_to_a_replaced_open_does_not_change_the_later_one(browser, server, writing):
    """打开一块不存在的，没等回答又打开第 1 题：前一次的失败晚到，后一次照样成功，能不能写看后一次。"""
    install_demo_app(server)
    page = open_demo(browser, server.port)
    page.add_init_script(SLOW_ANSWERS)
    page.reload()
    page.wait_for_function(PAD_READY)
    first, second = {"readonly": writing}, {"readonly": not writing}
    answers = page.evaluate(
        """async ([first, second]) => {
          const one = pad.open('missing', first).then(() => 'open', (err) => err.message);
          while (!window.asked) await new Promise((resolve) => setTimeout(resolve)); // 发出去了，回答还没到
          const two = pad.open('q1', second).then(() => 'open', (err) => err.message);
          return Promise.all([one, two]);
        }""",
        [first, second],
    )
    assert answers == ["superseded", "open"]
    assert page.evaluate("() => pad.caps.write") is writing
    draw_embedded(page, [(100, 300), (200, 310)])
    assert page.evaluate(STROKES) == (1 if writing else 0)
    assert poll_page(page, f"async () => (await ({SAVED_OPS})()) === 0", timeout=15_000)
    assert len(space_strokes(server, "demo", "q1")) == (1 if writing else 0)
