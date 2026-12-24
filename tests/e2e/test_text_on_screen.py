"""文字框的操作在屏幕上的样子（docs/backlog/029-test-audit-1218.md 第 7 项里和文字有关的）。

左右两边的把手、⌘+ ⌘−、右键的剪切和拷贝、格式条贴着屏幕顶边时翻到下面、橡皮不擦文字：
这些原来没有测试，或者只看过数据。
"""

from __future__ import annotations

import pytest
from PIL import ImageChops

from e2e.screen import carry, close, ink, ink_box, is_letter, settle, shot
from e2e.support import finger_drag, finger_hold, gone, menu_pick, open_pages, pick_pixel_eraser, wait_strokes
from e2e.test_text import BAR, EDITOR, SELECTION, box_on_screen, drag, texts, type_at, typed_box, wait_text

LONG = "物体的加速度与所受合力成正比，与质量成反比，方向与合力相同"
WIDE = (120, 130, 1080, 640)  # 工具栏和选项条下面、文字够得着的地方


def rows(page, box):
    """``box`` 里有几行字：一行一行地数墨迹断开的地方。

    灰的也算墨迹：细的横笔画落在两行像素之间，画出来是浅灰，只认黑的会把一个「字」数成两行。"""
    image = shot(page, box)
    dark = []
    data = image.tobytes()
    for y in range(image.height):
        row = data[y * image.width * 3 : (y + 1) * image.width * 3]
        dark.append(any(is_letter(*row[i : i + 3]) for i in range(0, len(row), 3)))
    lines = []
    for y, has in enumerate(dark):
        if has and (not lines or y - lines[-1][1] > 4):
            lines.append([y, y])
        elif has:
            lines[-1][1] = y
    return len(lines)


def looks_same(a, b):
    """两张图看不出区别：擦痕边上的抗锯齿可以差一点点。"""
    return max(high for _low, high in ImageChops.difference(a, b).getextrema()) <= 24


def wait_width(page, test):
    """等另一台设备上的文字框宽度满足 ``test``（JS 表达式，``w`` 是世界坐标的宽度）。"""
    page.wait_for_function(
        f"() => {{ const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); const w = s.p[3] - s.p[0]; return {test}; }}"
    )


@pytest.mark.parametrize("side", ["左", "右"])
def test_dragging_a_side_changes_the_width_and_rewraps_the_text(browser, server, side):
    """拖左边或右边：对面那条边不动，字号不变，字按新的宽度重新换行，两块屏幕都看得到。"""
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other, LONG, start=(420, 200), end=(720, 300))
    before = box_on_screen(mac)
    k = mac.evaluate("() => whiteboard.viewport.scale")
    fs = texts(mac)[0]["fs"]
    first = rows(mac, WIDE)
    assert first >= 2
    x0, y0, x1, y1 = before
    middle = (y0 + y1) / 2
    grab, step, still = ((x0, middle), -250, 2) if side == "左" else ((x1, middle), 250, 0)
    drag(mac, grab, (grab[0] + step, middle))
    wait_width(other, f"w > {(x1 - x0 + 240) / k}")
    after = box_on_screen(mac)
    assert abs(after[still] - before[still]) <= 1, "对面那条边动了"
    assert abs((after[2] - after[0]) - (x1 - x0) - 250) <= 2
    assert texts(other)[0]["fs"] == fs
    assert rows(mac, WIDE) < first and rows(other, carry(mac, other, WIDE)) < first  # 宽了，行数少了
    line = ink_box(mac, WIDE)
    assert after[0] - 1 <= line[0] and line[2] <= after[2] + 1  # 字都在框里
    # 再拖窄：行数变多，字还是不出框
    grab = (after[0] if side == "左" else after[2], (after[1] + after[3]) / 2)
    drag(mac, grab, (grab[0] - step * 1.6, grab[1]))
    wait_width(other, f"w < {(x1 - x0) / k}")
    narrow = box_on_screen(mac)
    assert abs(narrow[still] - before[still]) <= 1
    assert rows(mac, WIDE) > first and rows(other, carry(mac, other, WIDE)) > first
    line = ink_box(mac, WIDE)
    assert narrow[0] - 1 <= line[0] and line[2] <= narrow[2] + 1
    mac.keyboard.press("Meta+z")
    mac.keyboard.press("Meta+z")
    wait_width(other, f"Math.abs(w - {(x1 - x0) / k}) < 1")
    mac.wait_for_function("() => whiteboard.state.strokes.length === 1")
    assert rows(mac, WIDE) == first


@pytest.mark.parametrize("editing", [False, True], ids=["选中时", "打字时"])
def test_command_plus_and_minus_change_the_size_on_both_screens(browser, server, editing):
    mac, other = open_pages(browser, server.port)
    mac.keyboard.press("t")
    if editing:
        mac.mouse.click(400, 300)
        mac.wait_for_selector(EDITOR, state="visible")
        mac.keyboard.type("加速度")
        wait_text(other, "加速度")
    else:
        type_at(mac, 400, 300, "加速度")
        mac.wait_for_selector(SELECTION, state="visible")
        wait_text(other, "加速度")
    there = carry(mac, other, WIDE)
    fs = texts(other)[0]["fs"]

    def height():
        x0, y0, x1, y1 = ink_box(other, there)
        return y1 - y0

    start = height()
    mac.bring_to_front()
    mac.keyboard.press("Meta+Equal")
    mac.keyboard.press("Meta+Equal")
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.4", arg=fs)
    bigger = texts(other)[0]["fs"]
    assert height() == pytest.approx(start * bigger / fs, rel=0.15)
    mac.bring_to_front()
    for _ in range(3):
        mac.keyboard.press("Meta+Minus")
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs < fs", arg=fs)
    smaller = texts(other)[0]["fs"]
    assert height() == pytest.approx(start * smaller / fs, rel=0.2)
    if editing:
        assert mac.is_visible(EDITOR)  # 改字号不打断打字
        mac.bring_to_front()
        mac.keyboard.type("a")
        wait_text(other, "加速度a")


@pytest.mark.parametrize("label", ["剪切", "拷贝"])
def test_right_click_cut_or_copy_text_and_paste_it(browser, server, label):
    """拿着钢笔右键文字。「剪切」：两块屏幕上都没了；「拷贝」：原来的不动。之后 ⌘V 都在指针处贴出一样的字。

    两种分开测：剪贴板里要是还留着上一次拷贝的字，剪切忘了拷贝也看不出来。"""
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    mac.keyboard.press("p")
    x0, y0, x1, y1 = box_on_screen(mac)
    here = (x0 - 10, y0 - 10, x1 + 10, y1 + 10)
    there = carry(mac, other, here)
    was, was_other = ink_box(mac, here), ink_box(other, there)

    mac.bring_to_front()
    mac.mouse.click(was[0] + 20, (was[1] + was[3]) / 2, button="right")
    menu_pick(mac, label)
    gone(mac, ".menu")
    left = 0 if label == "剪切" else 1
    wait_strokes(other, left)
    if label == "剪切":
        assert ink(mac, here) == 0 and ink(other, there) == 0
    else:
        assert close(ink_box(mac, here), was) and close(ink_box(other, there), was_other)

    mac.bring_to_front()
    mac.mouse.move(750, 540)
    mac.keyboard.press("Meta+v")
    wait_strokes(other, left + 1)
    low = (500, 450, 1000, 620)
    for page, box, size in ((mac, low, was), (other, carry(mac, other, low), was_other)):
        found = ink_box(page, box)
        assert found, "没有贴出来"
        assert abs((found[2] - found[0]) - (size[2] - size[0])) <= 3
        assert abs((found[3] - found[1]) - (size[3] - size[1])) <= 3


def test_the_format_bar_goes_below_a_box_at_the_top_of_the_screen(browser, server):
    """iPad：文字框贴着屏幕顶边时，上面放不下格式条，翻到框的下面，不盖住字，也不出屏幕。"""
    mac, pad = open_pages(browser, server.port)
    typed_box(mac, pad)
    mac.mouse.click(900, 650)
    mac.wait_for_selector(SELECTION, state="hidden")

    def select():
        x0, y0, x1, y1 = box_on_screen(pad)
        finger_hold(pad, (x0 + x1) / 2, (y0 + y1) / 2, 80)
        pad.wait_for_selector(BAR, state="visible")
        settle(pad)
        return box_on_screen(pad), pad.locator(BAR).bounding_box()

    box, bar = select()
    assert bar["y"] + bar["height"] <= box[1]  # 平时在上面
    finger_hold(pad, 900, 600, 80)
    pad.wait_for_selector(BAR, state="hidden")
    # 手指把白板往上推，让文字框贴着顶边
    finger_drag(pad, (900, 600), (900, 600 - (box[1] - 12)), steps=20, hold_ms=0)
    pad.wait_for_function("() => !whiteboard.input.momentum")
    x0, y0, x1, y1 = box_on_screen(pad)
    assert 0 <= y0 < 60
    box, bar = select()
    assert bar["y"] >= box[3], "格式条盖在字上"
    assert bar["y"] + bar["height"] <= pad.viewport_size["height"]


@pytest.mark.parametrize("mode", ["整笔", "像素"])
def test_the_eraser_takes_the_ink_and_leaves_the_text(browser, server, mode):
    """橡皮从字上面擦过去：盖在字上的笔迹没了，字还是原来的样子。"""
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    mac.mouse.click(900, 650)
    mac.wait_for_selector(SELECTION, state="hidden")
    x0, y0, x1, y1 = box_on_screen(mac)
    here = (round(x0) - 5, round(y0) - 5, round(x1) + 5, round(y1) + 5)
    there = carry(mac, other, here)
    mac.mouse.move(900, 650)
    clean, clean_other = shot(mac, here), shot(other, there)
    word = ink_box(mac, here)
    middle = (word[1] + word[3]) / 2
    mac.bring_to_front()
    mac.keyboard.press("p")
    drag(mac, (word[0] - 40, middle), (word[2] + 40, middle), steps=20)
    wait_strokes(other, 2)
    assert not looks_same(shot(mac, here), clean)
    if mode == "像素":
        pick_pixel_eraser(mac)
    else:
        mac.click('#toolbar button[aria-label="橡皮擦"]')
    # 橡皮沿着那一笔来回擦
    drag(mac, (word[0] - 60, middle), (word[2] + 60, middle), steps=40)
    if mode == "整笔":
        wait_strokes(other, 1)
    else:
        other.wait_for_function("() => whiteboard.state.strokes.some((s) => (s.m || []).length)")
    mac.keyboard.press("p")
    mac.mouse.move(900, 650)
    assert [t["x"] for t in texts(other)] == ["牛顿第二定律"]
    assert looks_same(shot(mac, here), clean)
    assert looks_same(shot(other, there), clean_other)
