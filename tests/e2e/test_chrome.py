"""编辑界面的外框（docs/backlog/011-ui-redesign.md）：Mac 的顶栏、工具栏的更多菜单、
缩放百分比、白板设置和连接其他设备两个面板、关于，以及 iPad 右上角的连接状态。"""

from __future__ import annotations

import io

from PIL import Image

from e2e.support import (
    IPAD_UA,
    as_native,
    draw,
    gone,
    menu_pick,
    new_page,
    open_gallery,
    open_mac,
    open_touch,
    reload,
    stroke_count,
    triple_tap_status,
    wait_online,
    wait_page_ms,
    wait_strokes,
)

ZOOM_TEXT = "() => document.querySelector('#zoombar .zoom-level').textContent"

# 本地进程的接口，多给一份地址：连接其他设备的二维码要用
NATIVE_WITH_URL = """
  window.pywebview = { api: {
    info: async () => ({ native: true, version: '1.3.0', packaged: true, hostname: 'MacBook.local',
      port: Number(location.port), urls: [location.origin + '/'], data_dir: '/Users/me/Documents/白板',
      remote_permissions: { manage: true, settings: false, clear: false, export: true }, apps: [] }),
    set_remote_permission: async () => ({}),
  }};
"""


def native_mac(browser, port):
    mac = open_mac(browser, port)
    mac.add_init_script(NATIVE_WITH_URL)
    reload(mac)
    mac.wait_for_function("() => whiteboard.ui.info && whiteboard.ui.info.native === true", timeout=15000)
    return mac


def remote_ipad(browser, port):
    """局域网里的一台 iPad：请求带上转发头，服务端就不把它当本机（netinfo.is_local_request）。"""
    page = new_page(browser, user_agent=IPAD_UA, touch=True)
    page.set_extra_http_headers({"X-Forwarded-For": "192.168.1.20"})
    page.goto(f"http://127.0.0.1:{port}/?role=ipad")
    wait_online(page)
    return page


def test_the_title_bar_shows_the_board_name_and_folder(browser, server):
    """顶栏左边是白板库按钮和白板的名字，名字下面是所在的文件夹；改名、归类都跟着变。"""
    mac = open_mac(browser, server.port)
    assert mac.locator("#topbar .topbar-name").inner_text() == "白板"
    assert mac.locator("#topbar .topbar-folder").is_hidden()
    buttons = mac.evaluate("() => [...document.querySelectorAll('#topbar button')].map(b => b.title)")
    assert buttons == ["白板库", "白板设置", "导出"] or buttons == ["白板库", "导出", "白板设置"]

    board = mac.evaluate("() => whiteboard.state.id")
    mac.evaluate("([id]) => whiteboard.net.send({ t: 'rename', board: id, name: '线性代数' })", [board])
    mac.evaluate("([id]) => whiteboard.net.send({ t: 'folder', board: id, folder: '数学' })", [board])
    mac.wait_for_function("() => document.querySelector('#topbar .topbar-name').textContent === '线性代数'")
    mac.wait_for_function("() => document.querySelector('#topbar .topbar-folder').textContent === '数学'")
    assert mac.locator("#topbar .topbar-folder").is_visible()

    mac.click('#topbar button[title="白板库"]')
    mac.wait_for_selector(".gallery.library")


def test_the_zoom_control_shows_the_percentage(browser, server):
    """右下角缩放中间是百分比：放大缩小跟着变，点百分比回到 100%。"""
    mac = open_mac(browser, server.port)
    start = mac.evaluate(ZOOM_TEXT)
    assert start.endswith("%")
    mac.click('#zoombar button[title="实际大小"]')
    mac.wait_for_function(f"{ZOOM_TEXT} === '100%'")
    mac.click('#zoombar button[title="放大"]')
    mac.wait_for_function(f"{ZOOM_TEXT} === '125%'")
    mac.click('#zoombar button[title="缩小"]')
    mac.wait_for_function(f"{ZOOM_TEXT} === '100%'")
    mac.keyboard.press("Control+=")
    mac.wait_for_function(f"{ZOOM_TEXT} === '125%'")


def test_the_toolbar_sits_top_center_and_more_clears_the_board(browser, server):
    """照 Excalidraw 摆：工具在顶栏下面正中，只有六件工具和更多；撤销重做在左下角缩放旁边；
    更多里清空要确认。"""
    mac = open_mac(browser, server.port)
    titles = mac.evaluate("() => [...document.querySelectorAll('#toolbar button')].map(b => b.title)")
    assert titles == ["钢笔", "马克笔", "荧光笔", "橡皮擦", "套索", "文字", "更多"]
    box = mac.locator("#toolbar").bounding_box()
    head = mac.locator(".top-island").bounding_box()
    assert box["width"] > box["height"]
    # 和左边那块（白板库、白板名）在同一行、同样高，水平居中
    assert box["y"] == head["y"] and box["height"] == head["height"]
    assert abs(box["x"] + box["width"] / 2 - 600) <= 1
    history = mac.evaluate("() => [...document.querySelectorAll('#historybar button')].map(b => b.title)")
    assert history == ["撤销", "重做"]
    left = mac.locator("#bottomleft").bounding_box()
    assert left["x"] < 40 and left["y"] + left["height"] > 800 - 40

    draw(mac, [(500, 300), (600, 360)])
    wait_strokes(mac, 1)
    mac.click('#toolbar button[title="更多"]')
    labels = mac.locator(".menu .menu-label").all_inner_texts()
    assert labels == ["文字工具", "回到内容", "清空白板…"]  # 浏览器里没有关于
    menu_pick(mac, "清空白板…")
    assert mac.locator(".dialog.ask .ask-text").inner_text() == "清空这块白板"
    mac.click('.dialog button[title="清空"]')
    mac.wait_for_function("() => whiteboard.state.strokes.length === 0")


def test_the_props_panel_has_system_colors_and_five_widths(browser, server):
    """笔的颜色和粗细在左边的属性面板里，一直在，不用先点开；画出来的就是选的颜色和粗细。"""
    mac = open_mac(browser, server.port)
    panel = mac.locator("#props")
    assert panel.is_visible()
    assert panel.locator(".prop-title").all_inner_texts() == ["颜色", "粗细"]
    assert panel.locator(".swatch").count() == 8
    widths = panel.locator(".width-opt").evaluate_all("(nodes) => nodes.map(n => n.title)")
    assert widths == ["极细", "细", "中", "粗", "极粗"]
    mac.click('#props .swatch[title="#007aff"]')
    mac.click('#props .width-opt[title="粗"]')
    assert panel.is_visible()
    draw(mac, [(600, 300), (700, 360)])
    wait_strokes(mac, 1)
    stroke = mac.evaluate("() => { const s = whiteboard.state.strokes[0]; return [s.color, s.w]; }")
    assert stroke == ["#007aff", 8]


def test_the_props_panel_follows_the_tool(browser, server):
    """橡皮：面板里是擦法；套索：没有面板，工具栏下面一行提示；文字也一样。"""
    mac = open_mac(browser, server.port)
    mac.click('#toolbar button[title="橡皮擦"]')
    assert mac.locator("#props .prop-title").all_inner_texts() == ["擦法"]
    mac.click("#props .seg button:nth-child(2)")
    mac.wait_for_function("() => whiteboard.tool.eraserMode === 'pixel'")
    assert mac.locator("#tool-hint").is_hidden()
    mac.click('#toolbar button[title="套索"]')
    assert mac.locator("#props").is_hidden()
    assert mac.locator("#tool-hint").inner_text() == "圈住笔迹来选择"
    mac.click('#toolbar button[title="文字"]')
    assert mac.locator("#props").is_hidden()
    assert mac.locator("#tool-hint").inner_text() == "点一下或拖出一个框开始打字"
    mac.click('#toolbar button[title="钢笔"]')
    assert mac.locator("#tool-hint").is_hidden()
    assert mac.locator("#props .prop-title").all_inner_texts() == ["颜色", "粗细"]


def test_single_letter_keys_pick_tools_and_the_buttons_show_them(browser, server):
    """P M H E L T 切工具，不用按 ⌘；每个工具按钮右下角标着它的字母。"""
    mac = open_mac(browser, server.port)
    letters = mac.locator("#toolbar .tool-key").all_inner_texts()
    assert letters == ["P", "M", "H", "E", "L", "T"]
    for key, tool in (
        ("m", "marker"),
        ("h", "highlighter"),
        ("e", "eraser"),
        ("l", "lasso"),
        ("t", "text"),
        ("p", "pen"),
    ):
        mac.keyboard.press(key)
        mac.wait_for_function(f"() => whiteboard.tool.tool === '{tool}'")
        assert mac.locator("#toolbar .icon-btn.active .tool-key").inner_text() == key.upper()


def test_toolbar_icons_sit_in_the_middle_of_their_buttons(browser, server):
    """用户：工具栏的图标没对齐。量的是画在屏幕上的图标（外接框换算到屏幕坐标）和按钮在屏幕上的中心，
    半个像素以内：图标本身画歪、或者整个 svg 在按钮里挪了位，都算不齐。"""
    mac = open_mac(browser, server.port)
    off = mac.evaluate(
        """() => [...document.querySelectorAll('#toolbar .icon-btn, #historybar .icon-btn')].filter(b => b.querySelector('svg')).map(b => {
            const svg = b.querySelector('svg');
            const box = svg.getBBox();
            const r = svg.getBoundingClientRect();
            const scale = r.width / 24;
            const cx = r.left + (box.x + box.width / 2) * scale;
            const cy = r.top + (box.y + box.height / 2) * scale;
            const btn = b.getBoundingClientRect();
            return [b.title, Math.abs(cx - (btn.left + btn.width / 2)), Math.abs(cy - (btn.top + btn.height / 2))];
        })"""
    )
    bad = [f"{t} 偏 {dx:.2f}, {dy:.2f}" for t, dx, dy in off if dx > 0.5 or dy > 0.5]
    assert not bad, "；".join(bad)


def test_board_settings_open_as_a_panel(browser, server):
    """白板设置从按钮下面弹出：背景四种带名字；Mac 窗口里还有其他设备可以和存储位置。"""
    mac = native_mac(browser, server.port)
    mac.click('#topright button[title="白板设置"]')
    panel = mac.wait_for_selector(".panel-settings")
    assert mac.locator(".panel-settings .group-title").all_inner_texts() == ["背景", "其他设备可以", "存储位置"]
    assert mac.locator(".panel-settings .bg-label").all_inner_texts() == ["空白", "方格", "横线", "点阵"]
    perms = mac.locator(".panel-settings .perm-title").all_inner_texts()
    assert perms == ["管理白板", "设置白板", "清空白板", "导出白板"]
    assert mac.locator(".panel-settings .addr").inner_text() == "~/Documents/白板"
    button = mac.locator('#topright button[title="白板设置"]').bounding_box()
    box = panel.bounding_box()
    assert box["y"] >= button["y"] + button["height"]  # 贴着按钮往下开

    mac.click('.bg-opt[title="横线"]')
    mac.wait_for_function("() => whiteboard.state.meta.background.pattern === 'lines'")
    mac.keyboard.press("Escape")
    mac.wait_for_function("() => !document.querySelector('.panel')")


def test_the_selected_background_has_a_whole_ring(browser, server):
    """选中的背景样张四周一圈强调色。以前按钮裁掉了画在外面的那一圈，只剩底边是蓝的。"""
    mac = open_mac(browser, server.port)
    mac.click('#topright button[title="白板设置"]')
    swatch = mac.wait_for_selector(".bg-opt.active .bg-swatch")
    mac.wait_for_function("() => document.getAnimations().every((a) => a.playState !== 'running')")
    box = swatch.bounding_box()
    shot = mac.screenshot(
        clip={"x": box["x"] - 4, "y": box["y"] - 4, "width": box["width"] + 8, "height": box["height"] + 8}
    )
    image = Image.open(io.BytesIO(shot)).convert("RGB")
    mid_x, mid_y = image.width // 2, image.height // 2
    # 上、下、左、右四条边的中点往外 1 到 2 个像素：都应该是强调色（蓝）
    edges = {"上": (mid_x, 3), "下": (mid_x, image.height - 4), "左": (3, mid_y), "右": (image.width - 4, mid_y)}
    for side, point in edges.items():
        r, g, b = image.getpixel(point)
        assert b > 200 and r < 80, f"{side}边不是蓝的：{(r, g, b)}"


def test_connect_ipad_shows_a_qr_code_and_the_connected_devices(browser, server):
    """连接其他设备：二维码能载入，地址在下面；iPad 连上之后列在已连接里、图标变蓝、
    弹一条提示，断开时也提示。"""
    mac = native_mac(browser, server.port)
    mac.click("#status")
    mac.wait_for_selector(".panel-connect")
    mac.wait_for_function(
        "() => { const i = document.querySelector('.connect-qr'); return i.complete && i.naturalWidth > 0; }"
    )
    src = mac.get_attribute(".connect-qr", "src")
    assert src.startswith("/api/qr?text=")
    assert mac.locator(".panel-connect .addr").inner_text() == f"127.0.0.1:{server.port}"
    assert mac.locator(".panel-connect .panel-note").last.inner_text() == "没有连接的设备"
    assert mac.get_attribute("#status", "data-peers") == ""

    ipad = remote_ipad(browser, server.port)
    mac.wait_for_function(
        "() => document.querySelector('.panel-connect .device-row .device-name')?.textContent === 'iPad'"
    )
    mac.wait_for_function("() => document.getElementById('status').dataset.peers === '1'")
    mac.wait_for_selector('.notice:has-text("iPad 已连接")')

    # 安装外壳：二维码换成安装页
    mac.click('.panel-connect .link:has-text("在 iPad 上安装白板")')
    mac.wait_for_function("() => decodeURIComponent(document.querySelector('.connect-qr').src).endsWith('/ipad')")

    ipad.close()
    mac.wait_for_selector('.notice:has-text("iPad 已断开")')
    mac.wait_for_function("() => document.getElementById('status').dataset.peers === ''")


def test_about_is_not_in_the_toolbar(browser, server):
    """关于白板在 Mac 菜单栏的应用菜单里，用的是系统的关于窗口（appmenu.py）；
    工具栏的更多里不重复放，网页里也不画一个假的。"""
    mac = native_mac(browser, server.port)
    mac.click('#toolbar button[title="更多"]')
    labels = mac.locator(".menu .menu-label").all_inner_texts()
    assert labels and not any("关于" in label or "检查更新" in label for label in labels)
    mac.keyboard.press("Escape")
    assert mac.evaluate("() => typeof whiteboard.ui.openAbout") == "undefined"


def test_the_ipad_corner_shows_the_connection(browser, server):
    """iPad 左上角回白板库；右上角第一个按钮的颜色和名字就是连接状态，点开说连的是哪台 Mac。
    连没连上只看按钮的颜色，面板里没有绿色的圆点；面板和整组按钮的右边对齐。"""
    ipad = open_touch(browser, server.port)
    assert ipad.evaluate("() => [...document.querySelectorAll('#topleft button')].map(b => b.title)") == ["白板库"]
    status = ipad.locator("#topright #status")
    ipad.wait_for_function("() => document.getElementById('status').dataset.status === 'online'")
    assert status.get_attribute("aria-label").startswith("已连接到")
    status.click()
    ipad.wait_for_selector(".panel-status")
    assert ipad.locator(".panel-status .panel-title").inner_text() == "已连接"
    assert ipad.locator(".panel-status .panel-row-text").inner_text().endswith(f":{server.port}")
    assert ipad.locator(".panel-status .status-dot").count() == 0
    group = ipad.locator("#topright").bounding_box()
    panel = ipad.locator(".panel-status").bounding_box()
    assert abs((panel["x"] + panel["width"]) - (group["x"] + group["width"])) <= 1

    ipad.click('#topleft button[title="白板库"]')
    ipad.wait_for_selector(".gallery.library")


def test_the_status_button_still_opens_diagnostics(browser, server):
    """连点三下连接按钮打开诊断面板（原来是左上角的圆点）。"""
    ipad = open_touch(browser, server.port)
    triple_tap_status(ipad)
    ipad.wait_for_selector("#perf", state="visible")


def test_opening_and_closing_the_status_panel_does_not_open_diagnostics(browser, server):
    """用户反馈：只是点开、关上、再点开连接面板，诊断面板就弹出来了。三连击要像系统的那样快。"""
    ipad = open_touch(browser, server.port)
    ipad.wait_for_function("() => document.getElementById('status').dataset.status === 'online'")
    for _ in range(3):
        ipad.click("#status")
        wait_page_ms(ipad, 450)  # 人点开、看一眼、再点：两下之间隔着零点几秒
    assert ipad.locator("#perf").is_hidden()
    ipad.wait_for_selector(".panel-status")


def test_switching_macs_is_only_in_the_connection_panel(browser, server):
    """外壳里「换一台 Mac」只在连接面板里有一个，白板设置里不再放第二个。"""
    ipad = new_page(browser, user_agent=IPAD_UA, touch=True)
    # 外壳就是页面里多了一个 webkit.messageHandlers.whiteboard（shell.js 的 inShell）
    ipad.add_init_script("window.webkit = { messageHandlers: { whiteboard: { postMessage() {} } } };")
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    ipad.click("#status")
    ipad.wait_for_selector(".panel-status")
    assert ipad.locator('.panel-status button:has-text("换一台 Mac")').count() == 1
    ipad.click("#status")
    gone(ipad, ".panel")
    if ipad.locator('#topright button[title="白板设置"]').count():
        ipad.click('#topright button[title="白板设置"]')
        ipad.wait_for_selector(".panel-settings")
        assert ipad.locator('.panel-settings button:has-text("换一台 Mac")').count() == 0


def test_the_ipad_corner_buttons_have_no_circle(browser, server):
    """照 iPadOS 导航栏的惯例：按钮打开面板时，按钮上不出现一块圆形的底。"""
    ipad = open_touch(browser, server.port)
    ipad.click('#topright button[title="白板设置"]')
    ipad.wait_for_selector(".panel-settings")
    button = ipad.locator('#topright button[title="白板设置"]')
    # 底色有渐变：等按钮上的过渡走完再看
    button.evaluate("(b) => Promise.all(b.getAnimations().map((a) => a.finished))")
    background = button.evaluate("(b) => getComputedStyle(b).backgroundColor")
    assert background in ("rgba(0, 0, 0, 0)", "transparent"), background


def test_strokes_survive_switching_through_the_library(browser, server):
    """从白板库新建再回来，原来那块的笔迹还在。"""
    mac = open_mac(browser, server.port)
    draw(mac, [(400, 300), (500, 340)])
    wait_strokes(mac, 1)
    first = mac.evaluate("() => whiteboard.state.id")
    open_gallery(mac)
    mac.click(".lib-new")
    mac.click('.kind-tile:has-text("四向延伸")')
    mac.wait_for_function("(id) => whiteboard.state.id !== id", arg=first)
    assert stroke_count(mac) == 0
    open_gallery(mac)
    mac.dblclick(f'.board-item[data-board="{first}"] .board-card')
    mac.wait_for_function("(id) => whiteboard.state.id === id", arg=first)
    wait_strokes(mac, 1)


def test_the_connect_panel_uses_the_server_address(browser, server):
    """本地接口里没有地址时（support.as_native 的替身），二维码用服务端给的地址。"""
    mac = open_mac(browser, server.port)
    as_native(mac)
    mac.click("#status")
    mac.wait_for_function("() => { const i = document.querySelector('.connect-qr'); return i && i.naturalWidth > 0; }")


# ----------------------------------------------------------------- 点外面关上
#
# 每个弹出来的东西（菜单、面板）点外面的空白处都要关上，而且这一下点到的东西照常起作用，
# 不用先选一项或者按 Esc。


def test_clicking_outside_closes_the_more_menu(browser, server):
    mac = open_mac(browser, server.port)
    mac.click('#toolbar button[title="更多"]')
    mac.wait_for_selector(".menu")
    mac.mouse.click(600, 300)  # 画布上的空白处
    mac.wait_for_selector(".menu", state="detached")

    # 菜单开着时直接点工具栏上的别的按钮：菜单关上，按钮也照常生效
    mac.click('#toolbar button[title="更多"]')
    mac.wait_for_selector(".menu")
    mac.click('#toolbar button[title="橡皮擦"]')
    mac.wait_for_selector(".menu", state="detached")
    assert mac.evaluate("() => whiteboard.tool.tool") == "eraser"


def test_clicking_outside_closes_the_panels(browser, server):
    mac = native_mac(browser, server.port)
    for title, panel in (("白板设置", ".panel-settings"), ("连接其他设备", ".panel-connect")):
        mac.click(f'#topbar button[title="{title}"]')
        mac.wait_for_selector(panel)
        mac.mouse.click(600, 300)
        mac.wait_for_selector(panel, state="detached")


def test_clicking_outside_closes_the_library_menus(browser, server):
    mac = open_mac(browser, server.port)
    open_gallery(mac)
    mac.click(".lib-scroll .board-item[data-board]", button="right")
    mac.wait_for_selector(".menu")
    mac.mouse.click(900, 600)  # 白板库的空白处
    mac.wait_for_selector(".menu", state="detached")
    assert mac.query_selector(".gallery") is not None  # 只关菜单，不关白板库

    mac.click(".lib-new")
    mac.wait_for_selector(".lib-new-panel")
    mac.mouse.click(900, 600)
    mac.wait_for_selector(".lib-new-panel", state="detached")


def test_clicking_outside_closes_the_menu_on_the_ipad(browser, server):
    tablet = open_touch(browser, server.port)
    tablet.tap('#toolbar button[title="更多"]')
    tablet.wait_for_selector(".menu")
    tablet.tap("#stage", position={"x": 300, "y": 300})
    tablet.wait_for_selector(".menu", state="detached")


def test_mac_interface_text_is_the_regular_system_font(browser, server):
    """用户拿访达边栏对比：我们的字比系统的粗、大。Mac 上所有看得见的界面字（编辑界面和白板库）都是
    系统字体、常规体；只有白板名和白板库的大标题这种标题可以加粗。"""
    mac = open_mac(browser, server.port)
    sweep = """() => [...document.querySelectorAll('#ui *')].filter(n => {
        if (!n.offsetParent && getComputedStyle(n).position !== 'fixed') return false;
        return [...n.childNodes].some(c => c.nodeType === 3 && c.nodeValue.trim());
    }).map(n => { const s = getComputedStyle(n);
        return [n.className || n.tagName, n.textContent.trim().slice(0, 8), s.fontFamily, s.fontWeight]; })"""
    # 标题可以加粗：白板名、白板库的大标题、分组标题（访达边栏的「个人收藏」也是这样）
    titles = ("topbar-name", "title", "H1", "H2", "H3")
    bad = []
    for label in ("编辑界面", "白板库"):
        if label == "白板库":
            mac.click('#topbar button[title="白板库"]')
            mac.wait_for_selector(".lib-nav")
        for cls, text, family, weight in mac.evaluate(sweep):
            if not str(family).startswith("system-ui") or "PingFang" in family:
                bad.append(f"{label} {cls}「{text}」字体 {family}")
            if int(weight) > 400 and not any(t in str(cls) for t in titles):
                bad.append(f"{label} {cls}「{text}」字重 {weight}")
    assert not bad, "\n".join(bad)
    styles = mac.evaluate(
        "() => [...document.querySelectorAll('.lib-nav')].map(n => { const s = getComputedStyle(n); return [s.fontWeight, s.fontSize]; })"
    )
    assert styles and all(s == ["400", "13px"] for s in styles), styles


SHELL_STUB = "window.webkit = { messageHandlers: { whiteboard: { postMessage() {} } } };"


def test_the_ipad_app_can_be_updated_by_hand_from_the_connection_panel(browser, server, tmp_path, monkeypatch):
    """用户 2026-12-21：「我没有找到任何手动更新外壳的位置。」外壳里点右上角的连接状态，有「iPad App」一行，
    写着 Mac 带的是哪一版，「更新」交给 TrollStore 装 Mac 上的那一份。旧外壳也会把这种链接交给系统打开。
    Mac 没带外壳（从源码运行）时没有这一行；不在外壳里（Safari）也没有。"""
    import urllib.request

    from test_ipadshell import fake_ipa

    from whiteboard import ipadshell

    ipad = new_page(browser, user_agent=IPAD_UA, touch=True)
    ipad.add_init_script(SHELL_STUB)
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    ipad.click("#status")
    ipad.wait_for_selector(".panel-status")
    ipad.wait_for_load_state("networkidle")
    assert ipad.locator('.panel-status :text-is("iPad App")').count() == 0  # Mac 没带外壳

    ipa = fake_ipa(tmp_path / "Whiteboard.ipa", "20261221.091755", "5c1d0e9a")
    monkeypatch.setattr(ipadshell, "ipa_path", lambda: ipa)
    ipad.click("#status")
    gone(ipad, ".panel")
    ipad.click("#status")
    update = ipad.locator('.panel-status a:has-text("更新")')
    update.wait_for(state="visible")
    assert "Mac 上的版本 12 月 21 日 09:17" in ipad.locator(".panel-status .shell-app").inner_text()
    href = update.get_attribute("href")
    assert href == f"apple-magnifier://install?url=http://127.0.0.1:{server.port}/ipad/Whiteboard.ipa"
    with urllib.request.urlopen(href.split("url=", 1)[1]) as response:  # TrollStore 来取的就是这一份
        assert response.read() == ipa.read_bytes()

    safari = new_page(browser, user_agent=IPAD_UA, touch=True)  # 不在外壳里：没有这一行
    safari.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(safari)
    safari.click("#status")
    safari.wait_for_selector(".panel-status")
    safari.wait_for_load_state("networkidle")
    assert safari.locator(".panel-status .shell-app").count() == 0
