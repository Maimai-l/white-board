"""手里是哪件工具、每支笔什么颜色多粗，全页只有一份（whiteboard/web/static/js/tools-state.js，033 的 C1）。

以前界面、笔具盘、手写板各记一份，换工具的地方只要漏通知一份，屏幕上显示的和写出来的就不一样。
这里每条都看两样：工具栏或笔具盘上亮着哪一件，写出来的是什么。
"""

from __future__ import annotations

import random

import pytest

from e2e.more import more_switch
from e2e.support import (
    draw,
    enable_pk_picker,
    finger_hold,
    open_mac,
    open_pages,
    open_touch,
    reload,
    wait_strokes,
)
from e2e.test_text import box_on_screen, typed_box

PICKER_TOOL = '#pk-host .pk-tool[aria-label="{}"]'
BAR_TOOL = '#toolbar button[aria-label="{}"]'
POP = "#pk-host .pk-pop[data-open]"
KEYS = {"钢笔": "p", "马克笔": "m", "荧光笔": "h", "橡皮擦": "e", "套索": "l", "文字": "t"}
INK = {"钢笔": "pen", "马克笔": "marker", "荧光笔": "highlighter"}

LIT = """() => [...document.querySelectorAll(
  '#pk-host .pk-tool[aria-pressed="true"], #toolbar:not(.hidden) [aria-pressed="true"], #toolbar [role="radio"][aria-checked="true"]'
)].map((b) => b.getAttribute('aria-label')).filter((name) => name !== '尺子')"""


def lit(page):
    """屏幕上亮着的工具。"""
    return page.evaluate(LIT)


def wait_lit(page, name):
    page.wait_for_function(f"(name) => {{ const on = ({LIT})(); return on.length === 1 && on[0] === name; }}", arg=name)


def ipad(browser, server):
    page = open_touch(browser, server.port, picker=True)
    enable_pk_picker(page)
    return page


def write(page, y=300):
    """写一笔，返回写出来的那一笔。"""
    before = page.evaluate("() => __t.strokeCount()")
    draw(page, [(300, y), (360, y + 20), (420, y)])
    wait_strokes(page, before + 1)
    return page.evaluate("() => __t.strokes().at(-1)")


# ------------------------------------------------------------ iPad，外接键盘


@pytest.mark.webkit
def test_a_key_changes_the_tool_on_the_picker_too(browser, server):
    """C1：按 E 换成橡皮，笔具盘还亮着钢笔；这时点钢笔，笔具盘以为没有变，手里一直是橡皮。"""
    page = ipad(browser, server)
    page.keyboard.press("e")
    wait_lit(page, "橡皮擦")
    page.click(PICKER_TOOL.format("钢笔"))
    wait_lit(page, "钢笔")
    assert page.locator(POP).count() == 0  # 是换工具，不是点手里那支打开粗细
    assert write(page)["tool"] == "pen"


def test_editing_a_text_from_its_menu_lights_the_text_tool(browser, server):
    """C1 的另一半：长按文字框选「编辑文字」，手里换成了文字，笔具盘还亮着钢笔，也点不回去。"""
    mac, page = open_pages(browser, server.port, picker=True)
    enable_pk_picker(page)
    typed_box(mac, page)
    mac.mouse.click(900, 650)
    x0, y0, x1, y1 = box_on_screen(page)
    finger_hold(page, (x0 + x1) / 2, (y0 + y1) / 2, 900)
    item = page.locator(".menu-layer:not(.leaving) .menu-item", has_text="编辑文字")
    item.click()
    if item.count():  # 松手后 0.4 秒内的第一下点击被长按那一段吞掉（033 的 C11），再点一次
        item.click()
    page.wait_for_selector("#ui .text-editor", state="visible")
    wait_lit(page, "文字")
    page.click(PICKER_TOOL.format("钢笔"))
    wait_lit(page, "钢笔")
    assert write(page, 500)["tool"] == "pen"


@pytest.mark.parametrize("panel", ["粗细", "颜色"])
def test_a_key_closes_the_panel_of_the_pen_put_down(browser, server, panel):
    """开着钢笔的粗细、颜色面板按 E：面板说的是钢笔，手里已经是橡皮。和点别的笔一样，面板关上。"""
    page = ipad(browser, server)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.click(PICKER_TOOL.format("钢笔") if panel == "粗细" else '#pk-host [aria-label="更多颜色"]')
    page.wait_for_selector(POP)
    page.keyboard.press("e")
    wait_lit(page, "橡皮擦")
    page.wait_for_selector(POP, state="detached")
    assert not errors


def test_a_key_leaves_more_open(browser, server):
    """「更多」和手里是哪支笔无关，换工具不关它。"""
    page = ipad(browser, server)
    more_switch(page, "形状识别")
    page.keyboard.press("e")
    wait_lit(page, "橡皮擦")
    assert page.locator(f"{POP} .more").count() == 1


def test_a_ruler_stays_while_keys_change_the_tool(browser, server):
    page = ipad(browser, server)
    ruler = page.locator('#pk-host button[aria-label="尺子"]')
    ruler.click()
    page.keyboard.press("m")
    wait_lit(page, "马克笔")
    assert ruler.get_attribute("aria-pressed") == "true"
    assert write(page, 650)["tool"] == "marker"


# ------------------------------------------------------------ 刷新后


def test_every_pen_keeps_its_colour_and_width_after_a_reload(browser, server):
    """笔具盘只拿回了手里那一支的颜色和粗细：别的几支刷新之后变回出厂的样子，选过的颜色就丢了。"""
    page = ipad(browser, server)
    page.click(PICKER_TOOL.format("马克笔"))
    page.click('#pk-host .pk-sw[data-color="#fc3142"]')
    page.click(PICKER_TOOL.format("马克笔"))
    page.click(f"{POP} .pk-tips button[data-size='4']")
    before = write(page)
    page.click(PICKER_TOOL.format("钢笔"))
    reload(page)
    enable_pk_picker(page)
    wait_lit(page, "钢笔")
    page.click(PICKER_TOOL.format("马克笔"))
    assert page.locator('#pk-host .pk-sw[data-color="#fc3142"]').get_attribute("aria-pressed") == "true"
    after = write(page, 400)
    assert (after["color"], after["w"]) == (before["color"], before["w"]) and before["color"] == "#fc3142"


def test_untouched_pens_look_as_they_always_did(browser, server):
    """没改过的几支照旧是笔具盘原来的颜色和粗细，不会因为收成一份就换了样子；旧版本存下的也一样。"""
    page = ipad(browser, server)

    def pens():
        found = {}
        for y, name in enumerate(INK):
            page.click(PICKER_TOOL.format(name))
            stroke = write(page, 200 + 80 * y)
            found[name] = (stroke["color"], stroke["w"])
        page.click(PICKER_TOOL.format("钢笔"))
        return found

    old = {
        "tool": "pen",
        "pen": {"color": "#1c1c1e", "widthIndex": 1},
        "marker": {"color": "#ff3b30", "widthIndex": 2},
        "highlighter": {"color": "#ffcc00", "widthIndex": 3},
        "eraser": {"color": "#1c1c1e", "widthIndex": 0},
        "eraserMode": "object",
    }
    first = pens()
    page.evaluate("(old) => localStorage.setItem('whiteboard.tool', JSON.stringify(old))", old)
    reload(page)
    enable_pk_picker(page)
    assert pens() == first
    assert {name: colour for name, (colour, _) in first.items()} == {
        "钢笔": "#1c1c1e",
        "马克笔": "#157efa",
        "荧光笔": "#fed031",
    }


def test_the_tool_in_hand_comes_back_after_a_reload(browser, server):
    page = ipad(browser, server)
    for name in ("文字", "套索", "橡皮擦", "荧光笔"):
        page.keyboard.press(KEYS[name])
        wait_lit(page, name)
        reload(page)
        enable_pk_picker(page)
        wait_lit(page, name)
    assert write(page)["tool"] == "highlighter"


# ------------------------------------------------------------ 普通工具栏


def test_a_key_does_not_change_the_pen_behind_its_palette(browser, server):
    """没有笔具盘的平板接着键盘：开着颜色面板按 E，手里换成了橡皮，面板里还是钢笔的颜色和粗细。
    现在面板开着时按键归它，关上以后才换工具。"""
    page = open_touch(browser, server.port)
    page.click('#toolbar button[title="颜色与粗细"]')
    page.wait_for_selector(".popover .swatches")
    page.keyboard.press("e")
    assert lit(page) == ["钢笔"] and page.locator(".popover:not(.leaving) .swatches").count() == 1
    page.keyboard.press("Escape")
    page.wait_for_selector(".popover", state="detached")
    page.keyboard.press("e")
    wait_lit(page, "橡皮擦")


# ------------------------------------------------------------ 随便怎么换


OPENERS = {"mac": lambda b, s: open_mac(b, s.port), "ipad": ipad, "tablet": lambda b, s: open_touch(b, s.port)}


@pytest.mark.parametrize("seed", [1, 2])
@pytest.mark.parametrize("kind", list(OPENERS))
def test_what_is_lit_is_what_writes(browser, server, kind, seed):
    """按键、点按钮、改颜色、刷新随便穿插着来：亮着的那一件就是写出来的那一件，每支笔的颜色各是各的。"""
    page = OPENERS[kind](browser, server)
    names = {**KEYS, "选择": "v"} if kind == "mac" else dict(KEYS)
    if kind == "mac":
        del names["套索"]
    button = PICKER_TOOL if kind == "ipad" else BAR_TOOL
    rng = random.Random(seed)
    now, colours, steps = "钢笔", {}, []
    swatches = {
        "ipad": ['#pk-host .pk-sw[data-color="#fc3142"]', '#pk-host .pk-sw[data-color="#53d669"]'],
        "mac": ['#props .swatch[aria-label="红色"]', '#props .swatch[aria-label="绿色"]'],
        "tablet": [],
    }[kind]
    for step in range(24):
        act = rng.choice(
            ["key", "key", "tap", "tap", "colour", "reload"] if swatches else ["key", "tap", "tap", "reload"]
        )
        if act == "colour" and now in INK:
            page.click(rng.choice(swatches))
            colours[now] = None  # 下一次写的时候记下来
        elif act == "reload" and step % 3 == 0:
            reload(page)
            if kind == "ipad":
                enable_pk_picker(page)
        elif act in ("key", "tap"):
            want = rng.choice([name for name in names if name != now])
            if act == "key":
                page.keyboard.press(names[want])
            else:
                page.click(button.format(want))
            now = want
        steps.append((act, now))
        try:
            wait_lit(page, now)
        except Exception as err:
            raise AssertionError(f"亮着 {lit(page)}，手里应该是 {now}：{steps}") from err
        if now in INK:
            stroke = write(page, 200 + 15 * step)
            assert stroke["tool"] == INK[now], steps
            if colours.get(now) is None:
                colours[now] = stroke["color"]
            assert stroke["color"] == colours[now], (steps, colours)
        else:
            assert page.evaluate("() => __t.tool()") == {"橡皮擦": "eraser", "文字": "text"}.get(now, "lasso"), steps
