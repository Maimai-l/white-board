"""加一种新内容（docs/backlog/034-decoupling.md 第 12 条）：前后端各登记一行，别的代码不动，
就能存、同步、撤销、选中、移动、缩放、导出。登记的是只在测试里有的「印章」（tests/stamp_kind.py、.js）。
"""

from __future__ import annotations

import io
import re

import pytest

pytest.importorskip("PIL.Image")
pytest.importorskip("pypdfium2")

from PIL import Image  # noqa: E402

from e2e.screen import count, shot  # noqa: E402
from e2e.support import new_page, wait_online  # noqa: E402
from e2e.test_export_dialog import EXPORT, download  # noqa: E402
from e2e.test_mac_select import DOTS, OUTLINE, TOOL, mouse_path, note  # noqa: E402
from stamp_kind import PAGE_FILE, PAGE_LINE, a_stamp, registered  # noqa: E402

STAMP = "() => { const s = whiteboard.state.byId.get('stamp1'); return s && { p: s.p, src: s.src, color: s.color }; }"
# 印章的框在页面上的位置 [x0, y0, x1, y1]
ON_SCREEN = """() => {
  const p = whiteboard.state.byId.get('stamp1').p;
  const r = document.getElementById('stage').getBoundingClientRect();
  const [a, b] = [whiteboard.viewport.toScreen(p[0], p[1]), whiteboard.viewport.toScreen(p[3], p[4])];
  return [a[0] + r.left, a[1] + r.top, b[0] + r.left, b[1] + r.top];
}"""
AT = "([x, y]) => { const s = whiteboard.state.byId.get('stamp1'); return s && Math.abs(s.p[0] - x) < 1 && Math.abs(s.p[1] - y) < 1; }"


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
    x, y = mac.evaluate("() => { const at = whiteboard.toWorld(600, 350); return [at[0], at[1]]; }")
    mac.evaluate("(stamp) => whiteboard.insertStrokes([stamp])", a_stamp(at=(x, y), size=(160, 80)))
    other.wait_for_function(STAMP)
    return mac.evaluate(ON_SCREEN)


@pytest.mark.webkit
def test_a_registered_kind_is_drawn_synced_moved_resized_and_undone(browser, stamp_server):
    server = stamp_server()
    mac = open_with_stamps(browser, server.port, "mac")
    other = open_with_stamps(browser, server.port, "ipad")
    mouse_path(mac, [(300, 300), (400, 330)])
    x0, y0, x1, y1 = put_stamp(mac, other)
    first = mac.evaluate(STAMP)
    assert other.evaluate(STAMP) == first and first["src"] == "one"
    solid = ((x0 + x1) / 2 + 3, y0 + 3, x1 - 3, y1 - 3)
    for page in (mac, other):
        page.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    assert count(shot(mac, solid), red) > 0.9 * (solid[2] - solid[0]) * (solid[3] - solid[1])

    # 点一下选中，拖走，另一台跟着动；撤销回到原处
    mac.click(TOOL.format("选择"))
    middle = ((x0 + x1) / 2, (y0 + y1) / 2)
    mac.mouse.click(*middle)
    mac.wait_for_selector(OUTLINE, state="visible")
    assert note(mac) == "已选 1 项"
    k = 1 / mac.evaluate("() => whiteboard.viewport.scale")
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
        "(w) => { const s = whiteboard.state.byId.get('stamp1'); return s.p[3] - s.p[0] > w * 1.15; }",
        arg=first["p"][3] - first["p"][0],
    )
    bigger = other.evaluate(STAMP)
    (w, h), (w0, h0) = ((p[3] - p[0], p[4] - p[1]) for p in (bigger["p"], first["p"]))
    assert abs(w / h - w0 / h0) < 0.05 and bigger["src"] == "one"

    # 删掉再撤销：一个字段不少
    mac.keyboard.press("Backspace")
    other.wait_for_function("() => !whiteboard.state.strokes.length")
    mac.keyboard.press("Meta+z")
    other.wait_for_function(STAMP)
    assert other.evaluate(STAMP) == bigger


def test_a_registered_kind_is_still_there_after_a_restart_and_is_exported(browser, stamp_server):
    server = stamp_server()
    mac = open_with_stamps(browser, server.port, "mac")
    other = open_with_stamps(browser, server.port, "ipad")
    mouse_path(mac, [(300, 300), (400, 330)])
    put_stamp(mac, other)
    first = mac.evaluate(STAMP)
    port = server.port
    server.stop()
    stamp_server(port=port)
    fresh = open_with_stamps(browser, port, "mac")
    fresh.wait_for_function(STAMP)
    assert fresh.evaluate(STAMP) == first
    assert not fresh.evaluate("() => whiteboard.locked"), "自己认识的白板不该锁住"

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
