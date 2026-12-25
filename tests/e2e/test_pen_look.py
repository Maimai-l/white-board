"""钢笔写出来的样子：压感读数乱跳不留毛刺、写得出轻重、收笔有笔锋（docs/backlog/043-pen-look.md）。

用户 2026-12-25：「无数人都认为目前的笔迹算法奇丑无比。」又问：「没有测试网页输入会不会出现毛刺？」

这里像真的笔那样用网页的 pointer 事件写：一次 pointermove 带着 getCoalescedEvents 里的四个采样，每个采样有
自己的位置、笔压、倾角和时间。量的是截图上的线有多粗，不看内部的值。iPad 的 Safari 报的笔压比外壳小一半多，
两种都写。一帧只有一个采样的老 Safari 在 test_sparse_ink.py。
"""

from __future__ import annotations

import random
import statistics

import pytest

from e2e.screen import shot
from e2e.support import IPAD_UA, pick_pixel_eraser, prepare, wait_online, wait_strokes

WRITE = """([points, stay]) => {
  const stage = document.getElementById("stage");
  const make = (type, [x, y, force, tilt = 5]) => {
    const event = new PointerEvent(type, {
      clientX: x, clientY: y, pressure: force, tiltX: tilt, tiltY: 0, pointerType: "pen", pointerId: 9,
      isPrimary: true, buttons: type === "pointerup" ? 0 : 1, bubbles: true, cancelable: true,
    });
    window.penClock = (window.penClock || performance.now()) + 4;
    Object.defineProperty(event, "timeStamp", { value: window.penClock });
    return event;
  };
  const last = points.length - 1;
  stage.dispatchEvent(make("pointerdown", points[0]));
  for (let i = 1; i < last; i += 4) {
    const merged = points.slice(i, Math.min(i + 4, last)).map((point) => make("pointermove", point));
    const event = make("pointermove", points[Math.min(i + 3, last - 1)]);
    Object.defineProperty(event, "getCoalescedEvents", { value: () => merged });
    stage.dispatchEvent(event);
  }
  if (!stay) stage.dispatchEvent(make("pointerup", points[last]));
}"""

# 正常写字时的笔压：iPad 上的 Safari、报满整个量程的
SMALL, FULL = 0.153, 0.35
Y = 400


def open_page(browser, server, ipad=False):
    """一像素画两个点的窗口，拿着最粗的钢笔，粗细量得准一些。``ipad``：浏览器说自己是 iPad 上的 Safari
    （工具栏还是 Mac 的那条，好选粗细）。"""
    context = browser.new_context(
        viewport={"width": 1180, "height": 800},
        device_scale_factor=2,
        **({"user_agent": IPAD_UA, "has_touch": True} if ipad else {}),
    )
    page = prepare(context.new_page())
    page.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(page)
    page.click('#toolbar button[aria-label="钢笔"]')
    page.locator('#props [role="radiogroup"][aria-label="粗细"] [role="radio"]').last.click()
    return page


def write(page, forces, x0=150, step=4.0, tilt=lambda i: 5, y=Y, stay=False):
    """从 x0 起往右横着写一笔，每个采样走 step 像素。"""
    points = [[x0 + step * i, y, force, tilt(i)] for i, force in enumerate(forces)]
    page.evaluate(WRITE, [points, stay])
    return points[-1][0]


def thickness(page, x0, x1, y=Y):
    """x0 到 x1（窗口坐标）每一列有多少墨，单位是窗口像素。边上半透明的像素按深浅算。"""
    image = shot(page).convert("L").crop((int(2 * x0), 2 * (y - 40), int(2 * x1), 2 * (y + 40)))
    wide, high = image.size
    pixels = image.load()
    return [sum(min(1.0, max(0, 190 - pixels[x, y]) / 160) for y in range(high)) / 2 for x in range(wide)]


def steepest(widths, within):
    """相距 within 像素的两处粗细差多少，占这一笔中位粗细的几成。"""
    apart = 2 * within
    return max(abs(a - b) for a, b in zip(widths, widths[apart:])) / statistics.median(widths)


def shaky(count, usual):
    rng = random.Random(5)
    return [usual * (1 + rng.uniform(-0.35, 0.35)) for _ in range(count)]


def with_readings(count, usual, reading):
    """平稳写着，中途隔一阵来一个不对的读数。"""
    forces = [usual] * count
    for i in range(count // 6, count, count // 5):
        forces[i] = reading
    return forces


def lifting(count, usual):
    """慢慢变轻，抬笔前最后几下是 0.005、0.005、0（真机录像里就是这样）。"""
    ease = max(4, count // 4)
    return [usual * (0.5 + 0.5 * min(1, (count - i) / ease)) for i in range(count - 3)] + [0.005, 0.005, 0]


READINGS = {
    "抖动": shaky,
    "突跳": lambda count, usual: with_readings(count, usual, usual * 2.8),
    "掉到 0": lambda count, usual: with_readings(count, usual, 0),
    "掉到 0.005": lambda count, usual: with_readings(count, usual, 0.005),
    "抬笔": lifting,
}


@pytest.mark.webkit
@pytest.mark.parametrize("ipad", [True, False], ids=["iPad 的 Safari", "整个量程"])
def test_wrong_force_readings_leave_no_burr(browser, server, ipad):
    """笔压抖动、突跳、掉到 0、抬笔前掉下来，线都不能突然变粗变细。"""
    page = open_page(browser, server, ipad)
    usual = SMALL if ipad else FULL
    x0 = 150
    for step in (1.5, 4.0, 12.0):  # 写得慢、正常、快
        for name, readings in READINGS.items():
            end = write(page, readings(int(640 / step), usual), x0, step)
            wait_strokes(page, 1)
            widths = thickness(page, x0 + 40, end - 45)
            what = f"{name}，每个采样走 {step} 像素"
            assert min(widths) > 1, what
            assert steepest(widths, 2) < 0.06, what  # 看得见的一个台阶
            if name in ("掉到 0", "掉到 0.005", "突跳"):
                assert max(widths) / min(widths) < 1.45, what  # 单个读数不对，鼓不出一个包、也掐不断
            page.keyboard.press("ControlOrMeta+z")
            wait_strokes(page, 0)


@pytest.mark.webkit
def test_a_sudden_tilt_leaves_no_burr(browser, server):
    """倾角从竖着一下变成斜着：线慢慢变粗，没有台阶。"""
    page = open_page(browser, server)
    end = write(page, [FULL] * 160, tilt=lambda i: 60 if i > 80 else 5)
    wait_strokes(page, 1)
    widths = thickness(page, 190, end - 45)
    assert steepest(widths, 2) < 0.06
    assert statistics.mean(widths[-100:]) > 1.1 * statistics.mean(widths[:100])


@pytest.mark.webkit
@pytest.mark.parametrize("ipad", [True, False], ids=["iPad 的 Safari", "整个量程"])
def test_pressing_harder_shows(browser, server, ipad):
    """一笔里轻的地方和重的地方看得出差别；用写字常用的力度，不是压到底。"""
    page = open_page(browser, server, ipad)
    light, heavy = (0.08, 0.34) if ipad else (0.2, 0.6)
    end = write(page, [light] * 60 + [heavy] * 60)
    wait_strokes(page, 1)
    widths = thickness(page, 190, end - 45)
    thin, thick = statistics.median(widths[:200]), statistics.median(widths[-200:])
    assert 1.35 < thick / thin < 2.2, (thin, thick)


@pytest.mark.webkit
def test_the_web_and_the_shell_write_equally_thick(browser, server):
    """同样的手，iPad 上的 Safari 报 0.153，外壳报 0.35：写出来一样粗。"""
    page = open_page(browser, server, ipad=True)
    end = write(page, [SMALL] * 100)
    wait_strokes(page, 1)
    web = statistics.median(thickness(page, 200, end - 60))
    page.evaluate("(info) => whiteboardShell.hello(info)", {"shellVersion": "1.3.0", "bridge": 1, "active": True})
    for i in range(100):
        phase = "down" if i == 0 else "up" if i == 99 else "move"
        sample = {"id": 1, "ph": phase, "k": "real", "t": 50 + i / 240, "x": 150 + 4 * i, "y": 600, "az": 0, "est": []}
        sample |= {"f": 0 if phase == "up" else FULL * 4.2, "fmax": 4.2, "alt": 1.4835, "ui": None}
        page.evaluate("(batch) => whiteboardShell.receive(batch)", {"bridge": 1, "samples": [sample], "updates": []})
    wait_strokes(page, 2)
    shell = statistics.median(thickness(page, 200, end - 60, y=600))
    assert web == pytest.approx(shell, rel=0.1), (web, shell)


@pytest.mark.webkit
def test_pressing_hard_once_does_not_thin_the_next_strokes(browser, server):
    """iPad 上的网页写着写着用力按了几下、甚至整笔都很重，后面的字还和前面一样粗。"""
    page = open_page(browser, server, ipad=True)
    hard = [0.6 if 40 <= i < 50 else SMALL for i in range(100)]
    widths = []
    for i, forces in enumerate(([SMALL] * 100, hard, [SMALL] * 100, [0.6] * 100, [SMALL] * 100)):
        end = write(page, forces, y=250 + 90 * i)
        wait_strokes(page, i + 1)
        widths.append(statistics.median(thickness(page, 350 if forces is hard else 200, end - 60, y=250 + 90 * i)))
    assert widths[2] == pytest.approx(widths[0], rel=0.03)
    assert widths[4] == pytest.approx(widths[0], rel=0.03)


@pytest.mark.webkit
def test_a_stroke_ends_in_a_point_after_the_pen_lifts(browser, server):
    """写着的时候笔尖下面是实际的粗细，抬笔才收尖；别的地方抬笔前后一样。"""
    page = open_page(browser, server)
    forces = [FULL] * 100
    end = write(page, forces, stay=True)
    writing = thickness(page, 100, end + 30)
    page.evaluate("(p) => __t.fire('pointerup', p[0], p[1], { pointerId: 9, pressure: 0 })", [end, Y])
    wait_strokes(page, 1)
    done = thickness(page, 100, end + 30)

    middle = statistics.median(done)
    at = lambda x: int(2 * (x - 100))  # noqa: E731
    near_end = statistics.mean(writing[at(end - 12) : at(end - 6)])
    assert near_end == pytest.approx(statistics.median(writing[at(300) : at(400)]), rel=0.05)
    assert 0.66 * middle < statistics.mean(done[at(end - 5) : at(end - 1)]) < 0.8 * middle  # 收笔细，但头是钝的
    assert statistics.mean(done[at(154) : at(157)]) < 0.92 * middle  # 起笔也细一点
    kept = at(end - 45)
    assert max(abs(a - b) for a, b in zip(writing[:kept], done[:kept])) < 0.3


@pytest.mark.webkit
def test_a_stroke_that_fades_does_not_end_in_a_thorn(browser, server):
    """抬笔时手本来就越来越轻：收尖不能和它乘在一起，两头剩下半个多笔宽，像 PencilKit 那样是钝的。"""
    page = open_page(browser, server)
    fade = [0.02 + (FULL - 0.02) * i / 15 for i in range(15)]
    end = write(page, [*fade, *[FULL] * 70, *reversed(fade)])
    wait_strokes(page, 1)
    done = thickness(page, 140, end + 10)
    middle = statistics.median(done)
    for name, ink in (("起笔", done[24:32]), ("收笔", done[-28:-20])):
        assert 0.55 * middle < statistics.mean(ink) < 0.8 * middle, (name, statistics.mean(ink), middle)


@pytest.mark.webkit
def test_the_other_screen_sees_the_point_only_after_the_lift(browser, server):
    """对端看着的那一笔也一样：写着的时候不收尖。"""
    page = open_page(browser, server)
    other = open_page(browser, server)
    end = write(page, [FULL] * 100, stay=True)
    other.wait_for_function("() => __t.othersWriting() > 95")
    writing = thickness(other, 300, end)
    assert statistics.mean(writing[-24:-12]) == pytest.approx(statistics.median(writing), rel=0.05)
    page.evaluate("(p) => __t.fire('pointerup', p[0], p[1], { pointerId: 9, pressure: 0 })", [end, Y])
    wait_strokes(other, 1)
    done = thickness(other, 300, end)
    assert statistics.mean(done[-10:-2]) < 0.8 * statistics.median(done)


@pytest.mark.webkit
def test_a_dot_is_as_big_as_the_pen(browser, server):
    """点一个点（句号、i 上的点）：不因为收尖变小。"""
    page = open_page(browser, server)
    page.evaluate(WRITE, [[[400, Y, 0.1], [400, Y, 0.35], [401, Y, 0.3], [401, Y, 0]], False])
    wait_strokes(page, 1)
    dot = max(thickness(page, 370, 430))
    end = write(page, [FULL] * 100, y=600)
    wait_strokes(page, 2)
    assert dot > 0.8 * statistics.median(thickness(page, 200, end - 60, y=600))


@pytest.mark.webkit
def test_a_light_full_stop_does_not_shrink(browser, server):
    """真写的句号会带着笔走出一点点，下笔也轻：同样不能比字细一圈，两头也不收成尖。"""
    page = open_page(browser, server)
    page.evaluate(WRITE, [[[400 + 2 * i, Y, 0.12] for i in range(8)], False])
    wait_strokes(page, 1)
    dot = thickness(page, 370, 445)
    end = write(page, [FULL] * 100, y=600)
    wait_strokes(page, 2)
    line = statistics.median(thickness(page, 200, end - 60, y=600))
    assert max(dot) > 0.85 * line, (max(dot), line)
    # 有墨的宽度：走过的 14 像素，加上两头各半个点
    assert sum(width > 0.5 for width in dot) / 2 > 14 + 0.75 * line, (dot, line)


@pytest.mark.webkit
def test_a_gap_rubbed_into_a_stroke_is_not_a_point(browser, server):
    """像素橡皮擦断的地方不是收笔：断口两边和别处一样粗。"""
    page = open_page(browser, server)
    end = write(page, [FULL] * 160)
    wait_strokes(page, 1)
    whole = statistics.median(thickness(page, 200, end - 60))
    pick_pixel_eraser(page)
    page.mouse.move(450, Y - 60)
    page.mouse.down()
    page.mouse.move(450, Y + 60, steps=12)
    page.mouse.up()
    page.mouse.move(900, 650)
    page.wait_for_function("() => __t.strokes().some((s) => s.m.length > 0)")
    widths = thickness(page, 300, 600)
    gap = [i for i, width in enumerate(widths) if width < 0.5]
    assert len(gap) > 8
    # 橡皮是圆的，断口边上那几个像素被它啃成弧形；再往外一点就该是整个粗细
    left, right = widths[gap[0] - 40 : gap[0] - 24], widths[gap[-1] + 24 : gap[-1] + 40]
    assert min(left + right) > 0.93 * whole


@pytest.mark.webkit
def test_rubbing_out_one_end_of_a_short_stroke_leaves_the_other_end(browser, server):
    """很短的一笔两头几乎不收尖。擦断以后点掉一截，剩下那一截的头还是那么粗，不能忽然变尖。"""
    page = open_page(browser, server)
    page.evaluate("() => __t.zoomTo(3)")
    # 1.4 倍线宽长：横着 54 像素
    end = write(page, [FULL] * 28, x0=400, step=2)
    wait_strokes(page, 1)
    before = thickness(page, end - 6, end + 14)
    pick_pixel_eraser(page)
    page.mouse.move(412, Y - 60)
    page.mouse.down()
    page.mouse.move(412, Y + 60, steps=12)
    page.mouse.up()
    page.wait_for_function("() => __t.strokes().some((s) => s.m.length > 0)")
    page.click("#props .seg button:nth-child(1)")
    page.mouse.click(390, Y)
    page.wait_for_function("() => __t.strokes().every((s) => !s.m.length && s.cut)")
    page.mouse.move(900, 650)
    after = thickness(page, end - 6, end + 14)
    assert sum(before) > 100 and max(abs(a - b) for a, b in zip(before, after)) < 2.5, (before, after)
