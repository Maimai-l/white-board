"""Mac 的新顶栏（docs/backlog/025-mac-ui-excalidraw.md，2026-12-21 的设计稿）。

一条实色顶栏：左边白板库和白板名，正中是工具（选择、三支笔、橡皮、文字）和撤销 / 重做，
右边是缩放、连接、导出、白板设置。手里拿的工具能改什么，都在工具下面那条选项条上。
这里像用户一样点按钮、按键、把指针停在按钮上，只看页面上显示的东西。
"""

from __future__ import annotations

from e2e.support import center, draw, menu_pick, open_gallery, open_mac, wait_strokes
from e2e.test_chrome import native_mac, remote_ipad

TOOL = '#toolbar [role="radio"][aria-label="{}"]'


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def test_the_tools_sit_in_the_middle_of_the_top_bar_with_undo_and_redo_beside_them(browser, server):
    mac = open_mac(browser, server.port)
    names = mac.locator('#toolbar [role="radio"]').evaluate_all(
        "(nodes) => nodes.map((n) => n.getAttribute('aria-label'))"
    )
    assert names == ["选择", "钢笔", "马克笔", "荧光笔", "橡皮擦", "文字"]
    bar = box(mac, "#topbar")
    tools = box(mac, "#toolbar")
    width = mac.evaluate("() => innerWidth")
    # 工具组在窗口正中，整个在顶栏里面
    assert abs(tools["x"] + tools["width"] / 2 - width / 2) <= 1, (tools, width)
    assert bar["y"] <= tools["y"] and tools["y"] + tools["height"] <= bar["y"] + bar["height"]
    undo = box(mac, '#topbar button[aria-label="撤销"]')
    redo = box(mac, '#topbar button[aria-label="重做"]')
    assert tools["x"] + tools["width"] <= undo["x"] < redo["x"]
    assert abs((undo["y"] + undo["height"] / 2) - (tools["y"] + tools["height"] / 2)) <= 1
    # 旧的「更多」按钮没有了：里面的开关挪到了白板设置
    assert mac.locator('#topbar button[aria-label="更多"], #topbar button[title="更多"]').count() == 0


def test_the_strip_under_the_tools_shows_what_the_current_tool_can_change(browser, server):
    mac = open_mac(browser, server.port)
    strip = mac.locator("#props")
    mac.click(TOOL.format("钢笔"))
    strip.wait_for(state="visible")
    assert strip.locator('[role="radiogroup"][aria-label="颜色"] [role="radio"]').count() == 8
    assert strip.locator('[role="radiogroup"][aria-label="粗细"] [role="radio"]').count() == 5
    tools = box(mac, "#toolbar")
    shown = strip.bounding_box()
    # 选项条在工具下面，和工具组居中对齐
    assert shown["y"] >= tools["y"] + tools["height"]
    assert abs((shown["x"] + shown["width"] / 2) - (tools["x"] + tools["width"] / 2)) <= 1

    mac.click(TOOL.format("橡皮擦"))
    assert strip.locator('[role="radio"]').all_inner_texts() == ["对象橡皮擦", "像素橡皮擦"]
    strip.locator('[role="radio"]:has-text("像素橡皮擦")').click()
    mac.wait_for_function("() => whiteboard.tool.eraserMode === 'pixel'")

    mac.click(TOOL.format("选择"))
    strip.wait_for(state="hidden")


def test_the_strip_does_not_float_over_the_library_or_a_dialog(browser, server):
    """2026-12-22 在测试 Mac 的真窗口里看到的：拿着笔打开白板库，颜色条还浮在上面，盖住「连接其他设备」；
    对话框打开时也一样。"""
    mac = open_mac(browser, server.port)
    mac.keyboard.press("p")
    mac.wait_for_selector("#props.strip")
    spot = center(mac, "#props.strip")
    inside = "([x, y, sel]) => !!document.elementFromPoint(x, y).closest(sel)"
    assert mac.evaluate(inside, [*spot, "#props.strip"])

    mac.click('button[aria-label="导出"]')
    mac.wait_for_selector(".scrim")
    mac.wait_for_function(inside, arg=[*spot, ".scrim"], timeout=4000)
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".scrim", state="detached")
    mac.wait_for_function(inside, arg=[*spot, "#props.strip"], timeout=4000)

    open_gallery(mac)
    mac.wait_for_function(inside, arg=[*spot, ".gallery.library"], timeout=4000)


def test_each_pen_keeps_its_own_colour_and_its_button_shows_it(browser, server):
    mac = open_mac(browser, server.port)
    tip = '#toolbar [aria-label="{}"] .pen-tip'
    pen_before = mac.locator(tip.format("钢笔")).evaluate("(n) => getComputedStyle(n).fill")
    mac.click(TOOL.format("马克笔"))
    mac.click('#props [role="radio"][aria-label="红色"]')
    red = mac.locator('#props [role="radio"][aria-label="红色"]')
    assert red.get_attribute("aria-checked") == "true"
    marker = mac.locator(tip.format("马克笔")).evaluate("(n) => getComputedStyle(n).fill")
    assert marker != pen_before
    assert mac.locator(tip.format("钢笔")).evaluate("(n) => getComputedStyle(n).fill") == pen_before
    # 回到钢笔，选项条上勾着的还是钢笔自己的颜色
    mac.click(TOOL.format("钢笔"))
    assert mac.locator('#props [role="radio"][aria-label="红色"]').get_attribute("aria-checked") == "false"


def test_hovering_a_button_shows_its_name_and_shortcut(browser, server):
    mac = open_mac(browser, server.port)
    mac.hover(TOOL.format("橡皮擦"))
    tip = mac.locator(".tipbox")
    tip.wait_for(state="visible")
    assert tip.locator("kbd").inner_text() == "E"
    assert tip.inner_text().replace("E", "").strip() == "橡皮擦"
    shown = tip.bounding_box()
    button = box(mac, TOOL.format("橡皮擦"))
    assert shown["y"] >= button["y"] + button["height"]
    assert abs((shown["x"] + shown["width"] / 2) - (button["x"] + button["width"] / 2)) <= 1
    mac.mouse.move(600, 500)
    tip.wait_for(state="hidden")


def test_letter_v_picks_the_select_tool(browser, server):
    mac = open_mac(browser, server.port)
    mac.keyboard.press("p")
    mac.wait_for_function("() => whiteboard.tool.tool === 'pen'")
    mac.keyboard.press("v")
    mac.wait_for_function("() => whiteboard.tool.tool === 'lasso'")
    assert mac.locator(TOOL.format("选择")).get_attribute("aria-checked") == "true"


def test_the_zoom_percentage_opens_a_menu_with_actual_size_and_back_to_content(browser, server):
    mac = open_mac(browser, server.port)
    mac.click('#zoombar button[aria-label="放大"]')
    value = mac.locator("#zoombar .zoom-val")
    mac.wait_for_function("() => document.querySelector('#zoombar .zoom-val').textContent !== '100%'")
    value.click()
    menu = mac.locator('[role="menu"][aria-label="缩放"]')
    menu.wait_for()
    items = menu.locator('[role="menuitem"]').all_inner_texts()
    assert [item.split("\n")[0].strip() for item in items] == ["放大", "缩小", "实际大小", "回到内容"]
    menu.locator('[role="menuitem"]:has-text("实际大小")').click()
    mac.wait_for_function("() => document.querySelector('#zoombar .zoom-val').textContent === '100%'")


def test_command_0_is_actual_size_as_the_zoom_menu_says(browser, server):
    """缩放菜单里「实际大小」旁边写着 ⌘0：按 ⌘0 也回到 100%，不是把内容铺满窗口。"""
    mac = open_mac(browser, server.port)
    draw(mac, [(500, 400), (540, 420), (560, 410)], pointer_type="mouse")
    wait_strokes(mac, 1)
    text = "() => document.querySelector('#zoombar .zoom-val').textContent"
    mac.click("#zoombar .zoom-val")
    menu_pick(mac, "回到内容")
    mac.wait_for_function(f"({text})() !== '100%'")  # 一小笔铺满窗口，比例不是 100%
    mac.keyboard.press("Meta+0")
    mac.wait_for_function(f"({text})() === '100%'")


def test_board_settings_hold_the_text_tool_switch_and_clear_board(browser, server):
    mac = native_mac(browser, server.port)
    mac.click('#topbar button[aria-label="白板设置"]')
    panel = mac.locator(".panel-settings")
    panel.wait_for()
    switch = panel.locator('[role="switch"][aria-label="文字工具"]')
    assert switch.is_checked()
    switch.click()
    mac.locator(TOOL.format("文字")).wait_for(state="hidden")
    switch.click()
    mac.locator(TOOL.format("文字")).wait_for()
    panel.locator('button:has-text("清空白板…")').click()
    mac.locator('.dialog.ask:has-text("清空这块白板")').wait_for()


def test_the_devices_button_shows_who_is_connected(browser, server):
    mac = native_mac(browser, server.port)
    button = mac.locator("#topbar #status")
    assert button.get_attribute("aria-label") == "连接其他设备"
    remote_ipad(browser, server.port)
    mac.wait_for_function("() => document.querySelector('#topbar #status').dataset.peers === '1'")
    label = button.locator(".lbl").inner_text()
    assert label, "设备名没写出来"
    assert button.get_attribute("aria-label") == f"{label} 已连接"


def test_a_narrow_window_keeps_only_the_zoom_percentage(browser, server):
    mac = open_mac(browser, server.port)
    mac.set_viewport_size({"width": 900, "height": 700})
    mac.wait_for_function("() => document.documentElement.hasAttribute('data-narrow')")
    assert not mac.locator('#zoombar button[aria-label="放大"]').is_visible()
    assert mac.locator("#zoombar .zoom-val").is_visible()
    tools = box(mac, "#toolbar")
    title = box(mac, "#topbar .topbar-title")
    right = box(mac, "#topright")
    # 窄了也不叠在一起
    assert title["x"] + title["width"] <= tools["x"] + 1
    assert tools["x"] + tools["width"] <= right["x"]
