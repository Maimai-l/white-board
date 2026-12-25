"""形状识别：停顿以后接着写、按着笔时出了别的事，和真的用手画才有的毛病（037）。

图形本身认得对不对、三支笔画出来什么样见 test_shape_kinds.py。
"""

from __future__ import annotations

import math

import pytest

from e2e.more import more_pick
from e2e.screen import carry, count, shot
from e2e.support import new_board, open_pages, open_touch, pick_pixel_eraser, wait_seq, wait_strokes
from e2e.test_doc_pages import SOURCES, drop_pdf, page_point, wait_doc
from e2e.test_ruler import ruler_on_screen, show_ruler, upper_edge
from e2e.test_shape_kinds import (
    AREA,
    CIRCLE,
    CIRCLE_BY_HAND,
    HOLD,
    LINE,
    LINE_BY_HAND,
    apart,
    assert_arrow,
    assert_drawn,
    assert_mirrored,
    choose,
    ink_points,
    lift,
    pen,
    same_picture,
    shapes_on,
    start_holding,
    undo,
    vee,
    walk,
)
from e2e.test_shell_input import ACTIVE, HELLO, send


@pytest.fixture
def two(browser, server):
    mac, tablet = open_pages(browser, server.port)
    shapes_on(tablet)
    return mac, tablet


@pytest.fixture
def tablet(browser, server):
    page = open_touch(browser, server.port)
    shapes_on(page)
    return page


def pen_then(page, first, then, wait=HOLD):
    """画 ``first``，停一下，不抬笔接着画 ``then``，抬笔。"""
    samples = [[x, y, i * 8] for i, (x, y) in enumerate(first)]
    at = samples[-1][2] + wait
    samples += [[x, y, at + i * 8] for i, (x, y) in enumerate(then)]
    samples.append([*then[-1], samples[-1][2] + 8])
    page.evaluate("(samples) => __t.timedPen(samples)", samples)


# --------------------------------------------------------------- 停顿后接着写


@pytest.mark.parametrize(
    "first, then",
    [
        (walk([(300, 200), (300, 300)]), walk([(300, 300), (400, 300)])),
        (walk([(300, 200), (400, 200)]), walk([(400, 200), (300, 300), (400, 300)])),
        (CIRCLE_BY_HAND, walk([CIRCLE_BY_HAND[-1], (520, 160), (560, 260)])),
    ],
    ids=["L", "Z", "a circle with a tail"],
)
def test_what_is_written_after_a_pause_comes_back_with_undo(two, first, then):
    """停顿以后接着写：写出来的变成了图形，撤销一次要和关着形状识别时写的一样，一截也不少。"""
    mac, tablet = two
    more_pick(tablet, "形状识别")
    pen_then(tablet, first, then)
    wait_strokes(tablet, 1)
    plain = shot(tablet, AREA)
    undo(tablet)
    wait_strokes(tablet, 0)
    more_pick(tablet, "形状识别")
    pen_then(tablet, first, then)
    wait_strokes(tablet, 1)
    assert not same_picture(shot(tablet, AREA), plain), "没有变成图形，这个测试什么也没验到"
    undo(tablet)
    wait_strokes(tablet, 1)
    assert same_picture(shot(tablet, AREA), plain, most=0), "停顿以后写的不见了"
    assert_mirrored(mac, tablet, first + then)


# ----------------------------------------------------------------- 用直线拼图形


def test_a_parallelogram_drawn_side_by_side_stays_four_lines(two):
    """四条边各停一下画平行四边形：每条边都是直线，斜着出去的下一条不是上一条的箭头。"""
    mac, tablet = two
    corners = [(270, 200), (600, 200), (530, 310), (200, 310), (270, 200)]
    for p, q in zip(corners, corners[1:]):
        pen(tablet, walk([p, q], shake=1.5), hold=HOLD)
    wait_strokes(tablet, 4)
    assert_drawn(tablet, corners, within=5)
    assert_mirrored(mac, tablet, corners)


def test_a_triangle_drawn_side_by_side_stays_three_lines(tablet):
    corners = [(260, 380), (560, 380), (470, 250), (260, 380)]
    for p, q in zip(corners, corners[1:]):
        pen(tablet, walk([p, q], shake=1.5), hold=HOLD)
    wait_strokes(tablet, 3)
    assert_drawn(tablet, corners, within=5)


def test_a_barb_waits_for_the_other_one(tablet):
    """只补了一撇，停住也不合成；第二撇画了才合。"""
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, walk([(602, 299), (568, 280)]), hold=HOLD)
    wait_strokes(tablet, 2)
    pen(tablet, walk([(601, 302), (569, 321)]))
    wait_strokes(tablet, 1)
    assert_arrow(tablet, *LINE)


# -------------------------------------------------------------- 按着笔时出了别的事


def test_a_page_inserted_while_the_head_is_held_does_not_lose_the_line(browser, server):
    """补头停住、箭头已经显示出来，Mac 在前面插了一页，线跟着往下挪：抬笔不合成，线在新的位置上还在。"""
    mac, tablet = open_pages(browser, server.port)
    shapes_on(tablet)
    before = mac.evaluate("() => __t.board().id")
    drop_pdf(mac, "讲义.pdf", 2)
    mac.wait_for_selector(".import-dialog")
    mac.click(".import-dialog .lib-btn.primary")
    wait_doc(mac, before)
    wait_doc(tablet, before)
    x, y = page_point(tablet, 1)
    pen(tablet, walk([(x - 150, y + 2), (x + 100, y)]), hold=HOLD)
    wait_strokes(mac, 1)
    start = "() => __t.strokes()[0].p.slice(0, 2)"
    line = tablet.evaluate(start)
    head = vee((x + 100, y))
    start_holding(tablet, head)

    mac.mouse.click(*page_point(mac, 0), button="right")
    mac.click('.menu-layer:not(.leaving) .menu-item:has-text("在后面插入空白页")')
    tablet.wait_for_function(f"() => JSON.stringify(({SOURCES})()) === '[0,null,1]'")
    lift(tablet, head[-1])
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    moved = mac.evaluate(start)
    assert moved[0] == pytest.approx(line[0], abs=0.2) and moved[1] > line[1] + 500, "线没有留在挪过去的地方"
    wait_seq(mac, tablet)
    assert tablet.evaluate("() => __t.strokePlaces()") == mac.evaluate("() => __t.strokePlaces()")
    undo(tablet)
    wait_strokes(tablet, 1)
    assert tablet.evaluate(start) == pytest.approx(moved, abs=0.2)


def test_a_line_that_was_rubbed_or_moved_takes_no_head(two):
    """线被擦过一截、或者被 Mac 挪开过：在它原来的一端补 V 不合成，V 照原样。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    pick_pixel_eraser(mac)
    x, y = carry(tablet, mac, (430, 300, 430, 300))[:2]
    mac.mouse.move(x, y - 30)
    mac.mouse.down()
    mac.mouse.move(x, y + 30, steps=10)
    mac.mouse.up()
    tablet.wait_for_function("() => __t.strokes().some((s) => s.m || s.cut)")
    pen(tablet, vee((600, 300)))
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    mac.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_strokes(tablet, 0)

    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    mac.evaluate("() => __t.shiftStrokes(0, 60)")
    wait_seq(tablet, mac)
    pen(tablet, vee((600, 300)))
    wait_strokes(tablet, 2)
    down = 60 * tablet.evaluate("() => __t.scale()")
    assert_mirrored(mac, tablet, [(260, 300 + down), (600, 300 + down)], vee((600, 300)))


@pytest.mark.parametrize("when", ["before the head", "while the head is held"])
def test_a_line_given_another_colour_elsewhere_keeps_it(two, when):
    """Mac 给线换了颜色：再补头不合成，不能把线变回原来的颜色；头还按着的时候换的也一样。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    head = vee((600, 300))
    if when != "before the head":
        start_holding(tablet, head)
        assert_arrow(tablet, *LINE)
    mac.evaluate("() => __t.recolor('#e03131')")
    tablet.wait_for_function("() => __t.strokes()[0].color === '#e03131'")
    if when == "before the head":
        pen(tablet, head)
    else:
        lift(tablet, head[-1])
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    for page in (mac, tablet):
        line, vee_drawn = page.evaluate("() => __t.strokes().map((s) => s.color)")
        assert line == "#e03131" and vee_drawn != line


@pytest.mark.parametrize("times", [1, 2])
def test_undoing_the_line_while_the_head_is_held_leaves_the_head(two, times):
    """箭头已经显示出来、笔还按着，另一只手点了撤销：直线退回手写的样子（再点一次就没了），箭头马上散开，
    抬笔以后头照手画的留着，不叠一支箭头上去。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    head = vee((600, 300))
    start_holding(tablet, head)
    assert_arrow(tablet, *LINE)
    undo(tablet, times)
    left = [LINE_BY_HAND, head] if times == 1 else [head]
    wait_drawn(tablet)
    assert_drawn(tablet, *left, within=4)
    lift(tablet, head[-1])
    wait_strokes(tablet, len(left))
    wait_strokes(mac, len(left))
    assert_drawn(tablet, *left, within=4)
    assert_mirrored(mac, tablet, *left)


def test_the_other_screen_keeps_the_look_of_a_head_that_falls_apart(two):
    """箭头散开以后，头还按着笔：对端看到的那一笔和抬笔以后一样粗，不会先细一圈、抬笔再变回来（043）。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    head = vee((600, 300), size=80)
    start_holding(tablet, head)
    assert_arrow(tablet, *LINE, sizes=(24, 110))
    undo(tablet)
    wait_drawn(tablet)
    # 放大了看上面那一撇的正中间，离两头都远
    middle = carry(tablet, mac, (560, 278, 560, 278))[:2]
    mac.evaluate("([x, y]) => __t.lookAt(...__t.toBoard(x, y), 6)", list(middle))
    x, y = carry(tablet, mac, (560, 278, 560, 278))[:2]
    around = (x - 60, y - 60, x + 60, y + 60)
    mac.wait_for_function("() => __t.othersWriting() > 30")
    wait_drawn(mac)
    writing = count(shot(mac, around))
    lift(tablet, head[-1])
    wait_strokes(mac, 2)
    wait_drawn(mac)
    done = count(shot(mac, around))
    assert writing > 1000 and abs(writing - done) < 0.04 * done, (writing, done)


@pytest.mark.parametrize("change", ["pen", "colour"])
def test_a_head_in_another_ink_stays_apart(tablet, change):
    """换了笔或者换了颜色再画的 V：不是给那条线补的，两笔都留着，颜色各是各的。"""
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    if change == "pen":
        choose(tablet, "马克笔")
        same = tablet.evaluate("() => __t.strokes()[0].color")
        tablet.click('#toolbar button[title="颜色与粗细"]')
        tablet.click(f'.popover .swatch[title="{same}"]')
        tablet.keyboard.press("Escape")
    else:
        tablet.click('#toolbar button[title="颜色与粗细"]')
        tablet.click(".popover .swatch:not(.active)")
        tablet.keyboard.press("Escape")
    tablet.wait_for_selector(".popover", state="detached")
    pen(tablet, vee((600, 300)))
    pen(tablet, vee((600, 300)), hold=HOLD)
    wait_strokes(tablet, 3)
    line, *heads = tablet.evaluate("() => __t.strokes().map((s) => [s.tool, s.color])")
    assert heads[0] == heads[1]
    assert (line[0] == heads[0][0], line[1] == heads[0][1]) == ((False, True) if change == "pen" else (True, False))


def test_a_second_finger_cancels_the_head_and_the_line_comes_back(tablet):
    """用手指画的头停住、箭头已经显示出来，第二根手指落下（要缩放）：头作废，被箭头换下去的线马上画回来。"""
    more_pick(tablet, "用手指绘图")
    finger = {"pointerType": "touch", "pointerId": 11, "pressure": 0.5}
    held = [[x, y, i * 8] for i, (x, y) in enumerate(LINE_BY_HAND)]
    held.append([*LINE_BY_HAND[-1], held[-1][2] + HOLD])
    tablet.evaluate("([s, init]) => __t.timedPen(s, { init })", [held, finger])
    wait_strokes(tablet, 1)
    line = shot(tablet, AREA)
    head = [[x, y, i * 8] for i, (x, y) in enumerate(vee((600, 300)))]
    head.append([*head[-1][:2], head[-1][2] + HOLD])
    tablet.evaluate("([s, init]) => __t.timedPen(s, { init, stay: true })", [head, finger])
    assert_arrow(tablet, *LINE)
    at = {**finger, "pointerId": 12, "isPrimary": False}
    tablet.evaluate("([x, y, init]) => __t.fire('pointerdown', x, y, init)", [400, 450, at])
    tablet.evaluate("([x, y, init]) => __t.fire('pointerup', x, y, init)", [400, 450, at])
    tablet.evaluate("([x, y, init]) => __t.fire('pointerup', x, y, init)", [*head[-1][:2], finger])
    wait_strokes(tablet, 1)
    assert same_picture(shot(tablet, AREA), line), "线没有画回来"


def test_a_head_cut_short_by_the_system_is_left_as_drawn(two):
    """头刚画完还没抬笔，系统打断了（来电、通知中心）：不合成，写到哪算到哪。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    head = vee((600, 300))
    samples = [[x, y, i * 8] for i, (x, y) in enumerate(head)]
    tablet.evaluate("(samples) => __t.timedPen(samples, { stay: true })", samples)
    tablet.evaluate("([x, y]) => __t.fire('pointercancel', x, y)", list(head[-1]))
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    assert_drawn(tablet, [*LINE], head, within=4)


# --------------------------------------------------------------- 纸边、尺子、力度


def test_a_circle_dragged_past_the_edge_of_the_paper_stays_inside(tablet):
    """贴着纸边画圆，停住以后往外拖大：圆挪进纸里，不出纸也不压扁。"""
    new_board(tablet, "笔记")
    left, right = tablet.evaluate("() => __t.paperEdges()")
    drawn = [(x + right - 125 - CIRCLE[0], y) for x, y in CIRCLE_BY_HAND]
    center = (right - 125, CIRCLE[1])
    far = tuple(c + (e - c) * 1.4 for c, e in zip(center, drawn[-1]))
    pen_then(tablet, drawn, walk([drawn[-1], far]))
    wait_strokes(tablet, 1)
    xs, ys = places(tablet)
    assert max(xs) - min(xs) == pytest.approx(2 * CIRCLE[2] * 1.4, abs=14), "没有跟着拖大"
    assert left <= min(xs) and max(xs) <= right + 0.5, "出了纸"
    assert max(xs) - min(xs) == pytest.approx(max(ys) - min(ys), abs=3), "压扁了"


def places(page):
    """板上最后一笔经过的点（窗口坐标）：横坐标、纵坐标。"""
    points = page.evaluate(
        "() => { const { p } = __t.strokes().at(-1); return p.flatMap((_, i) => (i % 3 ? [] : [__t.toWindow(p[i], p[i + 1])])); }"
    )
    return [x for x, _y in points], [y for _x, y in points]


def test_a_line_along_the_ruler_keeps_its_angle_when_dragged(browser, server):
    """尺子斜着一点点：沿着它画的线停住变直，方向听尺子的，不摆成水平；接着拖长也是。"""
    mac, tablet = open_pages(browser, server.port, picker=True)
    more_pick(tablet, "形状识别")
    show_ruler(tablet)
    tablet.evaluate("() => __t.turnRuler(2)")
    wait_drawn(tablet)
    (ox, oy), (ux, uy), (nx, ny) = upper_edge(ruler_on_screen(tablet))
    along = [(ox + ux * t - nx * 4, oy + uy * t - ny * 4) for t in range(-150, 151, 4)]
    beyond = [(along[-1][0] + ux * t, along[-1][1] + uy * t) for t in range(0, 81, 4)]
    for then in ([along[-1]], beyond):
        pen_then(tablet, along, then)
        xs, ys = places(tablet)
        tilt = math.degrees(math.atan2(ys[-1] - ys[0], xs[-1] - xs[0]))
        assert tilt == pytest.approx(2, abs=0.3), "没有贴着尺子"
        assert max(xs) - min(xs) == pytest.approx(300 + (80 if then is beyond else 0), abs=6)


# 外壳送来的一笔：起先报的力度都是估计的，真正的力度停住以后才到
SHELL_LINE = """
([points, hold, guess, real]) => {
  const fmax = 4.1666666667;
  const samples = points.map(([x, y], i) => ({
    id: 1, ph: i ? 'move' : 'down', k: 'real', t: 100 + i / 120, x, y, f: guess, fmax, alt: 0.95, az: 2.2, est: ['force'], ui: 1000 + i,
  }));
  const last = samples.at(-1);
  const still = { ...last, t: last.t + hold / 1000, x: last.x + 0.4, ui: 5000 };
  const updates = [...samples, still].map(({ ui }) => ({ ui, f: real, alt: 0.95, az: 2.2 }));
  const batch = (list, more = []) => ({ bridge: 1, samples: list, updates: more, pred: null });
  return [batch(samples), batch([still]), batch([], updates), batch([{ ...still, ph: 'up', t: still.t + 0.01, f: 0, est: [], ui: null }])];
}
"""


def test_the_line_gets_the_force_that_arrives_after_it_was_recognized(browser, server):
    """外壳先报估计的力度，真的晚一点才到：线已经变直了，也要按真的力度变粗。"""
    tablet = open_touch(browser, server.port)
    tablet.evaluate(HELLO, ACTIVE)
    more_pick(tablet, "形状识别")
    tablet.evaluate("() => __t.lookAt(0, 0, 5)")  # 放大了写，粗细差多少才看得出来
    wait_drawn(tablet)
    inks = []
    for guess in (0.4, 3.0):
        batches = tablet.evaluate(SHELL_LINE, [[list(p) for p in LINE_BY_HAND], HOLD, guess, 3.0])
        send(tablet, batches[:2])
        wait_drawn(tablet)  # 图形已经按估计的力度画出来了
        send(tablet, batches[2:])
        wait_strokes(tablet, 1)
        assert_drawn(tablet, [*LINE], within=14)
        inks.append(count(shot(tablet, AREA)))
        undo(tablet, 2)
        wait_strokes(tablet, 0)
    assert inks[0] == pytest.approx(inks[1], rel=0.05), "力度改过以后，线还是原来那么细"


def test_pressing_hard_while_dragging_does_not_thicken_the_line(tablet):
    """轻轻画完停住，再用力拖很远：线的粗细是画的时候的，和轻轻画完就抬笔的一样。"""
    more = walk([LINE_BY_HAND[-1], (600, 520), (260, 520), (600, 300)])
    tablet.evaluate("() => __t.lookAt(0, 0, 5)")  # 放大了写，粗细差多少才看得出来
    wait_drawn(tablet)
    inks = []
    for then in ([LINE_BY_HAND[-1]], more):
        light = [[x, y, i * 8] for i, (x, y) in enumerate(LINE_BY_HAND)]
        at = light[-1][2] + HOLD
        hard = [[x, y, at + i * 8] for i, (x, y) in enumerate(then)]
        tablet.evaluate("(s) => __t.timedPen(s, { stay: true, init: { pressure: 0.1 } })", light)
        tablet.evaluate(
            "(s) => __t.timedPen(s, { down: false, init: { pressure: 1 } })", [*hard, [600, 300, hard[-1][2] + 8]]
        )
        wait_strokes(tablet, 1)
        assert_drawn(tablet, [*LINE], within=14)
        inks.append(count(shot(tablet, AREA)))
        undo(tablet, 2)
        wait_strokes(tablet, 0)
    assert inks[1] == pytest.approx(inks[0], rel=0.03), "拖动时用的力把线变粗了"


def test_a_short_highlighter_arrow_looks_the_same_before_and_after_lifting(tablet):
    """荧光笔画一支很短的箭头：按着笔看到的和抬笔以后的一样，笔尖不会换一种。"""
    choose(tablet, "荧光笔")
    pen(tablet, walk([(400, 300), (456, 301)]), hold=HOLD)
    head = vee((456, 300), size=22)
    start_holding(tablet, head)
    wait_drawn(tablet)
    held = shot(tablet, AREA)
    lift(tablet, head[-1])
    wait_strokes(tablet, 1)
    wait_drawn(tablet)
    a, b = held.tobytes(), shot(tablet, AREA).tobytes()
    changed = sum(1 for i in range(0, len(a), 3) if abs(sum(a[i : i + 3]) - sum(b[i : i + 3])) > 60)
    inked = sum(1 for i in range(0, len(a), 3) if min(a[i : i + 3]) < 200)
    assert inked > 500 and changed <= inked * 0.03, (inked, changed)


def wait_drawn(page):
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    page.wait_for_function("() => __t.drawn()")


# --------------------------------------------------------- 手画的头尾：钩、重叠、冲过头


def test_a_line_whose_pen_hooked_back_at_the_start_becomes_straight(two):
    """起笔先往回带了一小钩再画出去：变直，钩不见了；撤销一次钩还在。"""
    mac, tablet = two
    drawn = walk([(300, 304), (262, 300), (430, 293), (600, 300)])
    pen(tablet, drawn, hold=HOLD)
    wait_strokes(tablet, 1)
    assert_drawn(tablet, [(262, 300), (600, 300)], within=4)
    assert_mirrored(mac, tablet, [(262, 300), (600, 300)])
    undo(tablet)
    off, gap = apart(ink_points(tablet), drawn)
    assert max(off, gap) < 4, "没有回到手写的样子"


def test_a_triangle_whose_ends_cross_becomes_clean(tablet):
    """两条边在起笔的角上交叉、头尾都冲过去一截：多出来的剪掉，三个角干净。"""
    pen(tablet, walk([(262, 420), (400, 180), (520, 380), (216, 380)], shake=2), hold=HOLD)
    wait_strokes(tablet, 1)
    dots = ink_points(tablet)
    top, left, right = min(dots, key=lambda p: p[1]), min(dots), max(dots)
    assert max(y for _x, y in dots) < 392 and left[0] > 265, "头尾多出来的还在"
    assert abs(left[1] - right[1]) <= 3, "底边没有放平"
    assert apart(dots, [top, right, left, top])[0] < 5, "边不是直的"


def test_a_circle_that_goes_past_its_start_becomes_clean(tablet):
    """一圈画完又多画一段，和开头并排、不重合：变成圆，多出来的不见了。"""
    cx, cy, r = CIRCLE
    turns = [(-1.2 + 2 * math.pi * 1.12 * i / 100, i / 100) for i in range(101)]
    drawn = [
        (cx + r * (1 + k) * math.cos(t), cy + r * (1 + k) * math.sin(t))
        for t, k in ((t, 0.22 * f**8) for t, f in turns)
    ]
    pen(tablet, drawn, hold=HOLD)
    wait_strokes(tablet, 1)
    dots = ink_points(tablet)
    xs, ys = [x for x, _y in dots], [y for _x, y in dots]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    assert w == pytest.approx(h, abs=3) and w == pytest.approx(2 * r, abs=16)
    around = [math.dist(p, ((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2)) for p in dots]
    assert max(around) - min(around) < 9, "不是一个干净的圆"
