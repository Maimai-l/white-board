"""三台以上的设备同时用一块白板：同时写、断线重连、同时改同一个东西（docs/backlog/027）。

一台 Mac、一台 iPad、一台安卓平板，再加一个普通浏览器。最后比的是每台屏幕上画出来的内容，
不只是数据。
"""

from __future__ import annotations

import pytest

from e2e.support import (
    IPAD_UA,
    TABLET_UA,
    draw,
    new_page,
    open_mac,
    wait_online,
    wait_strokes,
)

# 整个文件都在 WebKit 上再跑一遍（make webkit）
pytestmark = pytest.mark.webkit

# 每台设备在自己的页面里排好一串笔画，隔几毫秒写一笔，几台真的交错着写
WRITE_A_LOT = """([count, left, top]) => {
  window.__writing = count;
  const one = (i) => {
    const y = top + i * 14;
    const points = [[left, y], [left + 40, y + 6], [left + 90, y]];
    __t.stroke(points, { pointerId: 5, pressure: 0.6 });
    window.__writing -= 1;
    if (i + 1 < count) setTimeout(() => one(i + 1), 7 + ((i * 5) % 11));
  };
  setTimeout(() => one(0), 0);
}"""

# 按世界坐标把内容画出来：几台设备的视野不一样，比的是内容本身。返回一串像素的摘要
PICTURE = """() => {
  const { canvas, bounds, data } = __t.render();
  let hash = 0;
  let ink = 0;
  for (let i = 3; i < data.length; i += 4) {
    if (data[i]) ink += 1;
    hash = (Math.imul(hash, 31) + data[i] + data[i - 1]) | 0;
  }
  return JSON.stringify([canvas.width, canvas.height, Math.round(bounds.x0), Math.round(bounds.y0), ink, hash]);
}"""


def open_device(browser, port, role="ipad", user_agent=TABLET_UA):
    page = new_page(browser, user_agent=user_agent, touch=role == "ipad")
    page.goto(f"http://127.0.0.1:{port}/?role={role}")
    wait_online(page)
    return page


@pytest.fixture
def four(browser, server, make_gate):
    """Mac、iPad、安卓平板、普通浏览器。后两台隔着闸，能单独断线。"""
    gates = [make_gate(server.port), make_gate(server.port)]
    pages = [
        open_mac(browser, server.port),
        open_device(browser, server.port, user_agent=IPAD_UA),
        open_device(browser, gates[0].port),
        open_device(browser, gates[1].port, role="mac"),
    ]
    return pages, gates


def assert_same_picture(pages, strokes, timeout=15_000):
    """每台上都是 ``strokes`` 笔、都发完了，画出来的一模一样。"""
    for page in pages:
        page.bring_to_front()  # 后台的页面不跑动画帧
        wait_strokes(page, strokes, timeout=timeout)
        page.wait_for_function("() => whiteboard.net.outbox.length === 0", timeout=timeout)
    last = max(page.evaluate("() => whiteboard.net.lastSeq") for page in pages)
    for page in pages:
        page.wait_for_function("(seq) => whiteboard.net.lastSeq >= seq", arg=last, timeout=timeout)
    pictures = [page.evaluate(PICTURE) for page in pages]
    assert len(set(pictures)) == 1, f"几台设备画出来的不一样：{pictures}"


def test_four_devices_writing_at_once_end_up_with_the_same_picture(four):
    pages, _gates = four
    for i, page in enumerate(pages):
        page.evaluate(WRITE_A_LOT, [15, 120 + i * 150, 200])
    assert_same_picture(pages, 60)


def test_devices_that_drop_out_while_others_write_catch_up(four):
    """两台先后断线（一台是 Mac 那头没了声音，一台是连接断开），大家都接着写，重新连上之后一样。"""
    pages, (silent, refused) = four
    draw(pages[0], [(300, 300), (360, 340)], pointer_type="mouse")
    for page in pages:
        wait_strokes(page, 1)

    silent.freeze()
    refused.refuse()
    pages[3].wait_for_function("() => whiteboard.net.status === 'offline'")
    for i, page in enumerate(pages):
        page.evaluate(WRITE_A_LOT, [8, 120 + i * 150, 200])
    # 在线的两台不受断线的拖累
    for page in pages[:2]:
        wait_strokes(page, 17, timeout=5000)
    pages[2].wait_for_function("() => whiteboard.net.status === 'offline'", timeout=20_000)
    for page in pages[2:]:
        wait_strokes(page, 9)

    silent.restore()
    refused.restore()
    assert_same_picture(pages, 33)


BOX = "() => whiteboard.state.strokes.filter((s) => s.tool === 'text')"


def type_box(page, text):
    page.keyboard.press("t")
    page.mouse.move(300, 200)
    page.mouse.down()
    page.mouse.move(600, 300, steps=6)
    page.mouse.up()
    page.wait_for_selector("#ui .text-editor", state="visible")
    page.keyboard.type(text)
    page.keyboard.press("Escape")
    page.wait_for_selector("#ui .text-editor", state="hidden")


def box_center(page):
    return page.evaluate(
        f"""() => {{
          const p = ({BOX})()[0].p;
          return whiteboard.viewport.toScreen((p[0] + p[3]) / 2, (p[1] + p[4]) / 2);
        }}"""
    )


def drag_box(page, dx, dy):
    """换到文字工具，拖着文字框走。"""
    page.keyboard.press("t")
    x, y = box_center(page)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)
    page.mouse.up()


def edit_box(page):
    page.keyboard.press("t")
    page.mouse.dblclick(*box_center(page))
    page.wait_for_selector("#ui .text-editor", state="visible")


def box_corners(pages):
    return [
        page.evaluate(f"() => ({BOX})().map((s) => [Math.round(s.p[0]), Math.round(s.p[1]), s.x])") for page in pages
    ]


def test_two_devices_moving_the_same_box_at_once_agree_with_everyone(four):
    """两台同时拖同一个文字框：后到 Mac 的算数，每台都停在同一个地方。

    以前后到的那一台会停在别人拖到的位置上，和 Mac、别的设备都不一样，重新载入才变回来。
    """
    pages, (_gate, slow) = four
    mac, browser_page = pages[0], pages[3]
    type_box(mac, "牛顿第二定律")
    for page in pages:
        wait_strokes(page, 1)

    slow.freeze()  # 两台的改动在路上错开：各自改的时候都还没看到对方的
    drag_box(browser_page, 0, 180)
    browser_page.wait_for_function("() => whiteboard.net.outbox.length > 0")
    before = box_corners([browser_page])[0]
    drag_box(mac, 260, 0)
    mac.wait_for_function("() => whiteboard.net.outbox.length === 0")
    slow.thaw()

    assert_same_picture(pages, 1)
    corners = box_corners(pages)
    assert corners == [before] * 4, f"几台设备上文字框的位置不一样：{corners}"


def test_two_devices_moving_the_same_ink_at_once_agree_with_everyone(four):
    """笔迹也一样：两台同时拖同一笔，后到 Mac 的算数，每台都停在同一个地方。"""
    pages, (_gate, slow) = four
    mac, browser_page = pages[0], pages[3]
    draw(mac, [(400, 300), (500, 330)], pointer_type="mouse")
    for page in pages:
        wait_strokes(page, 1)
    slow.freeze()
    for page, dx, dy in ((browser_page, 0, 180), (mac, 260, 0)):
        x, y = page.evaluate("() => __t.strokeStart()")
        page.keyboard.press("v")
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y + dy, steps=6)
        page.mouse.up()
        if page is browser_page:
            page.wait_for_function("() => !__t.allSent()")
            before = page.evaluate("() => __t.strokePlaces()")
    mac.wait_for_function("() => __t.allSent()")
    assert mac.evaluate("() => __t.strokePlaces()") != before
    slow.thaw()

    assert_same_picture(pages, 1)
    assert [page.evaluate("() => __t.strokePlaces()") for page in pages] == [before] * 4


def test_a_box_changed_on_two_devices_while_one_was_offline_ends_up_the_same(four):
    """一台断线时改了同一个框，别的设备也改了：重新连上之后两边的字都在这个框里，每台看到的都一样。"""
    pages, (_gate, away) = four
    mac, browser_page = pages[0], pages[3]
    type_box(mac, "初稿")
    for page in pages:
        wait_strokes(page, 1)

    away.refuse()
    browser_page.wait_for_function("() => whiteboard.net.status === 'offline'")
    for page, text in ((browser_page, "断线时写的"), (mac, "别人写的")):
        edit_box(page)
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.type(text)
        page.keyboard.press("Escape")
        page.wait_for_selector("#ui .text-editor", state="hidden")
    pages[1].wait_for_function(f"() => ({BOX})()[0].x === '别人写的'")

    away.restore()
    for page in pages:
        page.wait_for_function(
            f"() => JSON.stringify(({BOX})().map((one) => one.x)) === JSON.stringify(['别人写的断线时写的'])",
            timeout=15_000,
        )
    assert_same_picture(pages, 1)


def test_a_box_edited_by_one_device_is_free_again_after_it_disappears(four):
    """一台正在改一个框时没了声音：别的设备先是改不了，确认它断了之后就能改，不会一直锁着。"""
    pages, (_gate, away) = four
    mac, browser_page = pages[0], pages[3]
    type_box(mac, "公式")
    for page in pages:
        wait_strokes(page, 1)
    edit_box(browser_page)
    mac.wait_for_function("() => (whiteboard.devices || []).some((d) => d.editing)")
    away.refuse()
    mac.wait_for_function("() => !(whiteboard.devices || []).some((d) => d.editing)", timeout=5000)
    edit_box(mac)
