"""Mac 顶栏上弹出来的三样：白板设置、连接其他设备、缩放菜单（docs/backlog/025-mac-ui-excalidraw.md 第三步）。

照 2026-12-21 的原型：实色底，贴着按钮；设置分成一张张卡，小开关；有设备连着时先列设备，二维码缩小。
量的都是原型里能量出来的数（宽度、行高、和按钮的距离），外加几样看不出来但会用坏的：
盖住白板库或对话框、消息条盖住面板、再点一次按钮关不上。
"""

from __future__ import annotations

import re

import pytest

from e2e.screen import shot
from e2e.support import IPAD_UA, native_stub, new_page, open_mac, prepare, wait_online
from e2e.test_chrome import native_mac, remote_ipad
from e2e.test_doc_pages import drop_pdf, wait_doc

SETTINGS = '#topbar button[aria-label="白板设置"]'
QUIET = "() => document.getAnimations().every((a) => a.playState !== 'running')"


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def middle_y(shape):
    return shape["y"] + shape["height"] / 2


def open_settings(mac):
    mac.click(SETTINGS)
    mac.wait_for_selector(".panel-settings")
    mac.wait_for_function(QUIET)
    return mac.locator(".panel-settings")


def open_devices(mac):
    mac.click("#status")
    mac.wait_for_selector(".panel-connect")
    mac.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    mac.wait_for_function(QUIET)
    return mac.locator(".panel-connect")


def open_devices_list(mac):
    """有设备连着时点开：先是名单。"""
    mac.click("#status")
    mac.wait_for_selector(".panel-connect .device-row")
    mac.wait_for_function(QUIET)
    return mac.locator(".panel-connect")


def pixel(page, x, y):
    return shot(page, (x, y, x + 1, y + 1)).getpixel((0, 0))


# ------------------------------------------------------------------- 位置、外观


@pytest.mark.parametrize("button,panel,width", [(SETTINGS, ".panel-settings", 300), ("#status", ".panel-connect", 292)])
def test_a_panel_hangs_right_under_its_button(browser, server, button, panel, width):
    mac = native_mac(browser, server.port)
    plain = mac.locator(button).evaluate("(n) => getComputedStyle(n).backgroundColor")
    mac.click(button)
    mac.wait_for_selector(panel)
    mac.wait_for_function(QUIET)
    b, p = box(mac, button), box(mac, panel)
    assert abs(p["width"] - width) < 1
    # 右边比按钮宽出 4 点，靠窗口边上的按钮留 8 点
    right = min(b["x"] + b["width"] + 4, mac.evaluate("() => innerWidth") - 8)
    assert abs(p["x"] + p["width"] - right) < 1, (b, p)
    assert abs(p["y"] - (b["y"] + b["height"] + 10)) < 1, (b, p)
    # 从按钮那里长出来：放大的原点在按钮正中的下面
    origin = mac.locator(panel).evaluate("(n) => parseFloat(getComputedStyle(n).transformOrigin)")
    assert abs(p["x"] + origin - (b["x"] + b["width"] / 2)) < 1
    # 面板开着的时候按钮是按下的样子，指针停在上面也不出名字（会压在面板上）
    mac.mouse.move(400, 600)
    mac.wait_for_function(QUIET)
    assert mac.locator(button).evaluate("(n) => getComputedStyle(n).backgroundColor") != plain
    mac.hover('#topbar button[aria-label="导出"]')
    mac.wait_for_selector(".tipbox")
    mac.hover(button)
    mac.wait_for_selector(".tipbox", state="detached")
    mac.evaluate("() => { window.__tipDue = 0; setTimeout(() => (window.__tipDue = 1), 700); }")
    mac.wait_for_function("() => window.__tipDue === 1")
    assert mac.locator(".tipbox").count() == 0
    mac.keyboard.press("Escape")
    mac.wait_for_selector(panel, state="detached")
    mac.mouse.move(400, 600)
    mac.wait_for_function(
        "([sel, plain]) => getComputedStyle(document.querySelector(sel)).backgroundColor === plain", arg=[button, plain]
    )


def test_a_panel_opened_while_the_options_come_in_keeps_its_distance(browser, server):
    """选项条还在长出来的时候就点开面板：面板照它停下来的位置放，不贴上去。"""
    mac = native_mac(browser, server.port)
    mac.set_viewport_size({"width": 760, "height": 620})
    mac.add_style_tag(content="#props.strip.enter { animation-duration: 60s !important; }")
    mac.click('#topbar button[aria-label="选择"]')
    mac.click('#topbar button[aria-label="钢笔"]')
    mac.wait_for_selector("#props:not([hidden])")
    mac.click("#status")
    mac.wait_for_selector(".panel-connect")
    # 选项条停下来以后面板可能再摆一次，所以先记下它开出来时在哪
    left, top = mac.locator(".panel-connect").evaluate("(n) => [n.offsetLeft, n.offsetTop]")
    mac.evaluate("() => document.getAnimations().forEach((a) => a.finish())")
    strip = box(mac, "#props")
    assert left < strip["x"] + strip["width"], "窗口没有窄到会碰上，这条测试白测了"
    assert top - (strip["y"] + strip["height"]) == pytest.approx(8, abs=0.6)


@pytest.mark.parametrize("theme,raised", [("light", (255, 255, 255)), ("dark", (47, 47, 50))])
def test_panels_and_the_zoom_menu_are_solid(browser, server, theme, raised):
    """底是实色，白板上的字和格子透不上来；深色外观是比顶栏亮一点的灰。"""
    context = browser.new_context(viewport={"width": 1180, "height": 820}, color_scheme=theme)
    mac = prepare(context.new_page())
    mac.add_init_script(native_stub())
    mac.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(mac)
    mac.wait_for_function("() => whiteboard.ui.info && whiteboard.ui.info.native === true")
    for opener, panel in ((SETTINGS, ".panel-settings"), ("#status", ".panel-connect"), (".zoom-val", ".menu")):
        mac.click(opener)
        mac.wait_for_selector(panel)
        mac.wait_for_function(QUIET)
        p = box(mac, panel)
        # 四边留白的地方各取一点
        for x, y in ((4, 20), (p["width"] - 5, 20), (20, 3), (4, p["height"] - 20)):
            assert pixel(mac, round(p["x"] + x), round(p["y"] + y)) == raised, (panel, x, y)
        mac.keyboard.press("Escape")
        mac.wait_for_selector(panel, state="detached")


@pytest.mark.webkit
def test_a_short_window_scrolls_the_panel_instead_of_cutting_it(browser, server):
    mac = native_mac(browser, server.port)
    mac.set_viewport_size({"width": 1000, "height": 420})
    panel = open_settings(mac)
    p = panel.bounding_box()
    # 用满到窗口下边留 10 点，不多留一截空
    assert abs(p["y"] + p["height"] - 410) < 1, p
    more = panel.locator('button:has-text("所有设置…")')
    more.scroll_into_view_if_needed()
    m = more.bounding_box()
    assert m["y"] + m["height"] <= p["y"] + p["height"]
    more.click()
    mac.wait_for_selector(".lib-settings")


# ------------------------------------------------------------------- 层级


def test_a_dialog_covers_an_open_panel(browser, server):
    """面板开着时从访达拖一个 PDF 进来：导入对话框和它后面的暗处盖住面板，不是面板浮在上面。"""
    mac = native_mac(browser, server.port)
    panel = open_settings(mac).bounding_box()
    spot = [panel["x"] + panel["width"] / 2, panel["y"] + 20]
    inside = "([x, y, sel]) => !!document.elementFromPoint(x, y).closest(sel)"
    assert mac.evaluate(inside, [*spot, ".panel-settings"])
    drop_pdf(mac, "讲义.pdf", 3)
    mac.wait_for_selector(".scrim", timeout=20000)
    mac.wait_for_function(inside, arg=[*spot, ".scrim"], timeout=4000)


def test_a_message_does_not_cover_the_open_panel(browser, server):
    """连接面板开着，iPad 连上来：「iPad 已连接」和面板里的设备名单都看得见。"""
    mac = native_mac(browser, server.port)
    open_devices(mac)
    remote_ipad(browser, server.port)
    mac.bring_to_front()
    mac.wait_for_selector('.notice:has-text("iPad 已连接")')
    note, panel = box(mac, ".notice"), box(mac, ".panel-connect")
    assert note["x"] + note["width"] <= panel["x"], (note, panel)
    # 面板关了，消息条回到右上角
    mac.keyboard.press("Escape")
    mac.wait_for_selector(".panel-connect", state="detached")
    mac.evaluate("() => whiteboard.ui.message('测试', 'check', 5000)")
    mac.wait_for_function(QUIET)
    note = box(mac, '.notice:has-text("测试")')
    assert mac.evaluate("() => innerWidth") - (note["x"] + note["width"]) <= 13


# ------------------------------------------------------------------- 白板设置


def test_board_settings_are_grouped_in_cards_with_small_switches(browser, server):
    mac = native_mac(browser, server.port)
    panel = open_settings(mac)
    p = panel.bounding_box()
    ground = pixel(mac, round(p["x"] + 4), round(p["y"] + 20))
    for title, rows in (("这台 Mac", 1), ("浏览器访问权限", 4), ("存储位置", 2)):
        section = panel.locator(f'section:has(> .group-title:text-is("{title}"))')
        heading = section.locator(".group-title").bounding_box()
        card = section.locator(":scope > :not(.group-title)").bounding_box()
        # 卡和面板同宽（两边各 14），一行 36 高，底色和面板不一样
        assert abs(card["x"] - p["x"] - 14) < 1 and abs(card["width"] - 272) < 1, (title, card)
        assert abs(card["height"] - 36 * rows) < 1, (title, card)
        assert 4 <= card["y"] - (heading["y"] + heading["height"]) <= 10, (title, heading, card)
        assert pixel(mac, round(card["x"] + 5), round(card["y"] + 18)) != ground, title
    for switch in panel.locator('[role="switch"]').all():
        s = switch.bounding_box()
        assert (round(s["width"]), round(s["height"])) == (32, 19)
    # 开关照样拨得动
    export = panel.locator('.perm-row:has-text("设置白板") [role="switch"]')
    knob = export.evaluate("(n) => getComputedStyle(n).backgroundColor")
    export.evaluate("(n) => (n.checked = !n.checked)")
    mac.wait_for_function(QUIET)
    assert export.evaluate("(n) => getComputedStyle(n).backgroundColor") != knob


def test_clear_board_and_all_settings_sit_on_one_line(browser, server):
    """2026-12-22 报的：面板最下面「所有设置…」比旁边的「清空白板…」偏上。"""
    mac = native_mac(browser, server.port)
    panel = open_settings(mac)
    clear = panel.locator('button:has-text("清空白板…")')
    more = panel.locator('button:has-text("所有设置…")')
    assert abs(middle_y(clear.bounding_box()) - middle_y(more.bounding_box())) <= 0.5
    # 字号也一样大
    size = "(n) => getComputedStyle(n).fontSize"
    assert clear.evaluate(size) == more.evaluate(size) == "13px"


def test_the_storage_path_shows_whole_when_pointed_at(browser, server):
    mac = native_mac(browser, server.port)
    panel = open_settings(mac)
    panel.locator(".addr").hover()
    tip = mac.locator(".tipbox")
    tip.wait_for()
    assert tip.inner_text() == "/Users/me/Documents/白板"


def test_the_home_choice_is_a_named_row_in_its_own_card(browser, server):
    """装了应用时多一段「首页」：名字在左、下拉框在右，和别的段一样是一张卡。"""
    mac = prepare(new_page(browser, viewport=(1180, 820)))
    mac.add_init_script(native_stub(apps=["物理", "错题本"]))
    mac.goto(f"http://127.0.0.1:{server.port}/?role=mac")
    wait_online(mac)
    mac.wait_for_function("() => whiteboard.ui.info && whiteboard.ui.info.native === true")
    panel = open_settings(mac)
    section = panel.locator('section:has(> .group-title:text-is("首页"))')
    card = section.locator(":scope > :not(.group-title)").bounding_box()
    name = section.locator(':text-is("其他设备打开时进入")').bounding_box()
    choice = section.locator("select")
    assert choice.locator("option").all_inner_texts() == ["白板", "物理", "错题本"]
    c = choice.bounding_box()
    assert (round(card["width"]), round(card["height"])) == (272, 36)
    assert abs(name["x"] - card["x"] - 12) < 1 and abs(card["x"] + card["width"] - c["x"] - c["width"] - 12) < 1
    assert abs(middle_y(name) - middle_y(c)) < 1


# ------------------------------------------------------------------- 连接其他设备


def test_the_devices_panel_leads_with_the_connected_devices(browser, server):
    """没有设备连着：二维码在左，怎么扫和配对码在右。连上一台：设备名单，底下「添加设备」，点了又是二维码。
    二维码已经亮着时有设备连上来，不换掉它。"""
    mac = native_mac(browser, server.port)
    panel = open_devices(mac)
    qr, how = box(mac, ".connect-qr"), box(mac, ".pair-how")
    assert (round(qr["width"]), round(qr["height"])) == (104, 104)
    assert abs(how["x"] - qr["x"] - qr["width"] - 14) < 1 and abs(middle_y(how) - middle_y(qr)) < 1
    text = panel.inner_text()
    assert "连接其他设备" in text and "已连接" not in text and "没有连接的设备" not in text
    title = panel.locator(':text-is("连接其他设备")').bounding_box()
    p = panel.bounding_box()
    assert abs(title["x"] - p["x"] - 14) < 1  # 靠左，和下面的二维码、地址对齐
    assert abs(qr["x"] - title["x"]) < 1

    ipad = remote_ipad(browser, server.port)
    mac.bring_to_front()
    mac.wait_for_selector('.notice:has-text("iPad 已连接")')
    assert panel.locator(".connect-qr").count() == 1
    mac.keyboard.press("Escape")
    panel = open_devices_list(mac)
    row = panel.locator(".device-row")
    text = panel.inner_text()
    assert "已连接" in text and "连接其他设备" not in text
    assert panel.locator(".connect-qr").count() == 0
    listed, add = row.bounding_box(), panel.locator(".connect-add").bounding_box()
    assert round(listed["height"]) == 44 and listed["y"] + listed["height"] <= add["y"]
    panel.locator(".connect-add").click()
    mac.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")
    mac.keyboard.press("Escape")

    panel = open_devices_list(mac)
    ipad.close()
    panel.locator(".device-row").wait_for(state="detached")
    mac.wait_for_function("() => document.querySelector('.connect-qr')?.naturalWidth > 0")


def test_the_page_a_device_is_on_sits_under_its_name(browser, server):
    mac = native_mac(browser, server.port)
    first = mac.evaluate("() => whiteboard.state.id")
    drop_pdf(mac, "讲义.pdf", 1)
    wait_doc(mac, first)
    remote_ipad(browser, server.port)
    mac.bring_to_front()
    panel = open_devices_list(mac)
    place = panel.locator('.device-place:has-text("第 1 页")')
    place.wait_for()
    name = panel.locator(".device-name").bounding_box()
    below = place.bounding_box()
    assert below["y"] >= name["y"] + name["height"] - 1 and abs(below["x"] - name["x"]) < 1
    assert place.evaluate("(n) => getComputedStyle(n).fontSize") == "11px"


# 从现在起，拷贝按钮上写过什么、出过什么消息，都按先后记在 window.copySaid 里
COPY_SAYS = """() => {
  const now = () => [...document.querySelectorAll('.panel-connect .boxed button, .notice')].map((node) => node.textContent).join(' ');
  window.copySaid = [now()];
  new MutationObserver(() => { if (now() !== copySaid.at(-1)) copySaid.push(now()); })
    .observe(document.body, { subtree: true, childList: true, characterData: true });
}"""


def test_the_copy_button_offers_to_copy_again(browser, server):
    """「已拷贝」只写 1.4 秒，点完再去等，机器忙时就错过了：点之前就开始记。"""
    mac = native_mac(browser, server.port)
    mac.context.grant_permissions(["clipboard-read", "clipboard-write"])
    panel = open_devices(mac)
    mac.evaluate(COPY_SAYS)
    panel.locator('button:text-is("拷贝")').click()
    mac.wait_for_function("() => copySaid.length > 2 || copySaid.some((said) => said.includes('无法'))")
    assert mac.evaluate("() => copySaid") == ["拷贝", "已拷贝", "拷贝"]
    assert mac.evaluate("() => navigator.clipboard.readText()") == f"http://127.0.0.1:{server.port}/"


def test_copied_stays_when_the_device_list_changes(browser, server):
    """刚点了「拷贝」就有设备连上：还写着「已拷贝」，过一会儿才变回来。"""
    mac = native_mac(browser, server.port)
    mac.context.grant_permissions(["clipboard-read", "clipboard-write"])
    panel = open_devices(mac)
    # 「已拷贝」只写 1.4 秒，机器忙时几趟往返就过了：在页面里一次做完
    said = mac.evaluate("""async () => {
      const copy = () => [...document.querySelectorAll('.panel-connect button')].find((b) => /拷贝$/.test(b.textContent));
      const first = copy();
      first.click();
      while (first.textContent !== '已拷贝') await new Promise((done) => setTimeout(done, 5));
      __t.devicesSeen([{ label: '小明的 iPad' }]);
      return [copy() !== first, copy().textContent];
    }""")
    assert said == [True, "已拷贝"]
    panel.locator('button:text-is("拷贝")').wait_for(timeout=8000)


def test_copied_shows_when_the_device_list_changes_while_the_address_is_being_copied(browser, server):
    """写剪贴板要一小会儿，正好这时有设备连上，按钮换成了新的一个：新的上面照样写「已拷贝」。"""
    mac = native_mac(browser, server.port)
    mac.context.grant_permissions(["clipboard-read", "clipboard-write"])
    open_devices(mac)
    said = mac.evaluate("""async () => {
      const copy = () => [...document.querySelectorAll('.panel-connect button')].find((b) => /拷贝$/.test(b.textContent));
      const first = copy();
      first.click();
      __t.devicesSeen([{ label: '小明的 iPad' }]);
      const second = copy();
      for (let i = 0; i < 200 && second.textContent !== '已拷贝'; i++) await new Promise((done) => setTimeout(done, 5));
      return [second !== first, second.textContent];
    }""")
    assert said == [True, "已拷贝"]


def test_the_install_code_stays_when_a_device_connects(browser, server):
    """正在给 iPad 看安装页的二维码时名单变了：还是安装页，说明也还是安装的那句。"""
    mac = native_mac(browser, server.port)
    panel = open_devices(mac)
    panel.locator('button:has-text("在 iPad 上安装白板")').click()
    remote_ipad(browser, server.port)
    mac.bring_to_front()
    mac.wait_for_selector('.notice:has-text("iPad 已连接")')
    assert re.sub(r"\s+", " ", panel.locator(".pair-how").inner_text()) == "使用 iPad 相机扫码"
    assert panel.locator(".connect-qr").get_attribute("src").endswith("%2Fipad")
    panel.locator('button:has-text("扫码连接白板")').wait_for()


# ------------------------------------------------------------------- 缩放菜单


def test_the_zoom_menu_hangs_centered_under_the_percentage(browser, server):
    mac = open_mac(browser, server.port)
    mac.click(".zoom-val")
    menu = mac.wait_for_selector('.menu[aria-label="缩放"]')
    mac.wait_for_function(QUIET)
    b, m = box(mac, ".zoom-val"), menu.bounding_box()
    assert abs((m["x"] + m["width"] / 2) - (b["x"] + b["width"] / 2)) < 1
    assert abs(m["y"] - (b["y"] + b["height"] + 6)) < 1
    assert round(m["width"]) == 168
    assert {round(row.bounding_box()["height"]) for row in mac.locator(".menu .menu-item").all()} == {24}
    origin = menu.evaluate("(n) => parseFloat(getComputedStyle(n).transformOrigin)")
    assert abs(m["x"] + origin - (b["x"] + b["width"] / 2)) < 1


@pytest.mark.parametrize("button,label", [(".zoom-val", "缩放"), ('#props button[aria-label^="字号"]', "字号")])
def test_a_second_click_on_the_button_closes_its_menu(browser, server, button, label):
    """再点一次按钮就收起，不是关了马上又弹出来。"""
    mac = open_mac(browser, server.port)
    mac.keyboard.press("t")
    mac.click(button)
    mac.wait_for_selector(f'.menu[aria-label="{label}"]')
    mac.click(button)
    mac.wait_for_selector(".menu", state="detached")
    mac.click(button)
    mac.wait_for_selector(f'.menu[aria-label="{label}"]')
    mac.mouse.click(400, 600)
    mac.wait_for_selector(".menu", state="detached")


# ------------------------------------------------------------------- 触摸设备不变


def test_the_ipad_panels_keep_their_own_look(browser, make_server, monkeypatch):
    # 面板随电脑名变宽，跑测试的机器叫什么都有
    monkeypatch.setattr("inksync.netinfo.local_hostname", lambda: "MacBook.local")
    server = make_server()
    ipad = new_page(browser, user_agent=IPAD_UA, touch=True)
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    ipad.tap("#status")
    ipad.wait_for_selector(".panel-status >> text=MacBook")
    ipad.wait_for_function(QUIET)
    corner, panel = box(ipad, "#topleft"), box(ipad, ".panel-status")
    assert round(panel["width"]) == 264  # 配对的设计稿（032）里的宽度，内容长才更宽
    assert abs(panel["x"] - corner["x"]) < 1
