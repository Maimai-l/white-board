"""在 iPad 上翻真的 PDF（backlog 031，用户：「目前 pdf 阅读，翻页性能问题还是比较严重，ipad 很容易卡顿」）。

用自己生成的、有文字和照片的 PDF（空白页测不出页图的事），像人一样用手指翻，只看屏幕和发出的取图请求：
顺着往下读、快翻一大段、翻回头、拖页码滑条跳到后面。
"""

from __future__ import annotations

import io
import re
import threading
import urllib.request

import pytest

from e2e.support import new_page, open_mac, prepare, wait_online, wait_strokes
from e2e.test_page_scrubber import CURRENT
from e2e.test_pan_render import (
    LATER_STROKE,
    SETTLED,
    full_redraw_shot,
    gesture,
    open_tablet,
    scribble,
    shot,
    still,
)
from fixtures.paper_pdf import paper_pdf
from whiteboard import docs, models

Image = pytest.importorskip("PIL.Image")
ImageChops = pytest.importorskip("PIL.ImageChops")

# 「清楚的图」：这台平板一页铺满要 2360 像素，比 1600 大的那一档
SHARP = 1600
DOC_URL = re.compile(r"/api/doc/[^/]+/(\d+)\?w=(\d+)")


def import_paper(port, pages=15):
    """Mac 那边导入一份 PDF（和拖进窗口走同一个接口），iPad 上当前的白板跟着换成它。"""
    url = f"http://127.0.0.1:{port}/api/doc?name=paper.pdf"
    urllib.request.urlopen(urllib.request.Request(url, data=paper_pdf(pages), method="POST")).read()


class Fetches:
    """这台设备发出的取页图请求，按先后：``(第几页, 宽度)``。"""

    def __init__(self, page):
        self.all = []
        page.on("request", self._seen)

    def _seen(self, request):
        found = DOC_URL.search(request.url)
        if found:
            self.all.append((int(found[1]), int(found[2])))

    def sharp(self):
        return [page for page, width in self.all if width > SHARP]


def wait_open(page, pages):
    page.wait_for_function("(n) => whiteboard.state.layers.filter((l) => l.sheet).length === n", arg=pages)
    page.wait_for_function(SETTLED)


def page_pixels(image):
    """屏幕上这一块里深色像素占多少：有正文的页大约一成，没有图的白纸接近零。"""
    return sum(image.histogram()[:140]) / (image.width * image.height)


def wait_text(page, timeout=10):
    """等屏幕上出现正文，返回那张截图；一直是白纸就返回 None。"""
    for _ in range(timeout * 10):
        image = shot(page)
        if page_pixels(image) > 0.03:
            return image
        page.wait_for_timeout(100)
    return None


def edges(image):
    """清楚程度：左右相邻像素差的平均。小图放大之后字是糊的，差得多。"""
    moved = ImageChops.offset(image, 1, 0)
    diff = ImageChops.difference(image, moved)
    return sum(v * n for v, n in enumerate(diff.histogram())) / (image.width * image.height)


def wait_sharp(page, timeout=15):
    """等屏幕上的页图稳定下来：有正文，连着两张截图一样。"""
    last = None
    for _ in range(timeout * 5):
        image = shot(page)
        if last is not None and ImageChops.difference(image, last).getbbox() is None and page_pixels(image) > 0.03:
            return image
        last = image
        page.wait_for_timeout(200)
    raise AssertionError("页图一直没有稳定下来")


# 记下视野还在动（最后一次动过后 60 ms 以内）时底层画布整屏重画了几次
WATCH = """() => {
  const r = whiteboard.renderer;
  const w = (window.__watch = { full: 0, frames: 0 });
  let key = '';
  let moved = 0;
  let was = r.stats.full;
  const loop = (now) => {
    const v = whiteboard.viewport;
    const next = [v.x, v.y, v.scale].join();
    if (next !== key) moved = now;
    if (key && now - moved < 60) { w.frames += 1; w.full += r.stats.full - was; }
    was = r.stats.full;
    key = next;
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}"""


# 一口气快翻：手指一下接一下地划，每下 5 帧、中间只隔 2 帧，直到屏幕中间是第 ``until`` 页
# （从 0 起；比现在靠前就往回翻）。
# 在页面里按动画帧发，不经过 Playwright 一来一回：那样两下之间会空出两三百毫秒，就不是「快翻」了
FLIP_UNTIL = """(until) => new Promise((done) => {
  const stage = document.getElementById('stage');
  const fire = (type, y) => stage.dispatchEvent(new PointerEvent(type, {
    clientX: 590, clientY: y, pointerType: 'touch', pointerId: 31, pressure: type === 'pointerup' ? 0 : 0.5,
    buttons: type === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true, isPrimary: true,
  }));
  const current = () => whiteboard.currentDocPage().index;
  const back = until < current();
  let n = 0;
  const frame = () => {
    const step = n++ % 8;
    const y = back ? 100 + Math.min(step, 5) * 120 : 700 - Math.min(step, 5) * 120;
    if (step === 0) fire('pointerdown', y);
    else if (step <= 5) fire('pointermove', y);
    if (step === 5) {
      fire('pointerup', y);
      if (back ? current() <= until : current() >= until) return done();
    }
    requestAnimationFrame(frame);
  };
  frame();
})"""


def test_turning_fifteen_pages_never_repaints_the_screen_under_the_finger(browser, server):
    """顺着翻完 15 页：手没停时没有整屏重画；清楚的图每页最多取一次；停下后页图清楚、笔迹在原位。"""
    import_paper(server.port)
    page = open_tablet(browser, server.port)
    fetches = Fetches(page)
    page.reload()
    wait_open(page, 15)
    scribble(page, 4)
    wait_sharp(page)
    page.evaluate(WATCH)
    page.evaluate(FLIP_UNTIL, 14)
    page.wait_for_function(SETTLED)
    watched = page.evaluate("() => window.__watch")
    assert watched["frames"] > 20  # 真的量到了手在动的那些帧
    assert watched["full"] == 0, watched
    after = wait_sharp(page)
    sharp = fetches.sharp()
    assert len(sharp) == len(set(sharp)), fetches.all  # 每页清楚的图最多取一次
    assert 14 in sharp
    diff = ImageChops.difference(after, full_redraw_shot(page))
    assert sum(diff.get_flattened_data()) / (diff.width * diff.height) < 1.0

    page.evaluate(FLIP_UNTIL, 0)  # 翻回开头：第一页上写的字还在原位
    page.wait_for_function(SETTLED)
    assert page.evaluate("() => window.__watch.full") == 0
    wait_strokes(page, 4)
    back = wait_sharp(page)
    diff = ImageChops.difference(back, full_redraw_shot(page))
    assert sum(diff.get_flattened_data()) / (diff.width * diff.height) < 1.0


def test_after_flipping_far_the_page_you_stop_at_is_asked_for_before_the_ones_passed(browser, server):
    """快翻一大段再停：停下那一页清楚的图，先于一路经过的页。"""
    import_paper(server.port, 40)
    page = open_tablet(browser, server.port)
    wait_open(page, 40)
    wait_sharp(page)
    fetches = Fetches(page)
    page.evaluate(FLIP_UNTIL, 20)
    page.wait_for_function(SETTLED)
    wait_sharp(page)
    stopped = page.evaluate(CURRENT)
    assert stopped >= 20
    # 开头几页在翻之前就备好了，不算；路过的页一页都没有抢在停下的这一页前面
    order = [index for index in fetches.sharp() if index > 4]
    assert order, fetches.all
    assert abs(order[0] - stopped) <= 1, (stopped, fetches.all)
    assert not [index for index in order if index < stopped - 2], (stopped, fetches.all)


@pytest.mark.webkit
def test_pages_just_read_are_still_there_when_the_mac_is_slow(browser, server):
    """往下读了几页再翻回去：刚看过的页马上就有，不用等 Mac（这时 Mac 一张图也不回）。"""
    import_paper(server.port)
    page = open_tablet(browser, server.port)
    wait_open(page, 15)
    wait_sharp(page)
    for index in range(1, 4):  # 一页一页看到第 4 页
        while page.evaluate(CURRENT) < index:
            gesture(page, still([[(590, 650 - 400 * i / 12)] for i in range(13)]))
        page.wait_for_function(SETTLED)
        wait_sharp(page)
    page.route(DOC_URL, lambda route: None)  # 从这里起取图一律没有回音
    while page.evaluate(CURRENT) > 1:  # 翻回第 2 页
        gesture(page, still([[(590, 200 + 400 * i / 12)] for i in range(13)]))
        assert page_pixels(shot(page)) > 0.03  # 每翻一下屏幕上都有正文，没有出现空白页
    page.wait_for_function(SETTLED)
    assert page_pixels(shot(page)) > 0.03


@pytest.mark.webkit
def test_jumping_with_the_scrubber_shows_the_page_before_its_sharp_image_arrives(browser, server):
    """拖滑条跳到很后面：清楚的图还没到，先看到小图放大的这一页；到了再变清楚。"""
    import_paper(server.port, 40)
    page = open_tablet(browser, server.port)
    wait_open(page, 40)
    wait_sharp(page)
    held = []
    release = threading.Event()

    def later(route):
        found = DOC_URL.search(route.request.url)
        if int(found[2]) > 1024 and not release.is_set():
            held.append(route)
        else:
            route.continue_()

    page.route(DOC_URL, later)
    gesture(page, [[(590, 500 - 60 * i / 4)] for i in range(5)])
    page.wait_for_function("() => document.querySelector('.scrubber').dataset.state !== 'hidden'")
    thumb = page.locator(".scrubber-hit").bounding_box()
    track = page.locator(".scrubber").bounding_box()
    x, y = thumb["x"] + thumb["width"] / 2, thumb["y"] + thumb["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, track["y"] + track["height"] * 0.7, steps=12)
    page.mouse.up()
    page.wait_for_function(f"() => ({CURRENT})() >= 20")
    preview = wait_text(page)
    assert preview is not None, "停下之后一直是白纸"
    release.set()
    for route in held:
        route.continue_()
    page.wait_for_function(SETTLED)
    sharp = wait_sharp(page)
    for _ in range(50):
        if edges(sharp) > edges(preview) * 1.1:
            break
        page.wait_for_timeout(100)
        sharp = shot(page)
    assert edges(sharp) > edges(preview) * 1.1


@pytest.mark.webkit
def test_zooming_turning_the_ipad_and_a_stroke_from_the_mac_all_leave_the_page_as_it_should_be(browser, server):
    """放大看细节再翻、翻的时候 Mac 在同一份文档上写字、转成竖屏再翻：每次停下后和整屏重画的一样，有正文。"""
    import_paper(server.port)
    mac = open_mac(browser, server.port)
    page = open_tablet(browser, server.port)
    wait_open(page, 15)
    wait_sharp(page)

    def check():
        page.wait_for_function(SETTLED)
        after = wait_sharp(page)
        diff = ImageChops.difference(after, full_redraw_shot(page))
        assert sum(diff.get_flattened_data()) / (diff.width * diff.height) < 1.0

    down = [[(590, 700 - 500 * i / 30)] for i in range(31)]
    scale = page.evaluate("() => whiteboard.viewport.scale")
    gesture(page, [[(590 - (60 + 4 * i), 410), (590 + 60 + 4 * i, 410)] for i in range(21)])
    assert page.evaluate("() => whiteboard.viewport.scale") > scale * 1.2
    check()

    points = [[500 + t * 10, 380 + t * 3] for t in range(25)]
    gesture(page, down, at=(8, lambda: mac.evaluate(LATER_STROKE, points)))
    wait_strokes(page, 1)
    check()

    page.set_viewport_size({"width": 820, "height": 1180})
    page.wait_for_function("() => whiteboard.renderer.viewW === 820")
    check()
    gesture(page, down)
    check()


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
    """应用更新后换了画页面的方式：设备上存着的旧页图要自己换成新的（033 的「B11 的旧图」）。

    页图让浏览器存一年。这里在真的浏览器里翻过一页，停掉应用，换一种画法再起来，像用户更新了应用。
    """
    draw_pages_in(monkeypatch, RED, 1)
    first = make_server()
    page = prepare(new_page(browser))
    page.goto(f"http://127.0.0.1:{first.port}/")
    wait_online(page)
    import_paper(first.port, pages=3)
    wait_open(page, 3)
    wait_color(page, RED)

    first.stop()
    page.wait_for_function("() => !__t.online()")
    wait_color(page, RED)  # 断着的时候旧图照样看得见

    draw_pages_in(monkeypatch, BLUE, 2)
    make_server(port=first.port)
    wait_online(page, timeout=20000)
    wait_color(page, BLUE)  # 没有重新打开页面，连上就换

    page.reload()  # 重新打开：先用本机存着的白板，图也是新的
    wait_open(page, 3)
    wait_color(page, BLUE)
