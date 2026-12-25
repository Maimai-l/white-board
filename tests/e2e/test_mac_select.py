"""Mac 的选择工具和文字选项（docs/backlog/025-mac-ui-excalidraw.md 第 2 步）。

选择工具：指着的东西描一圈边，点一下选中笔迹或文字，按住直接拖，拖角放大缩小，选项条上有已选几项、
复制、删除。文字的字号、粗体、颜色也在选项条上，打字时只有光标、没有框。
全是黑盒：像用户一样点、拖、按键，看屏幕上画的东西和另一台设备上同步过去的结果。
"""

from __future__ import annotations

import io

from PIL import Image, ImageChops

import pytest

from e2e.support import open_mac, open_pages, pick_pixel_eraser, wait_strokes

TOOL = '#toolbar [role="radio"][aria-label="{}"]'
STRIP = "#props"
OUTLINE = "#ui .selection-box"
DOTS = "#ui .selection-dot"
FRAME = "#ui .text-selection"
FRAME_DOTS = "#ui .text-selection .text-handle:visible"
EDITOR = "#ui .text-editor"
HOVER = "#ui .hover-ring"
MENU_LABELS = ".menu-layer:not(.leaving) .menu-item .menu-label"
MENU_ITEM = '.menu-layer:not(.leaving) .menu-item:has(.menu-label:text-is("{}"))'

# 两笔手写，隔得开；中间和下面都是空白
FIRST = [(300, 300), (400, 330)]
SECOND = [(300, 450), (400, 480)]
# 两笔各自的正中，落在墨迹上
ON_FIRST = (350, 315)
ON_SECOND = (350, 465)
STROKES = "() => whiteboard.state.strokes.map((s) => ({ id: s.id, tool: s.tool, p: s.p, w: s.w, fs: s.fs, x: s.x, color: s.color, b: s.b || null, br: s.br || null }))"


def mouse_path(page, points, steps=4):
    page.mouse.move(*points[0])
    page.mouse.down()
    for point in points[1:]:
        page.mouse.move(*point, steps=steps)
    page.mouse.up()


def strokes(page):
    return page.evaluate(STROKES)


def text_of(page):
    return next((s for s in strokes(page) if s["tool"] == "text"), None)


def scale(page):
    return page.evaluate("() => whiteboard.viewport.scale")


def text_box(page):
    """文字框在屏幕上的 [x0, y0, x1, y1]。"""
    return page.evaluate(
        "() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); const b = whiteboard.strokeBBox(s); "
        "const [a, c] = [whiteboard.viewport.toScreen(b.x0, b.y0), whiteboard.viewport.toScreen(b.x1, b.y1)]; "
        "const r = document.getElementById('stage').getBoundingClientRect(); return [a[0] + r.left, a[1] + r.top, c[0] + r.left, c[1] + r.top]; }"
    )


def middle(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def two_strokes(browser, server):
    """Mac 上写两笔，选「选择」；另开一台设备看同步。"""
    mac, other = open_pages(browser, server.port)
    mouse_path(mac, FIRST)
    mouse_path(mac, SECOND)
    wait_strokes(other, 2)
    mac.click(TOOL.format("选择"))
    return mac, other


def with_text(browser, server, text="牛顿第二定律", at=(700, 300)):
    """Mac 上点一下打一段字，换到「选择」，什么都没选中。"""
    mac, other = open_pages(browser, server.port)
    mac.click(TOOL.format("文字"))
    mac.mouse.click(*at)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type(text)
    mac.keyboard.press("Escape")
    other.wait_for_function("(want) => whiteboard.state.strokes.some((s) => s.x === want)", arg=text)
    mac.click(TOOL.format("选择"))
    mac.keyboard.press("Escape")
    mac.wait_for_selector(FRAME, state="hidden")
    return mac, other


def note(page):
    return page.locator(f"{STRIP} .strip-note").inner_text()


def screen(page, clip):
    x0, y0, x1, y1 = clip
    data = page.screenshot(clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}, animations="disabled")
    return Image.open(io.BytesIO(data)).convert("RGB")


# ------------------------------------------------------------------- 点选、悬停


@pytest.mark.webkit
def test_a_click_selects_one_stroke_and_a_click_on_paper_lets_go(browser, server):
    mac, _ = two_strokes(browser, server)
    assert mac.is_hidden(STRIP)
    mac.mouse.click(*ON_FIRST)
    mac.wait_for_selector(OUTLINE, state="visible")
    assert mac.locator(DOTS).count() == 4
    outline = mac.locator(OUTLINE).bounding_box()
    # 只圈住点到的那一笔，不含下面那一笔
    assert outline["y"] < 300 and 330 < outline["y"] + outline["height"] < 440
    assert note(mac) == "已选 1 项"
    mac.mouse.click(800, 600)
    mac.wait_for_selector(OUTLINE, state="detached")
    assert mac.is_hidden(STRIP)


@pytest.mark.webkit
def test_pointing_at_ink_or_text_outlines_it(browser, server):
    mac, _ = with_text(browser, server)
    mac.click(TOOL.format("钢笔"))
    mouse_path(mac, FIRST)
    mac.click(TOOL.format("选择"))
    clip = (280, 280, 420, 360)
    mac.mouse.move(800, 600)
    before = screen(mac, clip)
    mac.mouse.move(*ON_FIRST)
    mac.wait_for_selector(HOVER, state="visible")
    ring = mac.locator(HOVER).bounding_box()
    assert ring["x"] <= 302 and ring["x"] + ring["width"] >= 398, ring
    assert ImageChops.difference(before, screen(mac, clip)).getbbox(), "描边没有画出来"
    # 挪开就没了
    mac.mouse.move(800, 600)
    mac.wait_for_selector(HOVER, state="hidden")
    assert not ImageChops.difference(before, screen(mac, clip)).getbbox()
    # 文字描的是它的框
    x0, y0, x1, y1 = text_box(mac)
    mac.mouse.move(*middle((x0, y0, x1, y1)))
    mac.wait_for_selector(HOVER, state="visible")
    ring = mac.locator(HOVER).bounding_box()
    assert abs(ring["x"] - x0) < 4 and abs(ring["x"] + ring["width"] - x1) < 4
    # 选中之后不再描边；拿着笔也不描
    mac.mouse.click(*middle((x0, y0, x1, y1)))
    mac.wait_for_selector(HOVER, state="hidden")
    mac.click(TOOL.format("钢笔"))
    mac.mouse.move(*ON_FIRST)
    assert mac.is_hidden(HOVER)


def test_a_rubbed_out_part_of_a_stroke_cannot_be_clicked(browser, server):
    mac = open_mac(browser, server.port)
    mouse_path(mac, [(300, 390), (700, 410)], steps=20)
    pick_pixel_eraser(mac)
    mouse_path(mac, [(500, 380), (500, 420)], steps=8)
    mac.click(TOOL.format("选择"))
    mac.mouse.move(500, 400)
    assert mac.is_hidden(HOVER)
    mac.mouse.move(350, 392)
    mac.wait_for_selector(HOVER, state="visible")


def test_a_stroke_can_be_dragged_without_selecting_it_first(browser, server):
    mac, other = two_strokes(browser, server)
    before = strokes(other)
    mouse_path(mac, [ON_FIRST, (470, 355)], steps=8)
    k = 1 / scale(mac)
    other.wait_for_function(
        "([id, want]) => Math.abs(whiteboard.state.byId.get(id).p[0] - want) < 1",
        arg=[before[0]["id"], before[0]["p"][0] + 120 * k],
    )
    assert strokes(other)[1]["p"][0] == before[1]["p"][0]
    assert note(mac) == "已选 1 项"
    mac.keyboard.press("Meta+z")
    other.wait_for_function(
        "([id, want]) => Math.abs(whiteboard.state.byId.get(id).p[0] - want) < 1",
        arg=[before[0]["id"], before[0]["p"][0]],
    )


def test_shift_click_adds_and_takes_away(browser, server):
    mac, _ = two_strokes(browser, server)
    mac.mouse.click(*ON_FIRST)
    mac.keyboard.down("Shift")
    mac.mouse.click(*ON_SECOND)
    assert note(mac) == "已选 2 项"
    mac.mouse.click(*ON_FIRST)
    assert note(mac) == "已选 1 项"
    # 点空白处也不丢掉已经选中的
    mac.mouse.click(800, 600)
    mac.keyboard.up("Shift")
    assert note(mac) == "已选 1 项"
    outline = mac.locator(OUTLINE).bounding_box()
    assert outline["y"] > 400


@pytest.mark.webkit
def test_dragging_inside_a_group_moves_it_all_and_a_click_picks_one(browser, server):
    mac, other = two_strokes(browser, server)
    mouse_path(mac, [(240, 240), (480, 240), (480, 560), (240, 560), (240, 240)], steps=8)
    assert note(mac) == "已选 2 项"
    before = strokes(other)
    mouse_path(mac, [ON_FIRST, (450, 315)], steps=8)
    k = 1 / scale(mac)
    for stroke in before:
        other.wait_for_function(
            "([id, want]) => Math.abs(whiteboard.state.byId.get(id).p[0] - want) < 1",
            arg=[stroke["id"], stroke["p"][0] + 100 * k],
        )
    assert note(mac) == "已选 2 项"
    mac.mouse.click(450, 315)
    assert note(mac) == "已选 1 项"


# ------------------------------------------------------------------- 选项条：复制、删除


@pytest.mark.webkit
def test_the_strip_copies_and_deletes_the_selection(browser, server):
    mac, other = two_strokes(browser, server)
    mouse_path(mac, [(240, 240), (480, 240), (480, 560), (240, 560), (240, 240)], steps=8)
    strip = mac.locator(STRIP)
    tools = mac.locator("#toolbar").bounding_box()
    box = strip.bounding_box()
    assert box["y"] >= tools["y"] + tools["height"]
    assert abs(box["x"] + box["width"] / 2 - tools["x"] - tools["width"] / 2) <= 1
    strip.locator('button[aria-label="复制"]').click()
    wait_strokes(other, 4)
    assert note(mac) == "已选 2 项"  # 选中的换成新的那一份
    strip.locator('button[aria-label="删除"]').click()
    wait_strokes(other, 2)
    assert mac.is_hidden(STRIP) and mac.locator(OUTLINE).count() == 0
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 4)
    # 悬停提示写着快捷键
    mac.mouse.click(*ON_FIRST)
    mac.hover(f'{STRIP} button[aria-label="删除"]')
    tip = mac.locator(".tipbox")
    tip.wait_for(state="visible")
    assert tip.locator("kbd").inner_text() == "⌫"


def test_the_count_follows_when_another_device_erases_some(browser, server):
    mac, other = two_strokes(browser, server)
    mouse_path(mac, [(240, 240), (480, 240), (480, 560), (240, 560), (240, 240)], steps=8)
    assert note(mac) == "已选 2 项"
    other.evaluate("() => whiteboard.deleteStrokes([whiteboard.state.strokes[0].id])")
    mac.wait_for_function("() => document.querySelector('#props .strip-note').textContent === '已选 1 项'")


@pytest.mark.webkit
def test_a_right_click_selects_what_is_under_the_pointer(browser, server):
    mac, other = two_strokes(browser, server)
    mac.mouse.click(*ON_FIRST, button="right")
    assert mac.locator(MENU_LABELS).all_inner_texts() == ["剪切", "拷贝", "复制", "锁定", "删除"]
    assert note(mac) == "已选 1 项"
    mac.click(MENU_ITEM.format("删除"))
    wait_strokes(other, 1)
    # 没碰着东西就放开选区，也没有菜单可出
    mac.mouse.click(*ON_SECOND)
    assert note(mac) == "已选 1 项"
    mac.mouse.click(900, 650, button="right")
    mac.wait_for_selector(OUTLINE, state="detached")


# ------------------------------------------------------------------- 文字


def test_a_click_on_text_shows_a_frame_and_puts_its_options_in_the_strip(browser, server):
    mac, other = with_text(browser, server)
    mac.mouse.click(*middle(text_box(mac)))
    mac.wait_for_selector(FRAME, state="visible")
    assert mac.locator(FRAME_DOTS).count() == 4
    assert mac.locator(OUTLINE).count() == 0
    assert mac.is_hidden(EDITOR)
    # 字号、粗体、颜色、删除都在工具下面的选项条上，框边上没有浮着的格式条
    strip = mac.locator(STRIP)
    assert strip.locator('button[aria-label^="字号"]').inner_text().strip() == str(round(text_of(mac)["fs"]))
    assert strip.locator('[role="radiogroup"][aria-label="颜色"] [role="radio"]').count() == 6
    assert mac.locator(".text-format:visible").count() == 0
    strip.locator('[role="radio"][aria-label="红色"]').click()
    other.wait_for_function("() => whiteboard.state.strokes[0].color === '#ff3b30'")
    assert strip.locator('[role="radio"][aria-label="红色"]').get_attribute("aria-checked") == "true"
    strip.locator('button[aria-label="粗体"]').click()
    other.wait_for_function("() => JSON.stringify(whiteboard.state.strokes[0].b) === '[0,6]'")
    assert strip.locator('button[aria-label="粗体"]').get_attribute("aria-pressed") == "true"
    # 手里还是选择工具
    assert mac.locator(TOOL.format("选择")).get_attribute("aria-checked") == "true"
    strip.locator('button[aria-label="删除"]').click()
    wait_strokes(other, 0)
    assert mac.is_hidden(STRIP)


def test_the_size_menu_shows_four_sizes_and_the_shortcuts(browser, server):
    mac, other = with_text(browser, server)
    mac.mouse.click(*middle(text_box(mac)))
    fs = text_of(mac)["fs"]
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    menu = mac.locator('[role="menu"][aria-label="字号"]')
    menu.wait_for()
    rows = menu.locator('[role="menuitemradio"]')
    assert rows.count() == 4
    heights = [rows.nth(i).locator(".size-sample").bounding_box()["height"] for i in range(4)]
    assert heights == sorted(heights) and heights[3] > heights[0] * 2  # 每一档用自己的大小写着
    assert [rows.nth(i).get_attribute("aria-checked") for i in range(4)].count("true") == 1
    assert menu.locator('[role="menuitem"]').all_inner_texts() == ["放大\n⌘+", "缩小\n⌘−"]
    rows.nth(2).click()
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.4", arg=fs)
    menu.wait_for(state="detached")
    assert mac.is_visible(FRAME)


def test_dragging_a_corner_of_the_text_scales_the_letters(browser, server):
    mac, other = with_text(browser, server)
    x0, y0, x1, y1 = text_box(mac)
    mac.mouse.click(*middle((x0, y0, x1, y1)))
    before = text_of(other)
    w, h = x1 - x0, y1 - y0
    mouse_path(mac, [(x1, y1), (x1 + w, y1 + h)], steps=8)
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.8", arg=before["fs"])
    after = text_of(other)
    # 对角不动，框和字一起变成两倍
    assert abs(after["p"][0] - before["p"][0]) < 1 and abs(after["p"][1] - before["p"][1]) < 1
    assert abs(after["fs"] / before["fs"] - 2) < 0.1
    assert abs((after["p"][3] - after["p"][0]) / (before["p"][3] - before["p"][0]) - 2) < 0.1
    mac.keyboard.press("Meta+z")
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs === fs", arg=before["fs"])


@pytest.mark.webkit
def test_text_the_pixel_eraser_passed_over_leaves_no_hole_in_ink_moved_under_it(browser, server):
    """像素橡皮划过一个文字框（字擦不掉），再把先写的笔迹挪到字下面：笔迹不能被挖掉一道。"""

    def red(y):
        image = screen(mac, (420, round(y) - 30, 780, round(y) + 30))
        return sum(1 for r, g, b in image.getdata() if r > 180 and g < 110 and b < 110)

    mac, other = open_pages(browser, server.port)
    mac.click(TOOL.format("马克笔"))
    mac.click('#props [role="radio"][aria-label="红色"]')
    mouse_path(mac, [(420, 590), (780, 590)], steps=20)
    mac.click(TOOL.format("文字"))
    mac.mouse.click(520, 250)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("i    i    i")
    mac.keyboard.press("Escape")
    wait_strokes(other, 2)
    x0, y0, x1, y1 = text_box(mac)
    y = (y0 + y1) / 2
    pick_pixel_eraser(mac)
    mouse_path(mac, [(x0 - 20, y), (x1 + 20, y)], steps=20)
    # 什么也没擦掉，不算一步：撤销的是前面打的字
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 1)
    mac.keyboard.press("Meta+Shift+z")
    wait_strokes(other, 2)
    mouse_path(mac, [(x0 - 20, y), (x1 + 20, y)], steps=20)
    full = red(590)
    assert full > 1000
    before = strokes(other)[0]["p"][1]
    mac.click(TOOL.format("选择"))
    mouse_path(mac, [(700, 590), (700, y)], steps=10)
    other.wait_for_function("(was) => Math.abs(__t.strokes()[0].p[1] - was) > 100", arg=before)
    mac.wait_for_function("() => __t.drawn()")
    assert red(y) > full * 0.9, "除了字盖住的那一点，红线应该完整"


@pytest.mark.webkit
def test_dragging_a_side_of_the_text_only_changes_where_it_wraps(browser, server):
    line = "物体的加速度与所受合力成正比，与质量成反比"
    mac, other = with_text(browser, server, line, at=(500, 300))
    x0, y0, x1, y1 = text_box(mac)
    mac.mouse.click(*middle((x0, y0, x1, y1)))
    fs = text_of(other)["fs"]
    # 指针放到右边上变成左右箭头，拖它
    mac.mouse.move(x1, (y0 + y1) / 2)
    assert mac.locator("#stage").evaluate("(n) => getComputedStyle(n).cursor") == "ew-resize"
    mouse_path(mac, [(x1, (y0 + y1) / 2), (x0 + (x1 - x0) / 2, (y0 + y1) / 2)], steps=8)
    other.wait_for_function("() => (whiteboard.state.strokes[0].br || []).length > 0")
    assert text_of(other)["fs"] == fs


@pytest.mark.webkit
def test_text_is_dragged_by_the_select_tool_and_two_clicks_edit_it(browser, server):
    mac, other = with_text(browser, server)
    before = text_of(other)["p"]
    x, y = middle(text_box(mac))
    mouse_path(mac, [(x, y), (x - 100, y + 80)], steps=8)
    k = 1 / scale(mac)
    other.wait_for_function("(want) => Math.abs(whiteboard.state.strokes[0].p[0] - want) < 1", arg=before[0] - 100 * k)
    mac.mouse.dblclick(x - 100, y + 80)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("ControlOrMeta+A")  # Mac 上 End 键只滚动，不移动光标
    mac.keyboard.press("ArrowRight")
    mac.keyboard.type("！")
    # 打字时只有光标：没有框，也没有圆点
    assert mac.locator(FRAME).is_hidden() and mac.locator("#ui .text-frame").is_hidden()
    mac.keyboard.press("Escape")
    other.wait_for_function("() => whiteboard.state.strokes[0].x === '牛顿第二定律！'")
    mac.wait_for_selector(FRAME, state="visible")  # 写完才显示框
    assert mac.locator(TOOL.format("选择")).get_attribute("aria-checked") == "true"


def test_typing_in_a_dragged_box_shows_only_the_caret(browser, server):
    mac = open_mac(browser, server.port)
    mac.click(TOOL.format("文字"))
    mac.mouse.move(400, 300)
    empty = screen(mac, (380, 280, 720, 440))
    mouse_path(mac, [(400, 300), (700, 420)], steps=8)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.add_style_tag(content=".text-editor { caret-color: transparent !important; }")
    assert mac.locator("#ui .text-frame").is_hidden()
    # 还没打字、又不看光标：那一块和空白纸一模一样
    assert not ImageChops.difference(empty, screen(mac, (380, 280, 720, 440))).getbbox()
    mac.keyboard.type("第一行")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(FRAME, state="visible")


def test_a_tablet_still_marks_the_edge_of_a_dragged_box_and_keeps_its_format_bar(browser, server):
    """这一步只改 Mac：触摸设备上打字时的淡边、框上方的格式条、八个把手都照旧。"""
    from e2e.support import draw, open_touch

    tablet = open_touch(browser, server.port)
    tablet.tap('#toolbar button[aria-label="文字"]')
    draw(tablet, [(400, 300), (500, 350), (700, 420)])
    tablet.wait_for_selector(EDITOR, state="visible")
    assert tablet.is_visible("#ui .text-frame") and tablet.is_visible("#ui .text-format")
    tablet.keyboard.type("第一行")
    tablet.keyboard.press("Escape")
    tablet.wait_for_selector(FRAME, state="visible")
    assert tablet.locator(FRAME_DOTS).count() == 8
    assert tablet.locator(STRIP).count() == 0


def test_the_text_tool_sets_up_the_next_text_before_typing(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TOOL.format("文字"))
    strip = mac.locator(STRIP)
    strip.wait_for(state="visible")
    assert strip.locator('button[aria-label="删除"]').count() == 0
    size = int(strip.locator('button[aria-label^="字号"]').inner_text())
    assert 14 <= size * scale(mac) <= 20
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator('[role="menu"][aria-label="字号"] [role="menuitemradio"]').nth(2).click()
    chosen = int(strip.locator('button[aria-label^="字号"]').inner_text())
    assert chosen > size
    strip.locator('[role="radio"][aria-label="绿色"]').click()
    strip.locator('button[aria-label="粗体"]').click()
    assert strip.locator('button[aria-label="粗体"]').get_attribute("aria-pressed") == "true"
    mac.mouse.click(500, 400)
    mac.keyboard.type("标题")
    mac.keyboard.press("Escape")
    other.wait_for_function("() => (whiteboard.state.strokes[0] || {}).x === '标题'")
    made = text_of(other)
    assert round(made["fs"]) == chosen
    assert made["color"] == "#34c759" and made["b"] == [0, 2]


@pytest.mark.webkit
def test_changing_options_while_typing_does_not_end_the_typing(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TOOL.format("文字"))
    mac.mouse.click(500, 400)
    mac.keyboard.type("甲")
    mac.click(f'{STRIP} [role="radio"][aria-label="蓝色"]')
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator('[role="menu"][aria-label="字号"] [role="menuitemradio"]').nth(3).click()
    mac.click(f'{STRIP} button[aria-label="粗体"]')
    assert mac.is_visible(EDITOR)
    mac.keyboard.type("乙")
    mac.keyboard.press("Escape")
    other.wait_for_function("() => (whiteboard.state.strokes[0] || {}).x === '甲乙'")
    made = text_of(other)
    assert made["color"] == "#007aff" and made["b"] == [1, 2]
    # 打字时也能直接删掉
    mac.mouse.dblclick(*middle(text_box(mac)))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.click(f'{STRIP} button[aria-label="删除"]')
    wait_strokes(other, 0)
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 1)


def test_ink_and_text_are_selected_and_scaled_together(browser, server):
    mac, other = with_text(browser, server, "受力", at=(460, 320))
    mac.click(TOOL.format("钢笔"))
    mouse_path(mac, FIRST)
    wait_strokes(other, 2)
    mac.click(TOOL.format("选择"))
    mac.mouse.click(*ON_FIRST)
    mac.keyboard.down("Shift")
    mac.mouse.click(*middle(text_box(mac)))
    mac.keyboard.up("Shift")
    assert note(mac) == "已选 2 项"
    assert mac.locator(FRAME).is_hidden()
    before = {s["tool"]: s for s in strokes(other)}
    dots = [mac.locator(DOTS).nth(i).bounding_box() for i in range(4)]
    corner = max(dots, key=lambda b: b["x"] + b["y"])
    at = (corner["x"] + corner["width"] / 2, corner["y"] + corner["height"] / 2)
    mouse_path(mac, [at, (at[0] + 150, at[1] + 80)], steps=8)
    other.wait_for_function(
        "([fs, w]) => whiteboard.state.strokes.every((s) => s.tool === 'text' ? s.fs > fs * 1.2 : s.w > w * 1.2)",
        arg=[before["text"]["fs"], before["pen"]["w"]],
    )


def test_the_text_strip_stays_inside_a_narrow_window(browser, server):
    mac, _ = with_text(browser, server, at=(300, 300))
    mac.set_viewport_size({"width": 640, "height": 600})
    mac.wait_for_function("() => innerWidth === 640")
    mac.mouse.click(*middle(text_box(mac)))
    mac.wait_for_selector(FRAME, state="visible")
    box = mac.locator(STRIP).bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 640


def test_switching_to_the_text_tool_keeps_the_text_selected(browser, server):
    mac, _ = with_text(browser, server)
    mac.mouse.click(*middle(text_box(mac)))
    mac.wait_for_selector(FRAME, state="visible")
    mac.keyboard.press("t")
    assert mac.is_visible(FRAME)
    mac.keyboard.press("p")
    mac.wait_for_selector(FRAME, state="hidden")


def test_with_the_text_tool_off_text_is_moved_like_ink(browser, server):
    """在白板设置里关掉了文字工具：选择工具照样能选中、挪动字，但没有文字的选项，点两下也不改字。"""
    mac, other = with_text(browser, server)
    mac.click('#topbar button[aria-label="白板设置"]')
    mac.click('.panel-settings [role="switch"][aria-label="文字工具"]')
    mac.keyboard.press("Escape")
    mac.wait_for_selector(TOOL.format("文字"), state="hidden")
    x, y = middle(text_box(mac))
    before = text_of(other)["p"][0]
    mac.mouse.dblclick(x, y)
    assert note(mac) == "已选 1 项"
    assert mac.is_hidden(EDITOR) and mac.is_hidden(FRAME)
    mouse_path(mac, [(x, y), (x - 100, y)], steps=8)
    other.wait_for_function(
        "(want) => Math.abs(whiteboard.state.strokes[0].p[0] - want) < 1", arg=before - 100 / scale(mac)
    )
