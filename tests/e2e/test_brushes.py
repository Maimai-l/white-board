"""几支笔写出来的样子（docs/backlog/039-sharp-turns.md）：像用户一样写，看屏幕截图和导出的文件。

用户 2026-12-24：「尽量靠近苹果原生的笔触，目前荧光笔这些做的太糙了」。
"""

from __future__ import annotations

import math

import pytest

from e2e.screen import count, shot
from e2e.support import open_mac, wait_strokes
from e2e.test_export_matches_screen import stroke
from e2e.test_export_pens_on_screen import exported, on_screen, paper, pick, pressed_stroke

YELLOW = (255, 204, 0)  # 荧光笔默认的颜色


def near(a, b, off=14):
    return all(abs(x - y) <= off for x, y in zip(a, b))


def inked(image, x, y):
    return min(image.getpixel((round(x), round(y)))) < 128


def by_pen(mac, corners, step=3):
    """用「笔」指针沿折线写，力度不变。鼠标不行：输入层会给鼠标做平滑，转角在那里就被削圆了。"""
    points = [corners[0]]
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        n = round(math.dist((ax, ay), (bx, by)) / step)
        points += [(ax + (bx - ax) * i / n, ay + (by - ay) * i / n) for i in range(1, n + 1)]
    pressed_stroke(mac, points, [0.5] * len(points))


@pytest.fixture
def sheet(browser, server, tmp_path):
    return paper(browser, server, tmp_path)


def test_highlighting_never_fades_the_writing(sheet):
    """荧光笔涂在黑字上：正在涂的时候、抬笔以后、导出的 PNG 和 PDF 里，字都是黑的，纸是同一种黄。"""
    mac, at = sheet
    pick(mac, "钢笔", thickest=True)
    by_pen(mac, [at(300, 150), at(300, 350)])
    wait_strokes(mac, 1)
    black = on_screen(mac, at).getpixel((300, 180))
    assert max(black) < 60, black

    pick(mac, "荧光笔")
    mac.mouse.move(*at(150, 250))
    mac.mouse.down()
    mac.mouse.move(*at(480, 250), steps=30)
    mac.wait_for_function("() => __t.writing() && __t.liveStroke().shown > 1")
    writing = on_screen(mac, at)
    mac.mouse.up()
    wait_strokes(mac, 2)
    pick(mac, "钢笔")
    mac.mouse.move(*at(700, 560))
    seen = {"正在写": writing, "抬笔以后": on_screen(mac, at), "PNG": exported(mac, "PNG")}
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".export-card", state="detached")
    seen["PDF"] = exported(mac, "PDF")
    marked = seen["抬笔以后"].getpixel((220, 250))
    assert marked[2] < 130, f"太淡了：{marked}"
    for when, image in seen.items():
        assert max(image.getpixel((300, 250))) < 60, (when, image.getpixel((300, 250)))
        assert near(image.getpixel((220, 250)), marked), (when, image.getpixel((220, 250)), marked)


def test_writing_over_the_highlighter_keeps_its_color(sheet):
    """涂完荧光笔再写字：字盖在上面，屏幕、PNG、PDF 里都是笔本来的颜色。"""
    mac, at = sheet
    pick(mac, "荧光笔")
    stroke(mac, [at(150, 250), at(480, 250)])
    wait_strokes(mac, 1)
    pick(mac, "马克笔", thickest=True)
    mac.click('#props [role="radio"][aria-label="蓝色"]')
    by_pen(mac, [at(300, 150), at(300, 350)])
    wait_strokes(mac, 2)
    mac.mouse.move(*at(700, 560))
    seen = {"屏幕": on_screen(mac, at), "PNG": exported(mac, "PNG")}
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".export-card", state="detached")
    seen["PDF"] = exported(mac, "PDF")
    blue = seen["屏幕"].getpixel((300, 180))
    assert blue[2] > blue[0] + 100, blue
    for when, image in seen.items():
        assert near(image.getpixel((300, 250)), blue), (when, image.getpixel((300, 250)), blue)
        assert near(image.getpixel((300, 180)), blue), (when, image.getpixel((300, 180)), blue)


def test_the_highlighter_has_a_flat_upright_nib(sheet):
    """横着涂是一道粗条、两端是直的，竖着画是一条细线；往回再涂一遍颜色变深，但还是笔的颜色。"""
    mac, at = sheet
    pick(mac, "荧光笔")
    stroke(mac, [at(100, 150), at(400, 150)])
    stroke(mac, [at(600, 100), at(600, 400)])
    stroke(mac, [at(100, 300), at(400, 300), at(100, 306)])
    wait_strokes(mac, 3)
    pick(mac, "钢笔")
    mac.mouse.move(*at(700, 560))
    image = on_screen(mac, at)

    def colored(box):
        return count(image.crop(box), lambda r, g, b: b < 200)

    tall = colored((250, 100, 251, 200))
    thin = colored((550, 250, 650, 251))
    assert 3 < tall / thin < 5, (tall, thin)
    # 端头是直的：离端头两个像素的地方已经和中间差不多高（圆头只有几成）
    edge = next(x for x in range(60, 140) if colored((x, 150, x + 1, 151)))
    assert colored((edge + 2, 100, edge + 3, 200)) > 0.85 * tall

    once, twice = image.getpixel((250, 150)), image.getpixel((250, 303))
    assert twice[2] < once[2] - 15, (once, twice)
    assert near(twice, YELLOW, 20), twice


def test_highlighting_on_dark_paper(browser, server):
    """嵌入白板的应用可以用深色纸：荧光笔要看得见，白字照样是白的，正在涂的时候和抬笔以后一样。"""
    mac = open_mac(browser, server.port)
    mac.evaluate("() => __t.setPaper('#1c1c1e')")
    pick(mac, "荧光笔")
    mac.mouse.move(400, 400)
    mac.mouse.down()
    mac.mouse.move(700, 400, steps=30)
    mac.wait_for_function("() => __t.writing() && __t.liveStroke().shown > 1")
    writing = shot(mac).getpixel((500, 400))
    mac.mouse.up()
    wait_strokes(mac, 1)
    pick(mac, "钢笔")
    mac.mouse.move(600, 650)
    after = shot(mac).getpixel((500, 400))
    assert after[0] > 180 and after[1] > 140, after
    assert near(writing, after), (writing, after)


def test_highlighting_a_white_page_on_dark_paper(sheet):
    """深色纸的白板上放着一份白底的文件：涂在文件上，要和浅色纸一样看得见，不能照深色纸的混法变没了。"""
    mac, at = sheet
    mac.evaluate("() => __t.setPaper('#1c1c1e')")
    pick(mac, "荧光笔")
    stroke(mac, [at(150, 250), at(480, 250)])
    wait_strokes(mac, 1)
    pick(mac, "钢笔")
    mac.mouse.move(*at(700, 560))
    image = on_screen(mac, at)
    page, marked = image.getpixel((220, 150)), image.getpixel((220, 250))
    assert min(page) > 235, page  # 文件本身还是白的
    assert marked[0] > 200 and marked[2] < 130, f"涂的看不见：{marked}"


def away(x, y, corners):
    """离折线多远。"""
    best = math.inf
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.dist((x, y), (ax + dx * t, ay + dy * t)))
    return best


@pytest.mark.parametrize("name", ["钢笔", "马克笔"])
def test_sharp_turns_leave_no_bump(sheet, name):
    """写尖角、往回折：转折处不凸出来，也不缺一块（旁边就显得有个疙瘩）。

    路径是平滑过的，尖端会磨圆一点，所以允许少掉笔尖半径的两成；1.3.2 少到四成。
    """
    mac, at = sheet
    pick(mac, name, thickest=True)
    corners = [(80, 330), (150, 200), (220, 340), (290, 210), (560, 220), (380, 280), (560, 350)]
    by_pen(mac, [at(*corner) for corner in corners], step=2)
    wait_strokes(mac, 1)
    mac.mouse.move(*at(700, 560))
    image = on_screen(mac, at)
    top = next(y for y in range(150, 230) if inked(image, 400, y))
    radius = away(400, top, corners)
    assert radius >= 4, radius
    slack = 1.5  # 屏幕像素本身的误差
    missing, extra = [], []
    for y in range(150, 400):
        for x in range(40, 610):
            d = away(x, y, corners)
            if d < 0.8 * radius - slack and not inked(image, x, y):
                missing.append((x, y))
            if d > radius + slack and inked(image, x, y):
                extra.append((x, y))
    assert len(missing) + len(extra) <= 3, (radius, len(missing), len(extra), missing[:8], extra[:8])


def test_lifting_the_pen_keeps_the_width(sheet):
    """抬笔时力度一路掉下去，笔慢下来、往回勾一点：末尾和前面差不多粗，是个完整的圆头，没有白缝。

    用户 2026-12-29：「你摁下去就不要再把宽度收回，你只要离开屏幕肯定会有一个慢慢力度降低的过程」。
    """
    mac, at = sheet
    pick(mac, "钢笔", thickest=True)
    points = [(120 + 3 * i, 250) for i in range(81)]
    forces = [0.5] * len(points)
    # 力度掉下去时笔还在慢慢走：12 个像素，最后往回、往上勾一点。力度要一直掉到接近零：
    # 压感 0.08 画出来还有九成粗，停在那里看不出毛病
    for i in range(1, 17):
        points.append((360 + 0.75 * i, 250))
        forces.append(0.5 * 0.6**i)
    points += [(371.3, 249.3), (370.6, 248.6), (369.9, 247.9)]
    forces += [0.001] * 3
    pressed_stroke(mac, [at(*point) for point in points], forces)
    wait_strokes(mac, 1)
    pick(mac, "荧光笔")
    mac.mouse.move(*at(700, 560))
    seen = {"屏幕": on_screen(mac, at), "PNG": exported(mac, "PNG")}
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".export-card", state="detached")
    seen["PDF"] = exported(mac, "PDF")
    for where, image in seen.items():
        middle = [y for y in range(200, 300) if inked(image, 240, y)]
        radius = len(middle) / 2
        assert radius >= 4, (where, radius)
        for x in range(240, 359):
            column = [y for y in range(200, 300) if inked(image, x, y)]
            assert len(column) >= len(middle) - 1, f"{where}：{x} 处细了，{len(column)} / {len(middle)}"
        end = [y for y in range(200, 300) if inked(image, 370, y)]
        assert len(end) >= 0.8 * len(middle), f"{where}：收笔处细了，{len(end)} / {len(middle)}"
        missing = [
            (x, y)
            for x in range(355, 385)
            for y in range(235, 265)
            if math.dist((x, y), (371, 250)) < 0.7 * radius and not inked(image, x, y)
        ]
        assert not missing, (where, radius, missing[:8])
