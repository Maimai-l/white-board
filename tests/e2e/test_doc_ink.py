"""文档板上只能写在页上（用户 2026-12-01 定的）：页与页之间的空隙和页外是底色，不是纸。

笔落在空隙里不出字（改成拖动画面）；从页上写出页边的部分在屏幕上裁掉，和导出时一样。
这里像用户一样用鼠标在 Mac 上写，只看白板上有没有多出一笔、屏幕上那一点是什么颜色。
"""

from __future__ import annotations

from e2e.support import open_mac, wait_strokes
from e2e.test_doc_pages import drop_pdf, wait_doc

# 第 i 页上下沿在屏幕上的 y，和页面左右沿的 x
SHEETS = """() => {
  const v = whiteboard.viewport;
  const top = whiteboard.input.stage.getBoundingClientRect().top;
  return whiteboard.state.layers.filter((l) => l.sheet).map((l) => ({
    top: top + l.y * v.scale + v.y, bottom: top + (l.y + l.height) * v.scale + v.y,
    left: l.x * v.scale + v.x, right: (l.x + l.width) * v.scale + v.x }));
}"""

# 屏幕上 (x, y) 那一点在白板画布上的颜色（0-255 的 RGB）
PIXEL = """([x, y]) => {
  const canvas = document.getElementById('base');
  const rect = canvas.getBoundingClientRect();
  const k = canvas.width / rect.width;
  const d = canvas.getContext('2d').getImageData(Math.round((x - rect.left) * k), Math.round((y - rect.top) * k), 1, 1).data;
  return [d[0], d[1], d[2]];
}"""


def darkest(mac, x, y):
    """(x, y) 左右各两个像素里最暗的那一点（RGB 加起来）：缩小时线只有一两个像素宽，落点可能偏一个像素。"""
    return min(sum(mac.evaluate(PIXEL, [x + dx, y])) for dx in (-2, -1, 0, 1, 2))


def two_page_board(mac):
    before = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", 2)
    mac.click(".import-dialog .lib-btn.primary")
    mac.locator(".import-dialog").wait_for(state="detached")
    wait_doc(mac, before)
    # 缩小一点，两页之间的空隙整个在屏幕上
    mac.evaluate(
        "() => { const v = whiteboard.viewport; v.scale = 0.6; v.x = 300; v.y = -200;"
        " whiteboard.renderer.requestFull(); }"
    )
    mac.wait_for_function(f"() => ({SHEETS})()[1].top < innerHeight - 100")
    return mac.evaluate(SHEETS)


def stroke(mac, points):
    mac.mouse.move(*points[0])
    mac.mouse.down()
    for point in points[1:]:
        mac.mouse.move(*point, steps=3)
    mac.mouse.up()


def test_a_stroke_starting_between_pages_writes_nothing(browser, server):
    mac = open_mac(browser, server.port)
    sheets = two_page_board(mac)
    x = (sheets[0]["left"] + sheets[0]["right"]) / 2
    gap = (sheets[0]["bottom"] + sheets[1]["top"]) / 2
    stroke(mac, [(x, gap), (x + 30, gap + 2), (x + 60, gap)])
    mac.wait_for_timeout(300)  # 要是会落笔，这段时间里笔画就提交了
    assert mac.evaluate("() => whiteboard.state.strokes.length") == 0


def test_ink_running_off_a_page_is_cut_at_the_page_edge(browser, server):
    mac = open_mac(browser, server.port)
    sheets = two_page_board(mac)
    x = (sheets[0]["left"] + sheets[0]["right"]) / 2
    inside = sheets[0]["bottom"] - 40
    gap = (sheets[0]["bottom"] + sheets[1]["top"]) / 2
    stroke(mac, [(x, inside), (x, gap), (x, gap + 1)])  # 从第一页写进空隙
    wait_strokes(mac, 1)
    mac.evaluate("() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))")
    on_page = darkest(mac, x, inside + 10)
    in_gap = darkest(mac, x, gap - 1)
    assert on_page < 200, on_page  # 页上是黑色的笔迹
    assert in_gap > 600, in_gap  # 空隙里还是底色，没有笔迹
