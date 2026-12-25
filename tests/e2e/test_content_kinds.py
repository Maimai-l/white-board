"""加一种新内容（docs/backlog/034-decoupling.md 第 12 条）：前后端各登记一行，别的代码不动，
就能存、同步、撤销、选中、移动、缩放、导出。登记的是只在测试里有的「印章」（tests/stamp_kind.py、.js）。
"""

from __future__ import annotations

import io
import json
import re
import zlib

import pytest

pytest.importorskip("PIL.Image")
pytest.importorskip("pypdfium2")

from PIL import Image  # noqa: E402

from e2e.screen import count, shot  # noqa: E402
from e2e.support import (  # noqa: E402
    draw,
    gone,
    new_page,
    open_pages,
    pick_pixel_eraser,
    poll_page,
    stroke_count,
    wait_online,
    wait_strokes,
)
from e2e.test_export_dialog import EXPORT, download  # noqa: E402
from e2e.test_mac_select import DOTS, OUTLINE, TOOL, mouse_path, note  # noqa: E402
from e2e.test_text import EDITOR, TEXT_MAC  # noqa: E402
from inksync import codec, models  # noqa: E402
from inksync.storage import FILE_VERSION  # noqa: E402
from whiteboard.store import BoardStore  # noqa: E402
from stamp_kind import PAGE_FILE, PAGE_LINE, a_stamp, registered  # noqa: E402

STAMP = "() => __t.strokeFields('stamp1')"
AT = "([x, y]) => { const s = __t.strokeFields('stamp1'); return s && Math.abs(s.p[0] - x) < 1 && Math.abs(s.p[1] - y) < 1; }"


def red(r, g, b):
    return r > 180 and g < 100 and b < 100


@pytest.fixture
def stamp_server(make_server):
    with registered():
        yield make_server


def open_with_stamps(browser, port, role):
    """页面的 kinds.js 多一行登记，印章自己的文件在旁边。"""
    page = new_page(browser, viewport=(1200, 800))

    def table(route):
        answer = route.fetch()
        route.fulfill(response=answer, body=f"{answer.text()}\n{PAGE_LINE}\n")

    script = {"content_type": "text/javascript", "body": PAGE_FILE.read_text(encoding="utf-8")}
    page.route(re.compile(r"/inksync/kinds\.js"), table)
    page.route(re.compile(r"/inksync/stamp_kind\.js"), lambda route: route.fulfill(**script))
    page.goto(f"http://127.0.0.1:{port}/?role={role}")
    wait_online(page)
    return page


def put_stamp(mac, other):
    """放一枚印章在屏幕中间，返回它在 Mac 屏幕上的位置。"""
    x, y = mac.evaluate("() => { const at = __t.toBoard(600, 350); return [at[0], at[1]]; }")
    mac.evaluate("(stamp) => __t.addStrokes([stamp])", a_stamp(at=(x, y), size=(160, 80)))
    other.wait_for_function(STAMP)
    p = mac.evaluate(STAMP)["p"]
    return mac.evaluate("([a, b, c, d]) => [...__t.toWindow(a, b), ...__t.toWindow(c, d)]", [p[0], p[1], p[3], p[4]])


@pytest.mark.webkit
def test_a_registered_kind_is_drawn_synced_moved_resized_and_undone(browser, stamp_server):
    server = stamp_server()
    mac = open_with_stamps(browser, server.port, "mac")
    other = open_with_stamps(browser, server.port, "ipad")
    mouse_path(mac, [(300, 300), (400, 330)])
    x0, y0, x1, y1 = put_stamp(mac, other)
    first = other.evaluate(STAMP)
    assert first["src"] == "one" and first["p"] == mac.evaluate(STAMP)["p"]
    solid = ((x0 + x1) / 2 + 3, y0 + 3, x1 - 3, y1 - 3)
    for page in (mac, other):
        page.wait_for_function("() => __t.drawn()")
    assert count(shot(mac, solid), red) > 0.9 * (solid[2] - solid[0]) * (solid[3] - solid[1])

    # 点一下选中，拖走，另一台跟着动；撤销回到原处
    mac.click(TOOL.format("选择"))
    middle = ((x0 + x1) / 2, (y0 + y1) / 2)
    mac.mouse.click(*middle)
    mac.wait_for_selector(OUTLINE, state="visible")
    assert note(mac) == "已选 1 项"
    k = 1 / mac.evaluate("() => __t.scale()")
    mouse_path(mac, [middle, (middle[0] + 100, middle[1] + 60)], steps=8)
    start = first["p"][:2]
    other.wait_for_function(AT, arg=[start[0] + 100 * k, start[1] + 60 * k])
    mac.keyboard.press("Meta+z")
    other.wait_for_function(AT, arg=start)
    assert other.evaluate(STAMP) == first

    # 框选印章和那一笔，拉右下角：两样一起变大，左上角不动，印章自己的字段还在
    mac.keyboard.press("Escape")
    loop = [(250, 250), (x1 + 40, 250), (x1 + 40, y1 + 40), (250, y1 + 40), (250, 250)]
    mouse_path(mac, loop, steps=8)
    assert note(mac) == "已选 2 项"
    dots = [mac.locator(DOTS).nth(i).bounding_box() for i in range(4)]
    corner = max(((d["x"] + d["width"] / 2, d["y"] + d["height"] / 2) for d in dots), key=sum)
    mouse_path(mac, [corner, (corner[0] + 200, corner[1] + 200)], steps=8)
    other.wait_for_function(
        "(w) => { const s = __t.strokeFields('stamp1'); return s.p[3] - s.p[0] > w * 1.15; }",
        arg=first["p"][3] - first["p"][0],
    )
    bigger = other.evaluate(STAMP)
    (w, h), (w0, h0) = ((p[3] - p[0], p[4] - p[1]) for p in (bigger["p"], first["p"]))
    assert abs(w / h - w0 / h0) < 0.05 and bigger["src"] == "one"

    # 删掉再撤销：一个字段不少
    mac.keyboard.press("Backspace")
    wait_strokes(other, 0)
    mac.keyboard.press("Meta+z")
    other.wait_for_function(STAMP)
    assert other.evaluate(STAMP) == bigger


def test_a_registered_kind_is_still_there_after_a_restart_and_is_exported(browser, stamp_server):
    server = stamp_server()
    mac = open_with_stamps(browser, server.port, "mac")
    other = open_with_stamps(browser, server.port, "ipad")
    mouse_path(mac, [(300, 300), (400, 330)])
    put_stamp(mac, other)
    first = other.evaluate(STAMP)
    port = server.port
    server.stop()
    stamp_server(port=port)
    fresh = open_with_stamps(browser, port, "mac")
    fresh.wait_for_function(STAMP)
    assert fresh.evaluate(STAMP) == first
    assert fresh.locator(".dialog.locked").count() == 0, "自己认识的白板不该锁住"

    import pypdfium2 as pdfium

    fresh.click(EXPORT)
    fresh.wait_for_selector(".export-card")
    _, body = download(fresh, "导出")
    image = pdfium.PdfDocument(body)[0].render(scale=1).to_pil()
    assert count(image.convert("RGB"), red) > 500
    fresh.wait_for_selector(".export-card", state="hidden")
    fresh.click(EXPORT)
    fresh.wait_for_selector(".export-card")
    fresh.click('.export-seg button:has-text("PNG")')
    _, body = download(fresh, "导出")
    assert count(Image.open(io.BytesIO(body)).convert("RGB"), red) > 500


# 以后的版本写的一样内容：字段有空的、有套着的，一个都不能少
PHOTO = {
    **{"id": "photo", "tool": "photo", "color": "#e03131", "w": 300, "n": 1, "dev": "ipad"},
    **{"p": [-150, -60, 0, 150, 60, 0], "src": "assets/1.png", "crop": [0, 0.25, 1, 1]},
    **{"alt": None, "flip": False, "edit": {"light": 0.5, "steps": []}},
}


def newer_board(config, *more):
    """当前白板的文件换成更新的版本写的：两笔笔迹中间夹着一样这一版不认识的内容。``more`` 接在后面。"""
    store = BoardStore(config.data_dir)
    path = store.boards_dir / f"{store.current_id}.wbz"
    payload = json.loads(zlib.decompress(path.read_bytes()))
    lines = [
        {"id": name, "tool": "pen", "color": "#000000", "w": 4, "n": n, "p": [-100, y, 0.5, 0, y, 0.5, 100, y, 0.5]}
        for name, n, y in (("one", 0, -100), ("two", 2, 100))
    ]
    strokes = [lines[0], PHOTO, lines[1], *more]
    payload |= {"v": FILE_VERSION + 1, "strokes": [{**s, "p": codec.encode_points_b64(s["p"])} for s in strokes]}
    path.write_bytes(zlib.compress(json.dumps(payload).encode()))


def clear_board(page):
    page.click('#topright button[aria-label="白板设置"]')
    page.click('.panel-settings button:has-text("清空白板…")')
    page.click('.dialog button[title="清空"]')


@pytest.mark.webkit
def test_content_from_a_newer_version_survives_editing_the_board(browser, make_server):
    """更新的版本写的白板，在这里选「仍然编辑」：不认识的内容不画、点不中、擦不掉；
    写字、撤销、清空再撤销之后存回去，它还是一个字段不少。"""
    server = make_server(prepare=newer_board)
    mac, other = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    for page in (mac, other):
        gone(page, ".dialog.locked")
        # 白板的原点放到屏幕中间，三样都看得见
        page.evaluate("() => __t.lookAt(0, 0, 1)")
        page.wait_for_function("() => __t.drawn()")
    assert count(shot(mac, (300, 140, 1100, 700)), red) == 0, "不认识的内容画成了一条线"
    assert stroke_count(mac) == 3

    centre = mac.evaluate("() => __t.toWindow(0, 0)")
    # 像素橡皮从它中间划过去，再框选全部：只选中两笔笔迹
    pick_pixel_eraser(mac)
    mouse_path(mac, [(centre[0] - 40, centre[1]), (centre[0] + 40, centre[1])], steps=8)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(*centre)
    assert mac.locator(OUTLINE).count() == 0
    left, right, up, down = centre[0] - 200, centre[0] + 200, centre[1] - 160, centre[1] + 160
    mouse_path(mac, [(left, up), (right, up), (right, down), (left, down), (left, up)], steps=8)
    assert note(mac) == "已选 2 项"
    mac.keyboard.press("Escape")

    # 写一笔，清空，再撤销清空
    mac.click(TOOL.format("钢笔"))
    mouse_path(mac, [(300, 600), (400, 620)])
    wait_strokes(other, 4)
    clear_board(mac)
    wait_strokes(other, 0)
    mac.keyboard.press("Escape")
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 4)

    server.stop()
    store = BoardStore(server.config.data_dir)
    payload = json.loads(zlib.decompress((store.boards_dir / f"{store.current_id}.wbz").read_bytes()))
    [photo] = [s for s in payload["strokes"] if s["id"] == "photo"]
    assert {**photo, "p": codec.decode_points_b64(photo["p"])} == PHOTO
    assert models.sanitize_stroke(PHOTO) == PHOTO


# 把浏览器里存的白板内容改成 1.3.3 的页面存的样子：不认识的内容只剩笔迹也有的几项，也没有记是哪个版本存的
SAVED_BY_1_3_3 = """async () => {
  const [{ name }] = (await indexedDB.databases()).filter((db) => db.name.startsWith('inksync'));
  const wait = (r) => new Promise((ok, bad) => { r.onsuccess = () => ok(r.result); r.onerror = () => bad(r.error); });
  const db = await wait(indexedDB.open(name));
  const store = db.transaction('kv', 'readwrite').objectStore('kv');
  const [key] = (await wait(store.getAllKeys())).filter((one) => String(one).startsWith('board:'));
  const saved = await wait(store.get(key));
  delete saved.build;
  const bare = ({ id, tool, color, w, p, n, dev }) => ({ id, tool, color, w, p, n, dev });
  saved.strokes = saved.strokes.map(bare);
  await wait(store.put(saved, key));
  db.close();
  return { seq: saved.seq, epoch: saved.epoch, photo: saved.strokes.find(({ id }) => id === 'photo') };
}"""


@pytest.mark.webkit
@pytest.mark.parametrize("unsent", [False, True])
def test_a_page_of_the_old_version_left_its_copy_behind(browser, make_server, unsent):
    """Mac 升级时 iPad 还开着 1.3.3 的页面：它存在本机的那份里，不认识的内容已经没了自己的字段。新页面不能照着
    那份接着用，要向 Mac 取整块；断线时写了还没送到的一笔照样送到。"""
    server = make_server(prepare=newer_board)
    mac, ipad = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    for page in (mac, ipad):
        gone(page, ".dialog.locked")
    draw(ipad, [(300, 300), (360, 340), (430, 300)])
    wait_strokes(mac, 4)
    ipad.wait_for_function("() => __t.allSent()")
    count = 4
    if unsent:
        ipad.evaluate("() => __t.cutOff()")
        draw(ipad, [(300, 400), (360, 440), (430, 400)])
        count = 5
    # 等它把内容存进本机：不等的话，离开页面时才开始写，下一个地址读到的可能还没有
    assert poll_page(ipad, f"async () => (await __t.savedStrokes()) === {count}", timeout=15_000)
    address = ipad.url
    ipad.goto(f"http://127.0.0.1:{server.port}/inksync/kinds.js")
    saved = ipad.evaluate(SAVED_BY_1_3_3)
    assert "src" not in saved["photo"], "没有改成旧页面存的样子，这个测试什么也没测"
    assert saved["epoch"], "旧页面存的那份本来可以按序号接着用"

    ipad.goto(address)
    wait_online(ipad)
    wait_strokes(mac, count)
    ipad.wait_for_function("() => __t.strokeFields('photo').src === 'assets/1.png'")
    assert ipad.evaluate("() => __t.strokeFields('photo')") == mac.evaluate("() => __t.strokeFields('photo')")
    assert stroke_count(ipad) == count


def test_undoing_a_clear_brings_back_large_content_from_a_newer_version(browser, make_server):
    """几样加起来超过一条消息的上限，还有一样自己就超过：撤销清空以前送不到，断开重连之后还是同一条。"""
    sizes = {"a": 3_000_000, "b": 3_000_000, "c": 3_000_000, "d": 9_000_000}
    large = [
        {**PHOTO, "id": f"photo-{name}", "n": 10 + n, "src": name * size}
        for n, (name, size) in enumerate(sizes.items())
    ]
    server = make_server(prepare=lambda config: newer_board(config, *large))
    mac, other = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    for page in (mac, other):
        gone(page, ".dialog.locked")
    clear_board(mac)
    wait_strokes(other, 0)
    mac.keyboard.press("Escape")
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 7)
    mac.wait_for_function("() => __t.allSent()")
    for page in (mac, other):
        for stroke in large:
            fields = page.evaluate(
                "(id) => { const s = __t.strokeFields(id); return [s.tool, s.src.length, s.edit]; }", stroke["id"]
            )
            assert fields == ["photo", len(stroke["src"]), stroke["edit"]]


def test_undoing_a_clear_after_the_app_restarted_saves_nothing_as_a_pen(browser, make_server):
    """清空之后应用重启过，服务端不记得清掉了什么。放得下一条消息的整份发回来；放不下的不存成钢笔线，
    页面留着它并说出来。"""
    sizes = {"fits": 3_500_000, "large": 6_000_000}
    large = [{**PHOTO, "id": name, "n": 10 + n, "src": "x" * size} for n, (name, size) in enumerate(sizes.items())]
    server = make_server(prepare=lambda config: newer_board(config, *large))
    mac, other = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    for page in (mac, other):
        gone(page, ".dialog.locked")
    before = stroke_count(mac)
    clear_board(mac)
    wait_strokes(other, 0)
    mac.wait_for_function("() => __t.allSent()")
    server.stop()
    server = make_server(port=server.port)
    wait_online(mac)
    wait_online(other)
    mac.keyboard.press("Escape")
    mac.keyboard.press("Meta+z")
    wait_strokes(other, before - 1)
    mac.wait_for_selector('.notice:not(.leaving):has-text("部分内容无法同步")')
    assert mac.evaluate("() => __t.strokeFields('large').src.length") == sizes["large"]
    server.stop()
    store = BoardStore(server.config.data_dir)
    payload = json.loads(zlib.decompress((store.boards_dir / f"{store.current_id}.wbz").read_bytes()))
    saved = {s["id"]: (s["tool"], len(s.get("src", ""))) for s in payload["strokes"]}
    assert saved["fits"] == ("photo", sizes["fits"]) and "large" not in saved


@pytest.mark.webkit
def test_a_mask_on_content_the_eraser_cannot_touch_leaves_no_hole(browser, make_server):
    """不认识的内容带着遮罩：那块挖的是它自己，下面的笔迹不能跟着断开（导出也不断）。"""
    bite = {**PHOTO, "id": "bitten", "n": 5, "m": [[12, 0, -140, 0, 140]]}
    server = make_server(prepare=lambda config: newer_board(config, bite))
    mac, _ = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    gone(mac, ".dialog.locked")
    mac.evaluate("() => __t.lookAt(0, 0, 1)")
    mac.wait_for_function("() => __t.drawn()")
    x, y = mac.evaluate("() => __t.toWindow(0, -100)")
    ink = count(shot(mac, (x - 10, y - 6, x + 10, y + 6)), lambda r, g, b: r < 100 and g < 100 and b < 100)
    assert ink > 40, "遮罩把下面那一笔挖断了"


def test_text_typed_beside_unknown_content_does_not_take_its_height(browser, make_server):
    """打字的字号跟着附近手写字的高度走；不认识的内容不是手写字，不能照它的外框量。"""
    near = [{**PHOTO, "id": f"near{i}", "n": 10 + i, "p": [40 * i, 200, 0, 40 * i + 30, 245, 0]} for i in range(5)]
    server = make_server(prepare=lambda config: newer_board(config, *near))
    mac, _ = open_pages(browser, server.port)
    mac.wait_for_selector(".dialog.locked")
    mac.locator(".dialog.locked button.danger").click()
    gone(mac, ".dialog.locked")
    mac.evaluate("() => __t.lookAt(0, 200, 1)")
    mac.wait_for_function("() => __t.drawn()")
    for words, at in (("beside", (-20, 225)), ("far", (-300, 420))):
        mac.click(TEXT_MAC)
        mac.mouse.click(*mac.evaluate("([x, y]) => __t.toWindow(x, y)", list(at)))
        mac.wait_for_selector(EDITOR, state="visible")
        mac.keyboard.type(words)
        mac.keyboard.press("Escape")
        mac.keyboard.press("Escape")
    mac.wait_for_function("() => __t.texts().length === 2")
    sizes = {one["x"]: one["fs"] for one in mac.evaluate("() => __t.texts()")}
    assert sizes["beside"] == sizes["far"]
