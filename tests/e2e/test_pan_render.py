"""拖动、双指缩放、翻页时画布不再每帧重画（backlog 028）：手势中用 CSS 挪已画好的画布，停下
或隔一会儿再补露出来的边、缩放后再整屏画清楚。

这里看的都是屏幕上的样子：手势中笔迹跟着手指走；手势结束后屏幕和「同一视野下整屏重画一遍」
一模一样（补边没有接缝、没错位，缩放后不是放大的糊图）。整屏重画用 ``requestFull`` 做对照，
是测试专用的入口。
"""

from __future__ import annotations

import io

import pytest

from e2e.support import TABLET_UA, draw, fire, open_mac, prepare, wait_online, wait_page_ms, wait_strokes
from e2e.test_doc_pages import DROP_FILE, pdf_base64

Image = pytest.importorskip("PIL.Image")
ImageChops = pytest.importorskip("PIL.ImageChops")
ImageFilter = pytest.importorskip("PIL.ImageFilter")

# 整个文件都在 WebKit 上再跑一遍（make webkit）
pytestmark = pytest.mark.webkit

# 屏幕上不被工具栏、状态圆点挡住的一块（CSS 像素）
AREA = (120, 110, 1060, 700)
# 画布放回原处、视野停住（连着两帧没动：松手后的惯性也走完了）
SETTLED = """() => {
  const v = whiteboard.viewport;
  const key = [v.x, v.y, v.scale].join();
  const same = window.__settledKey === key;
  window.__settledKey = key;
  return same && !document.getElementById('base').style.transform;
}"""
NEXT_FRAME = "() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))"
VISIBLE_PAGES_LOADED = """() => {
  const r = whiteboard.renderer;
  const view = whiteboard.viewport.visibleRect(r.viewW, r.viewH);
  return whiteboard.state.layers.every((layer, i) => {
    if (!layer.src) return true;
    const box = r.images.box(i);
    const seen = box.x < view.x1 && box.x + box.w > view.x0 && box.y < view.y1 && box.y + box.h > view.y0;
    return !seen || !!r.images.get(i);
  });
}"""


# 在页面里排一笔鼠标笔画，马上返回（不等它画完）
LATER_STROKE = """(points) => setTimeout(() => {
  const stage = document.getElementById('stage');
  const fire = (type, [x, y]) => stage.dispatchEvent(new PointerEvent(type, {
    clientX: x, clientY: y, pointerType: 'mouse', pointerId: 1, pressure: 0.5,
    buttons: type === 'pointerup' ? 0 : 1, bubbles: true, cancelable: true, isPrimary: true,
  }));
  fire('pointerdown', points[0]);
  for (const point of points.slice(1)) fire('pointermove', point);
  fire('pointerup', points[points.length - 1]);
}, 0)"""


def open_tablet(browser, port):
    """一台 2 倍屏的触摸平板（和 iPad 一样的像素密度：挪画布按设备像素取整）。"""
    context = browser.new_context(
        viewport={"width": 1180, "height": 820}, device_scale_factor=2, has_touch=True, user_agent=TABLET_UA
    )
    page = prepare(context.new_page())
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def scribble(page, count=8):
    """用笔在屏幕中间写几笔弯弯曲曲的线。"""
    for i in range(count):
        x0 = 380 + (i % 4) * 110
        y0 = 280 + (i // 4) * 150
        points = [(x0 + t * 6, y0 + (30 if t % 2 else -30) + t * 2) for t in range(14)]
        draw(page, points)
    wait_strokes(page, count)
    # 笔刚离开屏幕的半秒里手指算手掌（防误触），等过去再用手指拖
    wait_page_ms(page, 550)


def shot(page):
    """屏幕上 AREA 那一块，灰度，CSS 像素一格。先等两帧：刚发的手指事件要下一帧才画出来。"""
    page.evaluate(NEXT_FRAME)
    png = page.screenshot(clip={"x": AREA[0], "y": AREA[1], "width": AREA[2] - AREA[0], "height": AREA[3] - AREA[1]})
    image = Image.open(io.BytesIO(png)).convert("L")
    return image.resize((AREA[2] - AREA[0], AREA[3] - AREA[1]))


def ink(image):
    return image.point(lambda v: 255 if v < 140 else 0)


def mismatch(a, b):
    """两张图的墨迹有多少对不上：对不上的像素 / 墨迹像素。允许 1 像素的抗锯齿差别。"""
    ma, mb = ink(a), ink(b)
    total = max(1, sum(1 for v in ma.get_flattened_data() if v) + sum(1 for v in mb.get_flattened_data() if v))
    # 各自放宽 1 像素再比，抗锯齿边上的那一圈不算错
    only_a = ImageChops.subtract(ma, mb.filter(ImageFilter.MaxFilter(3)))
    only_b = ImageChops.subtract(mb, ma.filter(ImageFilter.MaxFilter(3)))
    wrong = sum(1 for v in only_a.get_flattened_data() if v) + sum(1 for v in only_b.get_flattened_data() if v)
    return wrong / total


def full_redraw_shot(page):
    """同一视野整屏重画一遍之后的屏幕（对照）。"""
    page.evaluate("() => whiteboard.renderer.requestFull()")
    page.wait_for_function(SETTLED)
    return shot(page)


def gesture(page, frames, during=None, at=None):
    """手指手势：``frames`` 是每一刻各手指的位置；``during`` 在最后一次移动之后、抬起之前调用。
    ``at`` 是 ``(第几帧, 函数)``：拖到那一帧时调用，手不停。

    Chromium 上发真触摸事件（CDP）；WebKit 没有 CDP，往 #stage 上派发 touch 类型的指针事件。
    """
    if page.context.browser.browser_type.name == "chromium":
        cdp = page.context.new_cdp_session(page)

        def send(kind, frame):
            touches = [{"x": x, "y": y, "id": i + 1, "radiusX": 8, "radiusY": 8} for i, (x, y) in enumerate(frame)]
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [] if kind == "touchEnd" else touches})

        close = cdp.detach
    else:

        def send(kind, frame):
            name = {"touchStart": "down", "touchMove": "move", "touchEnd": "up"}[kind]
            for i, (x, y) in enumerate(frame):
                fire(page, name, x, y, "touch", 31 + i, 0 if name == "up" else 0.5)

        def close():
            pass

    result = None
    try:
        send("touchStart", frames[0])
        for index, frame in enumerate(frames[1:], 1):
            page.wait_for_timeout(16)
            send("touchMove", frame)
            if at is not None and at[0] == index:
                at[1]()
        if during is not None:
            result = during()
        send("touchEnd", frames[-1])
    finally:
        close()
    return result


def still(frames, count=10):
    """松手前停住一会儿（160 ms，超过甩动取样的 120 ms），不带惯性：翻到哪停在哪。"""
    return frames + [frames[-1]] * count


def shifted(image, dx, dy):
    """把图整体挪 (dx, dy)，空出来的地方是白的。"""
    out = Image.new("L", image.size, 255)
    out.paste(image, (dx, dy))
    return out


def test_dragging_moves_the_drawn_ink_with_the_finger_without_repainting_each_frame(browser, server):
    """一根手指拖：手势中笔迹跟着手指走；画布不是每帧都重画（只补几次边）；
    松手停下后屏幕和整屏重画的一样。"""
    page = open_tablet(browser, server.port)
    scribble(page)
    page.wait_for_function(SETTLED)
    before = shot(page)
    page.evaluate("() => { window.__drawsBefore = Object.assign({}, whiteboard.renderer.stats); }")

    dx, dy = -120, -90
    frames = [[(700 + dx * i / 20, 520 + dy * i / 20)] for i in range(21)]
    held = gesture(page, frames, during=lambda: shot(page))

    # 手还没抬：屏幕上的笔迹就是原来的样子挪了 (dx, dy)
    assert mismatch(held, shifted(before, dx, dy)) < 0.04

    draws = page.evaluate(
        """() => { const now = whiteboard.renderer.stats, was = window.__drawsBefore;
          return { full: now.full - was.full, scroll: now.scroll - was.scroll, moved: now.moved - was.moved }; }"""
    )
    # 拖动里一次整屏重画都没有；绝大多数帧只是挪图层，补边的次数少得多（停顿或隔 250 ms 才补）
    assert draws["full"] == 0, draws
    assert draws["moved"] >= 5 and draws["scroll"] * 2 <= draws["moved"], draws

    page.wait_for_function(SETTLED)
    after = shot(page)
    assert mismatch(after, shifted(before, dx, dy)) < 0.04
    assert mismatch(after, full_redraw_shot(page)) < 0.01


def test_a_long_drag_fills_in_the_edges_that_come_into_view(browser, server):
    """拖得远，原来屏幕外的笔迹挪进来：补上的边和整屏重画的一样，接缝处没有断线、错位。"""
    page = open_tablet(browser, server.port)
    scribble(page)
    # 把笔迹先挪到屏幕右下外面一半，再拖回来
    gesture(page, [[(800 - 450 * i / 15, 600 - 260 * i / 15)] for i in range(16)])
    page.wait_for_function(SETTLED)
    gesture(page, [[(350 + 450 * i / 40, 340 + 260 * i / 40)] for i in range(41)])
    page.wait_for_function(SETTLED)
    after = shot(page)
    assert sum(1 for v in ink(after).get_flattened_data() if v) > 500  # 笔迹真的回到屏幕上了
    assert mismatch(after, full_redraw_shot(page)) < 0.01


def test_pinching_scales_the_ink_and_redraws_it_sharp_when_the_fingers_stop(browser, server):
    """双指张开：手势中笔迹跟着放大；停下后整屏重画清楚，不是放大的糊图。"""
    page = open_tablet(browser, server.port)
    scribble(page)
    page.wait_for_function(SETTLED)
    scale = page.evaluate("() => whiteboard.viewport.scale")
    frames = [[(590 - (60 + 4 * i), 410), (590 + 60 + 4 * i, 410)] for i in range(21)]
    gesture(page, frames)
    assert page.evaluate("() => whiteboard.viewport.scale") > scale * 1.5
    page.wait_for_function(SETTLED)
    after = shot(page)
    reference = full_redraw_shot(page)
    assert mismatch(after, reference) < 0.01
    # 灰度也要对得上：糊图的边是一圈灰，墨迹掩码可能看不出来
    diff = ImageChops.difference(after, reference)
    assert sum(diff.get_flattened_data()) / (diff.width * diff.height) < 1.0


def test_a_stroke_from_another_device_lands_in_place_while_this_one_is_dragging(browser, server):
    """iPad 正在拖（画布被挪着、还没补画），Mac 那边写了一笔：这一笔出现在它该在的地方，
    停下后屏幕和整屏重画的一样。"""
    mac = open_mac(browser, server.port)
    page = open_tablet(browser, server.port)
    scribble(page, 2)
    page.wait_for_function(SETTLED)

    def mac_writes():
        # Mac 那边的一笔在页面里排到稍后再发，这边的手指不停（真机上两台设备也是各走各的）
        mac.evaluate(LATER_STROKE, [[500 + t * 10, 380 + t * 3] for t in range(25)])

    frames = [[(700 - 200 * i / 50, 520 - 150 * i / 50)] for i in range(51)]
    gesture(page, frames, at=(8, mac_writes))
    wait_strokes(page, 3)
    page.wait_for_function(SETTLED)
    after = shot(page)
    assert mismatch(after, full_redraw_shot(page)) < 0.01


# 攒着不画，直到放行：两帧之间的那一下才能每次都撞上
HOLD_FRAMES = """() => {
  const real = window.requestAnimationFrame.bind(window);
  const held = [];
  window.requestAnimationFrame = (paint) => held.push(paint);
  window.__release = () => { window.requestAnimationFrame = real; held.splice(0).forEach((paint) => real(paint)); };
  return new Promise((done) => real(() => real(done))); // 之前排上的那一帧先画完，不然它会落在后面的动作之后
}"""


def test_a_stroke_that_arrives_between_the_move_and_the_next_frame_lands_in_place(browser, server):
    """手指刚挪了一下、屏幕还没画下一帧，Mac 那边的一笔就到了：画布还是挪之前的样子，这一笔不能按挪了之后的位置画上去。"""
    mac = open_mac(browser, server.port)
    page = open_tablet(browser, server.port)
    scribble(page, 2)
    page.wait_for_function(SETTLED)
    # 每一步都等这一步的帧画完，最后一步停在半路上
    fire(page, "down", 700, 520, "touch", 31)
    for step in range(1, 13):
        fire(page, "move", 700 - step * 10, 520 - step * 5, "touch", 31)
        page.evaluate(NEXT_FRAME)
    page.wait_for_function(SETTLED)
    page.evaluate(HOLD_FRAMES)
    fire(page, "move", 560, 450, "touch", 31)
    draw(mac, [(500 + t * 10, 380 + t * 3) for t in range(25)])
    page.wait_for_function("() => __t.strokeCount() === 3", polling=50)
    page.evaluate("() => __release()")
    page.evaluate(NEXT_FRAME)
    fire(page, "up", 560, 450, "touch", 31, 0)
    page.wait_for_function(SETTLED)
    after = shot(page)
    assert mismatch(after, full_redraw_shot(page)) < 0.01


def test_scrolling_through_pdf_pages_matches_a_full_redraw(browser, server):
    """文档板上一根手指往上翻页：页图、纸边投影、页上的笔迹补得和整屏重画一样。"""
    mac_context = browser.new_context(viewport={"width": 1200, "height": 800})
    mac = prepare(mac_context.new_page())
    mac.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(mac)
    before = mac.evaluate("() => whiteboard.state.id")
    mac.evaluate(DROP_FILE, ["讲义.pdf", "application/pdf", pdf_base64(4, (595, 842))])
    mac.click(".import-dialog .lib-btn.primary")
    mac.wait_for_function(
        "(was) => whiteboard.state.id !== was && whiteboard.state.layers.some((l) => l.sheet)", arg=before
    )

    page = open_tablet(browser, server.port)
    page.wait_for_function("() => whiteboard.state.layers.filter((l) => l.sheet).length === 4")
    gesture(page, still([[(590, 650 - 420 * i / 30)] for i in range(31)]))
    page.wait_for_function(SETTLED)
    scribble(page, 4)
    # 再往上翻一点：页上的字挪上去，下面露出来的一条要补
    gesture(page, still([[(590, 650 - 160 * i / 20)] for i in range(21)]))
    page.wait_for_function(SETTLED)
    # 屏幕上那几页的页图从 Mac 那边下载、解码好了再比（解码完会整屏重画）
    page.wait_for_function(VISIBLE_PAGES_LOADED)
    page.wait_for_function(SETTLED)
    after = shot(page)
    # 页上写的字还在屏幕上（裁剪把页弄丢的话，补画和整屏重画会一起丢，光比两张图看不出来）
    assert sum(1 for v in ink(after).get_flattened_data() if v) > 300
    reference = full_redraw_shot(page)
    diff = ImageChops.difference(after, reference)
    assert sum(diff.get_flattened_data()) / (diff.width * diff.height) < 1.0
    mac_context.close()
