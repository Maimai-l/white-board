"""应用更新后换了画页面的方式：设备上存着的旧页图要自己换成新的（033 的「B11 的旧图」）。

页图让浏览器存一年。这里在真的浏览器里翻过一页，停掉应用，换一种画法再起来，像用户更新了应用。
"""

import io

import pytest

from e2e.support import new_page, prepare, wait_online
from e2e.test_pdf_paging import import_paper, wait_open
from whiteboard import docs, models

Image = pytest.importorskip("PIL.Image")
RED, BLUE = (220, 30, 30), (30, 30, 220)


def draw_pages_in(monkeypatch, color, version):
    """这个版本的应用把每一页画成一个颜色。"""

    def render(path, index, width):
        buffer = io.BytesIO()
        Image.new("RGB", (width, round(width * 1.41)), color).save(buffer, "JPEG")
        return buffer.getvalue(), "image/jpeg"

    monkeypatch.setattr(docs, "render_page", render)
    monkeypatch.setattr(models, "DOC_RENDER", version, raising=False)
    docs._page_cache.clear()


def wait_color(page, color, timeout=15):
    """等屏幕中间变成这个颜色：页图是整页一个颜色的。"""
    for _ in range(timeout * 10):
        image = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
        got = image.getpixel((image.width // 2, image.height // 2))
        if all(abs(a - b) < 40 for a, b in zip(got, color)):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"屏幕中间是 {got}，应该是 {color}")


def test_an_update_replaces_the_old_page_images(browser, make_server, monkeypatch):
    draw_pages_in(monkeypatch, RED, 1)
    first = make_server()
    page = prepare(new_page(browser))
    page.goto(f"http://127.0.0.1:{first.port}/")
    wait_online(page)
    import_paper(first.port, pages=3)
    wait_open(page, 3)
    wait_color(page, RED)

    first.stop()
    page.wait_for_function("() => !whiteboard.net.online")
    wait_color(page, RED)  # 断着的时候旧图照样看得见

    draw_pages_in(monkeypatch, BLUE, 2)
    make_server(port=first.port)
    wait_online(page, timeout=20000)
    wait_color(page, BLUE)  # 没有重新打开页面，连上就换

    page.reload()  # 重新打开：先用本机存着的白板，图也是新的
    wait_open(page, 3)
    wait_color(page, BLUE)
