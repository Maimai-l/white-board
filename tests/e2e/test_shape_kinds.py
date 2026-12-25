"""形状识别第二步：箭头、圆和椭圆、矩形（docs/backlog/037-shape-recognition-v2.md 的验收）。

像用户一样用笔画，看两台设备屏幕上画出来的东西。笔是合成的指针事件，停顿用事件自己的时间戳
（``__t.timedPen``），不真的等。直线、停顿多久、开关记在哪里，见 test_shapes.py。
"""

from __future__ import annotations

import math

import pytest

from e2e.more import more_checked, more_pick
from e2e.screen import carry, count, shot
from e2e.support import (
    go_offline,
    go_online,
    open_mac,
    open_pages,
    open_touch,
    wait_delivered,
    wait_seq,
    wait_strokes,
)
from e2e.test_brushes import near
from e2e.test_export_pens_on_screen import exported, on_screen, paper

HOLD = 650  # 停这么久（毫秒），比 PAUSE_MS 长
AREA = (170, 120, 770, 560)  # 两台设备上都露着的一块画布（平板的窗口坐标）


# ---------------------------------------------------------------- 画一笔


def walk(corners, step=4, shake=0.0):
    """沿折线走，每 ``step`` 像素一个点；``shake``：慢慢地歪出去多少像素。"""
    points = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        n = max(1, round(math.dist((ax, ay), (bx, by)) / step))
        points += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(n)]
    points.append(corners[-1])
    last = len(points) - 1
    return [
        (x + shake * math.sin(9.4 * i / last), y + shake * math.sin(7 * i / last + 1.8) - shake * math.sin(1.8))
        for i, (x, y) in enumerate(points)
    ]


def pen(page, points, hold=0, **kwargs):
    """画一笔，最后停 ``hold`` 毫秒再抬。"""
    samples = [[x, y, i * 8] for i, (x, y) in enumerate(points)]
    samples.append([*points[-1], samples[-1][2] + 8 + hold])
    page.evaluate("([samples, how]) => __t.timedPen(samples, how)", [samples, kwargs])


def wobbly_circle(cx, cy, r, n=90):
    """手画的圆：半径忽大忽小，收笔差一点没接上。"""
    points = []
    for i in range(n + 1):
        t = -1.2 + 2 * math.pi * 0.985 * i / n
        k = r * (1 + 0.055 * math.sin(3 * t + 0.4) + 0.03 * math.sin(2 * t))
        points.append((cx + k * math.cos(t), cy + k * math.sin(t)))
    return points


# 手画的矩形：四个角都不准，收笔差一点
BOX = (305, 177, 555, 354)
BOX_BY_HAND = walk([(302, 186), (556, 175), (563, 364), (296, 356), (303, 192)], shake=5)
CIRCLE = (440, 300, 110)
CIRCLE_BY_HAND = wobbly_circle(*CIRCLE)
LINE = ((260, 300), (600, 300))
LINE_BY_HAND = walk([(260, 302), (430, 290), (600, 300)])


def vee(tip, size=34, dy=0):
    x, y = tip
    return walk([(x - size, y - size * 0.55 + dy), (x, y + dy), (x - size, y + size * 0.55 + dy)])


# ----------------------------------------------------------- 屏幕上画的是什么


def ring(cx, cy, r, n=72):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def corners_of(box):
    x0, y0, x1, y1 = box
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def away(point, path):
    """点到折线的距离。"""
    px, py = point
    best = math.inf
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(px - ax - t * dx, py - ay - t * dy))
    return best


def ink_points(page, area=AREA):
    """屏幕上这一块里的墨迹像素（窗口坐标）。"""
    image = shot(page, area)
    left, top = round(area[0]), round(area[1])
    data = image.tobytes()
    width = image.width
    return [
        (left + i // 3 % width, top + i // 3 // width)
        for i in range(0, len(data), 3)
        if data[i] + data[i + 1] + data[i + 2] < 250
    ]


def how_far(page, *paths, area=AREA):
    """屏幕上的墨迹和这些线差多远：``(墨迹离线最远, 线离墨迹最远)``。"""
    return apart(ink_points(page, area), *paths)


def apart(dots, *paths):
    assert dots, "屏幕上没有墨迹"
    off = max(min(away(dot, path) for path in paths) for dot in dots)
    gap = max(min(math.dist(p, dot) for dot in dots) for path in paths for p in walk(path, step=12))
    return off, gap


def assert_drawn(page, *paths, area=AREA, within=6.0):
    off, gap = how_far(page, *paths, area=area)
    assert off <= within and gap <= within, f"墨迹离这个图形最远 {off:.1f}，图形上最远有 {gap:.1f} 像素没有墨"


def assert_mirrored(mac, tablet, *paths):
    """Mac 的屏幕上是同样的图形。"""
    wait_seq(mac, tablet)
    moved = [[carry(tablet, mac, (x, y, x, y))[:2] for x, y in path] for path in paths]
    assert_drawn(mac, *moved, area=carry(tablet, mac, AREA))


def same_picture(a, b, most=0.02):
    """两张截图几乎一样：不一样的像素占墨迹的比例。"""
    pa, pb = a.tobytes(), b.tobytes()
    changed = sum(1 for i in range(0, len(pa), 3) if abs(sum(pa[i : i + 3]) - sum(pb[i : i + 3])) > 240)
    return changed <= most * max(1, count(a), count(b))


def undo(page, times=1):
    for _ in range(times):
        page.click('#toolbar button[aria-label="撤销"]')


def shapes_on(tablet):
    more_pick(tablet, "形状识别")
    assert more_checked(tablet, "形状识别") is True


@pytest.fixture
def two(browser, server):
    """Mac 和一台平板，平板上开着形状识别。"""
    mac, tablet = open_pages(browser, server.port)
    shapes_on(tablet)
    return mac, tablet


@pytest.fixture
def tablet(browser, server):
    page = open_touch(browser, server.port)
    shapes_on(page)
    return page


def arrow_paths(tail, tip, head):
    """箭头应该画成的线：杆子，两撇各约 28°。"""
    r = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    barbs = [(tip[0] - head * math.cos(r + s * 0.5), tip[1] - head * math.sin(r + s * 0.5)) for s in (1, -1)]
    return [[tail, tip], [barbs[0], tip, barbs[1]]]


def head_size(page, tail, tip, sizes, *others):
    """两撇画多长和屏幕上最合。"""
    dots = ink_points(page)
    return min(range(*sizes, 3), key=lambda size: max(apart(dots, *arrow_paths(tail, tip, size), *others)))


def assert_arrow(page, tail, tip, sizes=(24, 60), mirror=None):
    """屏幕上是一支从 ``tail`` 指向 ``tip`` 的箭头，头的大小在 ``sizes`` 之间。"""
    paths = arrow_paths(tail, tip, head_size(page, tail, tip, sizes))
    assert_drawn(page, *paths)
    if mirror:
        assert_mirrored(mirror, page, *paths)
    return paths


# --------------------------------------------------------- 圆、矩形：停住变规整


def test_a_rough_rectangle_becomes_a_clean_one_on_both_devices(two):
    mac, tablet = two
    pen(tablet, BOX_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    assert_drawn(tablet, corners_of(BOX))
    assert_mirrored(mac, tablet, corners_of(BOX))


def test_a_rough_circle_becomes_a_clean_one_on_both_devices(two):
    mac, tablet = two
    pen(tablet, CIRCLE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    assert_drawn(tablet, ring(*CIRCLE), within=5)
    assert_mirrored(mac, tablet, ring(*CIRCLE))


def test_a_triangle_and_a_diamond_become_clean(tablet):
    corners = [(360, 180), (480, 380), (250, 376), (358, 186)]
    pen(tablet, walk(corners, shake=5), hold=HOLD)
    wait_strokes(tablet, 1)
    dots = ink_points(tablet)
    top, left, right = min(dots, key=lambda p: p[1]), min(dots), max(dots)
    assert abs(left[1] - right[1]) <= 2, "底边没有放平"
    assert apart(dots, [top, right, left, top])[0] < 4, "边不是直的"
    undo(tablet, 2)
    wait_strokes(tablet, 0)
    diamond = [(400, 180), (520, 262), (402, 340), (282, 258), (397, 185)]
    pen(tablet, walk(diamond, shake=5), hold=HOLD)
    wait_strokes(tablet, 1)
    dots = ink_points(tablet)
    top, left, right, low = min(dots, key=lambda p: p[1]), min(dots), max(dots), max(dots, key=lambda p: p[1])
    assert abs(left[1] - right[1]) <= 4 and abs(top[0] - low[0]) <= 4, "没有摆正"
    assert apart(dots, [top, right, low, left, top])[0] < 4, "边不是直的"


@pytest.mark.parametrize("kind", ["rectangle", "circle"])
def test_dragging_without_lifting_resizes_it(two, kind):
    """停住以后不抬笔往外拖一倍远：图形绕中心放大一倍，另一台设备也是。"""
    mac, tablet = two
    drawn = BOX_BY_HAND if kind == "rectangle" else CIRCLE_BY_HAND
    center = (430, 270) if kind == "rectangle" else CIRCLE[:2]
    far = (center[0] + (drawn[-1][0] - center[0]) * 1.5, center[1] + (drawn[-1][1] - center[1]) * 1.5)
    pull = [(x, y, 8 * len(drawn) + HOLD + 8 * i) for i, (x, y) in enumerate(walk([drawn[-1], far]))]
    samples = [[x, y, i * 8] for i, (x, y) in enumerate(drawn)] + [list(p) for p in pull]
    samples.append([*far, samples[-1][2] + 8])
    tablet.evaluate("(samples) => __t.timedPen(samples)", samples)
    wait_strokes(mac, 1)
    big = corners_of((243, 133, 618, 399)) if kind == "rectangle" else ring(*CIRCLE[:2], CIRCLE[2] * 1.5)
    assert_drawn(tablet, big, within=9)
    assert_mirrored(mac, tablet, big)


def test_dragging_moves_the_end_of_a_line_and_an_arrow(tablet):
    for points in (LINE_BY_HAND, walk([(260, 300), (600, 302), (566, 280), (600, 301), (566, 322)])):
        end = points[-1]
        to = (end[0] - 40, end[1] + 160)
        samples = [[x, y, i * 8] for i, (x, y) in enumerate(points)]
        t = samples[-1][2] + HOLD
        samples += [[x, y, t + 8 * i] for i, (x, y) in enumerate(walk([end, to]))]
        samples.append([*to, samples[-1][2] + 8])
        tablet.evaluate("(samples) => __t.timedPen(samples)", samples)
        wait_strokes(tablet, 1)
        if points is LINE_BY_HAND:
            assert_drawn(tablet, [(260, 302), (560, 460)])
        else:
            assert_arrow(tablet, (260, 300), (560, 462))
        undo(tablet, 2)
        wait_strokes(tablet, 0)


def test_undo_brings_back_the_hand_drawing(two):
    """撤销一次回到手写的样子，再撤销一次才没了；重做两次又变规整。"""
    mac, tablet = two
    for drawn, clean in ((BOX_BY_HAND, corners_of(BOX)), (CIRCLE_BY_HAND, ring(*CIRCLE))):
        pen(tablet, drawn)  # 没停：照原样
        wait_strokes(tablet, 1)
        by_hand = shot(tablet, AREA)
        undo(tablet)
        wait_strokes(tablet, 0)

        pen(tablet, drawn, hold=HOLD)
        wait_strokes(tablet, 1)
        assert_drawn(tablet, clean)
        undo(tablet)
        assert same_picture(shot(tablet, AREA), by_hand), "没有回到手写的样子"
        wait_seq(mac, tablet)
        off, gap = how_far(mac, [carry(tablet, mac, (x, y, x, y))[:2] for x, y in drawn], area=carry(tablet, mac, AREA))
        assert max(off, gap) < 6, "另一台设备没有回到手写的样子"
        tablet.click('#toolbar button[aria-label="重做"]')
        assert_drawn(tablet, clean)
        undo(tablet, 2)
        wait_strokes(tablet, 0)
        wait_strokes(mac, 0)


# ----------------------------------------------------------------- 箭头


def test_a_vee_at_the_end_of_a_line_makes_an_arrow(two):
    """直线变直以后在一端补 V，抬笔就合成，不用停；撤销一次回到直线和手画的 V。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, vee((604, 303)))
    assert_arrow(tablet, *LINE, mirror=mac)
    assert tablet.evaluate("() => __t.strokeCount()") == 1
    wait_strokes(mac, 1)

    undo(tablet)
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    assert_drawn(tablet, [LINE[0], LINE[1]], vee((604, 303)), within=4)
    assert_mirrored(mac, tablet, [LINE[0], LINE[1]], vee((604, 303)))
    undo(tablet)  # 手画的 V 没了，线还在
    wait_strokes(mac, 1)
    assert_drawn(tablet, [LINE[0], LINE[1]], within=4)
    # 再补一次还能合成
    pen(tablet, vee((598, 298)))
    assert_arrow(tablet, *LINE, mirror=mac)


def test_the_head_goes_on_whichever_end_it_is_drawn(tablet):
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, [(860 - x, y) for x, y in vee((600, 302))])
    wait_strokes(tablet, 1)
    assert_arrow(tablet, LINE[1], LINE[0])


def test_two_barbs_make_an_arrow(two):
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, walk([(602, 299), (570, 281)]))
    wait_strokes(tablet, 2)  # 一撇还不是箭头
    pen(tablet, walk([(601, 302), (571, 320)]))
    wait_strokes(tablet, 1)
    assert_arrow(tablet, *LINE, mirror=mac)
    undo(tablet)
    wait_strokes(tablet, 3)
    wait_strokes(mac, 3)


def test_a_small_triangle_makes_an_arrow(two):
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, walk([(601, 300), (573, 286), (574, 316), (603, 301)]))
    wait_strokes(tablet, 1)
    assert_arrow(tablet, *LINE, sizes=(14, 60), mirror=mac)


def test_an_arrow_drawn_head_first(two):
    """先画头，再画线停住。"""
    mac, tablet = two
    pen(tablet, vee((600, 300)))
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(tablet, 1)
    assert_arrow(tablet, *LINE, mirror=mac)
    undo(tablet)
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)


def test_a_head_on_a_line_that_was_not_straightened_needs_a_pause(tablet):
    pen(tablet, LINE_BY_HAND)
    pen(tablet, vee((600, 300)))
    wait_strokes(tablet, 2)
    undo(tablet)
    pen(tablet, vee((600, 300)), hold=HOLD)
    wait_strokes(tablet, 1)
    assert_arrow(tablet, (260, 301), LINE[1])


@pytest.mark.parametrize("how", ["both barbs", "past the tip", "one barb"])
def test_an_arrow_in_one_stroke(two, how):
    mac, tablet = two
    strokes = {
        "both barbs": [(260, 300), (600, 302), (568, 281), (600, 301), (567, 321)],
        "past the tip": [(260, 300), (600, 302), (566, 282), (624, 296), (572, 330)],
        "one barb": [(260, 300), (600, 302), (562, 278)],
    }
    pen(tablet, walk(strokes[how]), hold=HOLD)
    wait_strokes(tablet, 1)
    assert_arrow(tablet, (260, 300), (600, 300), mirror=mac)
    undo(tablet)
    wait_strokes(tablet, 1)
    off, _gap = how_far(tablet, strokes[how])
    assert off < 5, "没有回到手写的样子"


def test_the_other_barb_completes_a_hooked_line(tablet):
    """线带一侧倒钩，抬笔再补另一侧：没停住也合成。"""
    pen(tablet, walk([(260, 300), (600, 301), (566, 280)]))
    pen(tablet, walk([(600, 301), (568, 322)]))
    wait_strokes(tablet, 1)
    assert_arrow(tablet, (260, 300), (600, 300))


# ----------------------------------------------------------------- 不该变的


def test_things_near_a_line_do_not_make_an_arrow(tablet):
    """线中间的字母 v、线一端的竖线、离得远的 V：都不动。"""
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    others = [
        walk([(420, 282), (431, 306), (442, 282)]),
        walk([(600, 268), (601, 332)]),
        vee((600, 300), dy=70),
    ]
    for i, other in enumerate(others):
        pen(tablet, other)
        wait_strokes(tablet, i + 2)
    assert_drawn(tablet, [LINE[0], LINE[1]], *others, within=4)


# 字母和数字，高 1 个单位；一个字几笔就是几条
WRITING = {
    "a": [
        [
            (0.6, 0.35),
            (0.3, 0.28),
            (0.05, 0.55),
            (0.12, 0.9),
            (0.4, 0.95),
            (0.6, 0.6),
            (0.6, 0.3),
            (0.62, 0.9),
            (0.8, 1),
        ]
    ],
    "b": [[(0, 0), (0, 1), (0.02, 0.6), (0.3, 0.42), (0.55, 0.65), (0.45, 0.95), (0.1, 1)]],
    "d": [[(0.55, 0.45), (0.25, 0.4), (0.02, 0.7), (0.2, 1), (0.5, 0.85), (0.58, 0), (0.6, 1)]],
    "e": [[(0.05, 0.65), (0.55, 0.62), (0.4, 0.38), (0.1, 0.45), (0, 0.75), (0.25, 1), (0.6, 0.9)]],
    "g": [
        [(0.5, 0.35), (0.2, 0.3), (0.02, 0.55), (0.2, 0.8), (0.5, 0.6), (0.52, 0.3), (0.5, 1.2), (0.2, 1.35), (0, 1.2)]
    ],
    "k": [[(0, 0), (0, 1)], [(0.5, 0.4), (0.03, 0.7), (0.55, 1)]],
    "o": [[(0.3, 0.4), (0.05, 0.5), (0, 0.8), (0.25, 1), (0.52, 0.85), (0.52, 0.55), (0.28, 0.4)]],
    "s": [[(0.5, 0.45), (0.2, 0.38), (0.05, 0.55), (0.3, 0.7), (0.5, 0.85), (0.25, 1), (0, 0.92)]],
    "v": [[(0, 0.4), (0.25, 1), (0.5, 0.4)]],
    "z": [[(0, 0.4), (0.5, 0.4), (0.02, 1), (0.55, 0.98)]],
    "0": [[(0.3, 0), (0.05, 0.2), (0, 0.7), (0.2, 1), (0.5, 0.85), (0.55, 0.3), (0.3, 0)]],
    "2": [[(0, 0.25), (0.25, 0), (0.55, 0.2), (0.4, 0.55), (0, 1), (0.6, 0.98)]],
    "3": [[(0, 0.1), (0.35, 0), (0.5, 0.25), (0.2, 0.45), (0.55, 0.7), (0.3, 1), (0, 0.9)]],
    "4": [[(0.4, 0), (0, 0.65), (0.65, 0.65)], [(0.45, 0.35), (0.45, 1)]],
    "7": [[(0, 0), (0.55, 0.02), (0.2, 1)]],
    "8": [[(0.5, 0.1), (0.2, 0), (0.1, 0.3), (0.5, 0.65), (0.4, 1), (0.05, 0.9), (0.15, 0.55), (0.5, 0.15)]],
    "9": [[(0.5, 0.2), (0.2, 0), (0, 0.25), (0.2, 0.5), (0.5, 0.25), (0.5, 0.1), (0.45, 1)]],
}


def handwriting():
    """写两行字，每个字高 34 像素：每一笔在屏幕上的点。"""
    strokes = []
    for i, parts in enumerate(WRITING.values()):
        left, top = 190 + i % 9 * 58, 130 + i // 9 * 90
        for part in parts:
            strokes.append(walk([(left + 34 * x, top + 34 * y) for x, y in part], step=3))
    return strokes


def is_line(points):
    return max(away(p, [points[0], points[-1]]) for p in points) < 3


def test_a_page_of_writing_stays_as_written(two):
    """字母和数字，每一笔末尾都停一下：和关着形状识别写出来的一样。本来就是一条线的不算。"""
    _mac, tablet = two
    strokes = [points for points in handwriting() if not is_line(points)]
    more_pick(tablet, "形状识别")
    for points in strokes:
        pen(tablet, points, hold=HOLD)
    wait_strokes(tablet, len(strokes))
    plain = shot(tablet, AREA)
    undo(tablet, len(strokes))
    wait_strokes(tablet, 0)
    more_pick(tablet, "形状识别")
    for points in strokes:
        pen(tablet, points, hold=HOLD)
    wait_strokes(tablet, len(strokes))
    assert same_picture(shot(tablet, AREA), plain, most=0), "有一笔变成了图形"


def test_everything_stays_with_the_switch_off(browser, server):
    tablet = open_touch(browser, server.port)
    assert more_checked(tablet, "形状识别") is False
    for points in (BOX_BY_HAND, CIRCLE_BY_HAND, walk([(260, 300), (600, 302), (568, 281), (600, 301), (567, 321)])):
        pen(tablet, points)
        wait_strokes(tablet, 1)
        by_hand = shot(tablet, AREA)
        undo(tablet)
        wait_strokes(tablet, 0)
        pen(tablet, points, hold=HOLD)
        wait_strokes(tablet, 1)
        assert same_picture(shot(tablet, AREA), by_hand)
        undo(tablet)
        wait_strokes(tablet, 0)
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    pen(tablet, vee((600, 300)), hold=HOLD)
    wait_strokes(tablet, 2)


# ------------------------------------------------- 两台设备、断线、画到一半换工具


def start_holding(tablet, points):
    """画完停够了、还按着笔：屏幕上已经是图形，还没提交。"""
    samples = [[x, y, i * 8] for i, (x, y) in enumerate(points)]
    samples.append([*points[-1], samples[-1][2] + HOLD])
    tablet.evaluate("(samples) => __t.timedPen(samples, { stay: true })", samples)


def lift(tablet, at):
    tablet.evaluate("([x, y]) => __t.fire('pointerup', x, y)", list(at))


def test_both_devices_draw_at_the_same_time(two):
    """平板的矩形还按着，Mac 写了一笔；两边最后都有这两样。"""
    mac, tablet = two
    start_holding(tablet, BOX_BY_HAND)
    assert_drawn(tablet, corners_of(BOX))
    line = [carry(tablet, mac, (x, y, x, y))[:2] for x, y in ((220, 480), (640, 480))]
    mac.bring_to_front()
    mac.mouse.move(*line[0])
    mac.mouse.down()
    mac.mouse.move(*line[1], steps=20)
    mac.mouse.up()
    wait_strokes(tablet, 1)
    lift(tablet, BOX_BY_HAND[-1])
    wait_strokes(tablet, 2)
    wait_strokes(mac, 2)
    paths = (corners_of(BOX), [(220, 480), (640, 480)])
    assert_drawn(tablet, *paths)
    assert_mirrored(mac, tablet, *paths)


def test_shapes_drawn_offline_arrive_later(two):
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_delivered(tablet)
    go_offline(tablet)
    pen(tablet, vee((600, 300)))
    pen(tablet, walk([(302, 406), (556, 395), (563, 544), (296, 536), (303, 412)], shake=4), hold=HOLD)
    wait_strokes(tablet, 2)
    paths = assert_arrow_and(tablet, corners_of((300, 401, 560, 540)))
    go_online(tablet)
    wait_delivered(tablet)
    wait_strokes(mac, 2)
    assert_mirrored(mac, tablet, *paths)


def assert_arrow_and(page, *others):
    paths = [*arrow_paths(*LINE, head_size(page, *LINE, (24, 60), *others)), *others]
    assert_drawn(page, *paths)
    return paths


def test_changing_tools_while_the_shape_is_held_keeps_it(two):
    """图形出来了、还没抬笔，另一只手点了橡皮：图形完整地留下，两边一样。"""
    mac, tablet = two
    start_holding(tablet, BOX_BY_HAND)
    tablet.evaluate("() => document.querySelector('#toolbar button[aria-label=\"橡皮擦\"]').click()")
    lift(tablet, BOX_BY_HAND[-1])
    wait_strokes(tablet, 1)
    wait_strokes(mac, 1)
    assert_drawn(tablet, corners_of(BOX))
    assert_mirrored(mac, tablet, corners_of(BOX))


def test_the_line_was_erased_elsewhere_before_the_head_is_drawn(two):
    """线刚被 Mac 擦掉，平板再补头：没有线可合，V 照原样留着，两边一样。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    mac.evaluate("() => __t.removeStrokes(__t.strokes().map((s) => s.id))")
    wait_strokes(tablet, 0)
    pen(tablet, vee((600, 300)), hold=HOLD)
    wait_strokes(tablet, 1)
    assert_drawn(tablet, vee((600, 300)), within=4)
    assert_mirrored(mac, tablet, vee((600, 300)))


@pytest.mark.parametrize("when", ["held", "offline"])
def test_the_line_is_erased_elsewhere_while_the_arrow_is_made(two, when):
    """合成的同时 Mac 擦掉了那条线（平板还按着笔，或者断着线）：平板上的箭头完整留下，两边一样；
    撤销一次也不会少掉手画的头。"""
    mac, tablet = two
    pen(tablet, LINE_BY_HAND, hold=HOLD)
    wait_strokes(mac, 1)
    wait_delivered(tablet)
    erase = "() => __t.removeStrokes(__t.strokes().map((s) => s.id))"
    if when == "held":
        start_holding(tablet, vee((600, 300)))
        assert_arrow(tablet, *LINE)
        mac.evaluate(erase)
        wait_strokes(tablet, 0)
        lift(tablet, vee((600, 300))[-1])
    else:
        go_offline(tablet)
        pen(tablet, vee((600, 300)))
        mac.evaluate(erase)
        wait_strokes(mac, 0)
        go_online(tablet)
        wait_delivered(tablet)
    wait_strokes(mac, 1)
    wait_strokes(tablet, 1)
    assert_arrow(tablet, *LINE, mirror=mac)
    undo(tablet)
    mac.wait_for_function("() => __t.strokeCount() >= 1 && __t.strokes().every((s) => s.p.length !== 0)")
    wait_seq(mac, tablet)
    assert tablet.evaluate("() => __t.strokePlaces()") == mac.evaluate("() => __t.strokePlaces()")
    dots = ink_points(tablet, (560, 270, 612, 330))
    assert dots, "手画的头没了"


# ------------------------------------------------------------- 三支笔、导出


@pytest.fixture
def sheet(browser, server, tmp_path):
    """一张白纸，Mac 和平板都开着；返回两个页面，和「图上坐标 → 平板窗口坐标」。"""
    mac, at = paper(browser, server, tmp_path)
    tablet = open_touch(browser, server.port)
    tablet.wait_for_function("(id) => __t.board().id === id", arg=mac.evaluate("() => __t.board().id"))
    shapes_on(tablet)

    def to(x, y):
        return tuple(carry(mac, tablet, (*at(x, y), *at(x, y)))[:2])

    return mac, at, tablet, to


def choose(page, name):
    page.click(f'#toolbar button[aria-label="{name}"]')


@pytest.mark.parametrize("name", ["钢笔", "马克笔", "荧光笔"])
def test_a_shape_has_one_even_width_and_clean_corners(sheet, name):
    """三支笔各画一个矩形、一个圆、一支箭头：屏幕、PNG、PDF 里四条边一样粗、圆的上下和左右一样粗、
    角上有墨；荧光笔首尾相接的地方、转角和箭头的尖都不比别处深。"""
    mac, at, tablet, to = sheet
    choose(tablet, name)
    by_hand = [
        walk([(122, 136), (416, 126), (423, 313), (117, 306), (124, 140)], shake=4),
        wobbly_circle(640, 220, 90),
        walk([(120, 480), (420, 482)]),
    ]
    for points in by_hand:
        pen(tablet, [to(x, y) for x, y in points], hold=HOLD)
    pen(tablet, [to(x, y) for x, y in walk([(370, 448), (420, 482), (372, 514)])])
    wait_strokes(tablet, 3)
    wait_strokes(mac, 3)
    wait_seq(mac, tablet)
    choose(mac, "钢笔")
    mac.mouse.move(*at(860, 600))
    seen = {"屏幕": on_screen(mac, at), "PNG": exported(mac, "PNG")}
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".export-card", state="detached")
    seen["PDF"] = exported(mac, "PDF")
    for where, image in seen.items():
        top, bottom = stripe(image, 270, 131, 0, 1), stripe(image, 270, 309, 0, 1)
        left, right = stripe(image, 120, 220, 1, 0), stripe(image, 420, 220, 1, 0)
        widths = [top[1], bottom[1], left[1], right[1]]
        assert max(widths) - min(widths) <= 1, (where, "四条边不一样粗", widths)
        circle = [stripe(image, 640, y, 0, 1)[1] for y in (130, 310)] + [
            stripe(image, x, 220, 1, 0)[1] for x in (550, 730)
        ]
        assert max(circle) - min(circle) <= 2, (where, "圆的粗细不匀", circle)
        ink = image.getpixel((270, round(top[0])))
        for corner in ((left[0], top[0]), (right[0], top[0]), (right[0], bottom[0]), (left[0], bottom[0])):
            pixel = image.getpixel((round(corner[0]), round(corner[1])))
            assert near(pixel, ink, 40), (where, "角上缺了一块", corner, pixel)
        # 没有哪里比一条边的中间更深
        for area in ((60, 100, 480, 380), (500, 100, 780, 380), (60, 400, 480, 560)):
            data = image.crop(area).tobytes()
            darkest = [min(data[k::3]) for k in range(3)]
            assert near(darkest, ink, 8), (where, area, "有地方叠深了", darkest, ink)


def stripe(image, x, y, dx, dy):
    """(x, y) 附近横着（或竖着）穿过去的那条线：中心在哪、多粗。"""
    inked = [k for k in range(-45, 46) if min(image.getpixel((x + k * dx, y + k * dy))) < 170]
    assert inked, (x, y, "没有墨")
    middle = (inked[0] + inked[-1]) / 2
    return (x + middle if dx else y + middle), len(inked)
