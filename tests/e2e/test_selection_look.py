"""选中的样子和 iPad 上的操作条（docs/backlog/042-shared-icons.md 第 3、4 步）。

两边一样：蓝色实线框、四个圆点，圈中的每一笔描一层淡蓝；没圈中、但在框里的不描，拖动时也不动。iPad 上框旁边有一条
剪切、拷贝、复制、删除，放得下就在框下面，不出屏幕、不碰笔具盘和圆点。全是黑盒：像用户一样写、圈、拖、点，量屏幕。
"""

from __future__ import annotations

import pytest

from e2e.screen import count, ink_box, shot
from e2e.support import (
    IPAD_UA,
    draw,
    enable_pk_picker,
    fire,
    hold_still,
    minimize_picker,
    new_page,
    open_mac,
    wait_online,
    wait_still,
    wait_strokes,
)

pytestmark = pytest.mark.webkit

LASSO = '#toolbar button[aria-label="选择"], #pk-host button[title="套索"]'
FRAME = "#ui .selection-box"
DOTS = "#ui .selection-dot"
BAR = "#ui .selection-bar"
PASTE = '#ui .lasso-menu button:has-text("粘贴")'
CORNERS = "(sel) => [...document.querySelectorAll(sel)].map((n) => { const r = n.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2, r.width / 2]; })"
# 每个按钮的正中点下去，点到的是不是它自己
REACHABLE = """(sel) => [...document.querySelectorAll(sel + ' button')].map((n) => { const r = n.getBoundingClientRect();
  return n.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); })"""
RECTS = """() => [...document.querySelectorAll('#topleft, #pk-host .pk-picker')].map((n) => { const r = n.getBoundingClientRect();
  return [r.left, r.top, r.right, r.bottom]; })"""


def is_halo(r, g, b):
    """白纸上那层淡蓝。网格是灰蓝的，蓝和红只差 20 上下；框线、圆点的边深得多。"""
    return b > 235 and 40 < b - r < 90


def halo(page, box):
    return count(shot(page, box), is_halo)


def pen(page, points):
    """iPad 上是 Pencil，Mac 上是鼠标：两种都直接发指针事件，WebKit 上也能跑。"""
    draw(page, points, "pen" if page.evaluate("() => document.documentElement.dataset.chrome === 'touch'") else "mouse")


def loop(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0 + 2)]


def open_ipad(browser, server, size=(1180, 820)):
    page = new_page(browser, viewport=size, user_agent=IPAD_UA, touch=True)
    page.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(page)
    enable_pk_picker(page)
    wait_still(page)  # 笔具盘还在滑进来时点工具，点不中
    return page


def open_either(browser, server, where):
    return open_mac(browser, server.port) if where == "mac" else open_ipad(browser, server)


def select(page, strokes, around=None):
    """写 ``strokes``，圈住 ``around``（不给就全圈）。"""
    for points in strokes:
        pen(page, points)
    wait_strokes(page, len(strokes))
    xs, ys = [x for s in strokes for x, _ in s], [y for s in strokes for _, y in s]
    choose(page, around or (min(xs) - 25, min(ys) - 25, max(xs) + 25, max(ys) + 25))


def choose(page, around):
    page.locator(LASSO).first.click()
    pen(page, loop(*around))
    page.wait_for_selector(FRAME)


def frame(page):
    b = page.locator(FRAME).bounding_box()
    return b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]


def bar(page):
    page.wait_for_selector(BAR, state="visible")
    b = page.locator(BAR).bounding_box()
    return b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]


def apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def well_placed(page):
    """操作条在屏幕里，没碰到左上角那条、笔具盘和圆点，每个按钮都点得到。返回它的位置。"""
    box = bar(page)
    size = page.viewport_size
    assert box[0] >= 0 and box[1] >= 0 and box[2] <= size["width"] and box[3] <= size["height"], box
    for other in page.evaluate(RECTS):
        assert apart(box, other), (box, other)
    for x, y, r in page.evaluate(CORNERS, DOTS):
        assert apart(box, (x - r, y - r, x + r, y + r)), (box, (x, y))
    assert page.evaluate(REACHABLE, BAR) == [True] * 5  # 剪切、拷贝、复制、删除、更多
    return box


def line(x0, y0, x1, y1, n=12):
    return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(n + 1)]


# ------------------------------------------------------------------- 选中的样子

FIRST = line(420, 200, 700, 200)
SECOND = line(420, 440, 420, 215)
LEFT_OUT = line(560, 400, 680, 400)  # 在框里，但没圈


def select_corner(page):
    """横竖两笔圈成 L 形，框里右下角那一笔没圈中。"""
    for points in (FIRST, SECOND, LEFT_OUT):
        pen(page, points)
    wait_strokes(page, 3)
    page.locator(LASSO).first.click()
    pen(page, [(395, 175), (725, 175), (725, 225), (445, 225), (445, 465), (395, 465), (395, 177)])
    page.wait_for_selector(FRAME)


@pytest.mark.parametrize("where", ["mac", "ipad"])
def test_a_solid_frame_with_four_dots_and_only_the_circled_ink_is_traced(browser, server, where):
    page = open_either(browser, server, where)
    select_corner(page)
    x0, y0, x1, y1 = frame(page)
    assert x0 < 415 and y0 < 195 and x1 > 705 and y1 > 445, "框没有把圈中的都围住"
    style = page.locator(FRAME).evaluate(
        "(n) => { const s = getComputedStyle(n); return [s.strokeDasharray, s.stroke]; }"
    )
    assert style == ["none", "rgb(0, 122, 255)"]
    dots = page.evaluate(CORNERS, DOTS)
    want = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    assert len(dots) == 4 and all(abs(d[0] - w[0]) < 2 and abs(d[1] - w[1]) < 2 for d, w in zip(dots, want))
    assert halo(page, (440, 190, 680, 210)) > 240 * 3, "圈中的笔迹没有描边"
    assert halo(page, (410, 260, 430, 420)) > 160 * 3
    assert halo(page, (550, 380, 690, 420)) == 0, "没圈中的也描了"


@pytest.mark.parametrize("where", ["mac", "ipad"])
def test_the_tracing_moves_with_the_ink_and_the_ink_left_out_stays(browser, server, where):
    page = open_either(browser, server, where)
    select_corner(page)
    around = (540, 380, 700, 420)
    rest = ink_box(page, around)
    grab = "touch" if where == "ipad" else "mouse"
    page.wait_for_function("() => !__t.palmGuarded()")  # Pencil 刚抬起时手指算手掌
    x0, y0, x1, y1 = frame(page)
    for kind, x, y in [("down", 560, 200), ("move", 560, 220), ("move", 560, 240), ("move", 560, 260)]:
        fire(page, kind, x, y, grab)
    # 还没松手：描边、框都到了新的地方，原来的地方干净，操作条藏着
    assert halo(page, (440, 250, 680, 270)) > 240 * 3
    assert halo(page, (440, 185, 680, 215)) == 0
    assert frame(page) == pytest.approx((x0, y0 + 60, x1, y1 + 60), abs=1.5)
    assert page.locator(BAR).is_hidden()
    assert ink_box(page, around) == rest and halo(page, around) == 0
    fire(page, "up", 560, 260, grab, pressure=0)
    assert halo(page, (440, 250, 680, 270)) > 240 * 3
    assert ink_box(page, around) == rest and halo(page, around) == 0
    assert page.locator(BAR).is_visible() == (where == "ipad")


@pytest.mark.parametrize("where", ["mac", "ipad"])
@pytest.mark.parametrize(
    "tool, color, width", [("pen", "#007aff", 4), ("highlighter", "#ffd60a", 22), ("highlighter", "#0a84ff", 22)]
)
def test_the_tracing_shows_on_blue_ink_and_on_the_highlighter(browser, server, where, tool, color, width):
    page = open_either(browser, server, where)
    page.evaluate(
        """([tool, color, w]) => { const [x, y] = __t.toBoard(420, 300); const p = [];
          for (let i = 0; i <= 30; i++) p.push(x + i * 10 / __t.scale(), y, 0.5);
          __t.addStrokes([{ id: 'one', tool, color, w: w / __t.scale(), p }]); }""",
        [tool, color, width],
    )
    page.wait_for_function("() => __t.strokeCount() === 1")
    strip = (440, 296 - width / 2, 700, 304 + width / 2)
    before = halo(page, strip)
    choose(page, (395, 260, 745, 340))
    assert halo(page, strip) > before + 260 * 3, "看不出描了边"


@pytest.mark.parametrize("where", ["mac", "ipad"])
@pytest.mark.parametrize(
    "points", [[(500, 300)], line(420, 300, 640, 300), line(500, 200, 500, 400)], ids=["dot", "flat", "upright"]
)
def test_a_tiny_selection_keeps_its_dots_apart_and_drags_from_the_middle(browser, server, where, points):
    page = open_either(browser, server, where)
    select(page, [points])
    dots = page.evaluate(CORNERS, DOTS)
    gaps = [
        ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 - a[2] - b[2] for i, a in enumerate(dots) for b in dots[:i]
    ]
    assert min(gaps) >= 8, "圆点叠在一起，或者挨得太近"
    x0, y0, x1, y1 = frame(page)
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    for kind, dx in [("down", 0), ("move", 30), ("move", 80), ("up", 80)]:
        fire(page, kind, x + dx, y, "pen" if where == "ipad" else "mouse")
    moved = frame(page)
    assert abs(moved[0] - x0 - 80) < 2 and abs(moved[2] - x1 - 80) < 2, "按住中间拖，应该挪动而不是放大"


@pytest.mark.parametrize("where", ["mac", "ipad"])
def test_dragging_hundreds_of_strokes_does_not_trace_them_again_every_frame(browser, server, where):
    page = open_either(browser, server, where)
    page.evaluate(
        """() => { const list = []; const k = 1 / __t.scale();
          for (let i = 0; i < 400; i++) { const [x, y] = __t.toBoard(300 + (i % 25) * 20, 200 + Math.floor(i / 25) * 20);
            list.push({ id: `n${i}`, tool: 'pen', color: '#1b1b1f', w: 2 * k, p: [x, y, .5, x + 6 * k, y + 8 * k, .5, x + 12 * k, y, .5] }); }
          __t.addStrokes(list); }"""
    )
    page.wait_for_function("() => __t.strokeCount() === 400")
    choose(page, (280, 180, 830, 540))
    assert halo(page, (290, 190, 810, 520)) > 400 * 40
    pointer = "pen" if where == "ipad" else "mouse"
    fire(page, "down", 550, 350, pointer)
    # 每一帧都挪一点，而且一帧要花 150 毫秒：机器越慢越不能重画
    redrawn = page.evaluate(
        """async (pointerType) => {
          let changes = 0;
          const watch = new MutationObserver((all) => { changes += all.length; });
          watch.observe(document.querySelector('.selection-halo svg'), { subtree: true, childList: true, attributes: true });
          for (let step = 1; step <= 10; step++) {
            await new Promise(requestAnimationFrame);
            __t.fire('pointermove', 550 + step * 8, 350, { pointerType });
            const until = performance.now() + 150;
            while (performance.now() < until);
            await new Promise((ok) => setTimeout(ok)); // 到点的定时器先跑
          }
          changes += watch.takeRecords().length;
          watch.disconnect();
          return changes;
        }""",
        pointer,
    )
    assert redrawn == 0, "拖动中把描边重画了"
    # 描边照样跟着走：左边空出来，右边多出来
    assert halo(page, (290, 190, 350, 520)) == 0 and halo(page, (815, 190, 880, 520)) > 400
    fire(page, "up", 630, 350, pointer, pressure=0)
    assert halo(page, (290, 190, 350, 520)) == 0 and halo(page, (815, 190, 880, 520)) > 400


# ------------------------------------------------------------------- iPad 的操作条


def test_the_bar_is_light_with_icons_and_words_and_there_is_no_dark_strip(browser, server):
    page = open_ipad(browser, server)
    select(page, [FIRST])
    left, top, right, bottom = well_placed(page)
    x0, _, x1, y1 = frame(page)
    assert top - y1 == pytest.approx(18, abs=1) and (left + right) / 2 == pytest.approx((x0 + x1) / 2, abs=1)
    assert page.locator(f"{BAR} button").all_inner_texts() == ["剪切", "拷贝", "复制", "删除", "更多"]
    assert page.locator(f"{BAR} button svg").count() == 5
    middles = [b["x"] for b in (page.locator(f"{BAR} button").nth(i).bounding_box() for i in range(5))]
    assert middles[3] - middles[2] > middles[1] - middles[0] + 5, "删除没有和前面三个隔开"
    assert middles[4] - middles[3] == pytest.approx(middles[1] - middles[0], abs=1), "更多和删除之间不该隔开"
    dark = count(shot(page, (left, top, right, bottom)), lambda r, g, b: r + g + b < 380)
    assert dark < (right - left) * (bottom - top) * 0.15, "是深色的一条"
    assert page.locator("#ui .lasso-menu").is_hidden()


def test_every_button_on_the_bar_does_what_it_says(browser, server):
    page = open_ipad(browser, server)
    select(page, [FIRST])

    def press(name):
        page.locator(f"{BAR} button", has_text=name).click()

    def paste(x, y):
        pen(page, [(x, y)])
        page.click(PASTE)

    press("复制")
    wait_strokes(page, 2)
    press("删除")
    wait_strokes(page, 1)
    page.wait_for_selector(BAR, state="hidden")
    choose(page, (395, 175, 725, 225))
    press("拷贝")
    page.wait_for_selector(BAR, state="hidden")
    paste(600, 500)
    wait_strokes(page, 2)
    press("剪切")  # 贴出来的那份是选中的
    wait_strokes(page, 1)
    paste(600, 350)
    wait_strokes(page, 2)


PLACES = {
    # 名字：（写在哪，操作条该在框的哪一边）；笔具盘停在下面，上沿在 695 上下
    "middle": (line(420, 200, 700, 300), "below"),
    "near the picker": (line(420, 500, 700, 620), "above"),
    "left edge": (line(20, 200, 60, 300), "below"),
    "right edge": (line(1120, 200, 1160, 300), "below"),
    "tall": (line(420, 30, 700, 640), "inside"),
    "under the corner buttons": (line(40, 100, 160, 640), "inside"),
}


@pytest.mark.parametrize("name", PLACES)
def test_the_bar_finds_a_place_on_the_screen(browser, server, name):
    page = open_ipad(browser, server)
    points, side = PLACES[name]
    select(
        page,
        [points],
        (
            max(1, min(p[0] for p in points) - 15),
            min(p[1] for p in points) - 15,
            min(1179, max(p[0] for p in points) + 15),
            max(p[1] for p in points) + 15,
        ),
    )
    left, top, right, bottom = well_placed(page)
    _, y0, _, y1 = frame(page)
    where = "below" if top >= y1 else "above" if bottom <= y0 else "inside"
    assert where == side, (top, bottom, y0, y1)


@pytest.mark.parametrize("side", ["left", "right", "top", "bottom", "minimized"])
def test_the_bar_gets_out_of_the_way_when_the_picker_moves(browser, server, side):
    page = open_ipad(browser, server)
    at = {"left": (40, 250), "right": (1000, 250), "top": (500, 90), "bottom": (500, 560), "minimized": (1000, 560)}[
        side
    ]
    select(page, [line(at[0], at[1], at[0] + 100, at[1] + 60)])
    if side == "minimized":
        minimize_picker(page)
    else:
        page.evaluate("(side) => __t.dockPicker(side)", "left" if side == "bottom" else side)
        wait_still(page)
        if side == "bottom":
            page.evaluate("() => __t.dockPicker('bottom')")
    wait_still(page)
    well_placed(page)


@pytest.mark.parametrize(
    "size", [(820, 1180), (507, 820), (320, 820), (1133, 744)], ids=["portrait", "half", "third", "mini"]
)
@pytest.mark.parametrize("spot", ["top", "middle", "bottom", "whole"])
def test_the_bar_fits_in_every_window(browser, server, size, spot):
    page = open_ipad(browser, server, size)
    width, height = size
    top, bottom = {
        "top": (100, 140),
        "middle": (300, 360),
        "bottom": (height - 230, height - 190),
        "whole": (100, height - 180),
    }[spot]
    select(page, [line(width / 2 - 100, top, width / 2 + 100, bottom)])
    well_placed(page)


def test_the_bar_follows_the_ink_when_the_board_moves(browser, server):
    page = open_ipad(browser, server)
    select(page, [FIRST])
    page.wait_for_function("() => !__t.palmGuarded()")
    for kind, y in [("down", 300), ("move", 340), ("move", 400), ("move", 450)]:
        fire(page, kind, 900, y, "touch")
    hold_still(page)  # 停住再松手，不然白板还会滑一段
    fire(page, "up", 900, 450, "touch", pressure=0)
    page.wait_for_function("() => __t.viewStill()")
    assert halo(page, (440, 185, 680, 215)) == 0
    left, top, right, _ = well_placed(page)
    x0, _, x1, y1 = frame(page)
    assert (
        y1 > 330 and top - y1 == pytest.approx(18, abs=1) and (left + right) / 2 == pytest.approx((x0 + x1) / 2, abs=1)
    )


# ------------------------------------------------------------------- 粘贴、深色模式


def brightness(page, selector):
    """这一条底色有多亮（0–765）。"""
    box = page.locator(selector).bounding_box()
    image = shot(
        page, (box["x"] + 6, box["y"] + box["height"] / 2 - 2, box["x"] + 10, box["y"] + box["height"] / 2 + 2)
    )
    return sum(image.getpixel((1, 1)))


def test_the_paste_bubble_and_the_bar_follow_the_appearance(browser, server):
    page = open_ipad(browser, server)
    pen(page, FIRST)
    seen = {}
    for scheme in ("light", "dark"):
        page.emulate_media(color_scheme=scheme)
        choose(page, (395, 175, 725, 225))
        on_bar = brightness(page, BAR)
        assert halo(page, (440, 190, 680, 210)) > 240 * 3  # 纸总是白的，描边两种外观都看得见
        page.locator(f"{BAR} button", has_text="拷贝").click()
        pen(page, [(800, 500)])
        page.wait_for_selector(PASTE)
        assert page.locator("#ui .lasso-menu button").all_inner_texts() == ["粘贴"]
        seen[scheme] = (on_bar, brightness(page, "#ui .lasso-menu"))
    assert min(seen["light"]) > 720 and max(seen["dark"]) < 200, seen
