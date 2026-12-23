"""文字（docs/backlog/023-text-editing.md）：对角拖出文字框、打字、改字、同步、撤销。

黑盒测试：像用户一样在工具栏选「文字」（或按 T），在白板上拖、点、打字，看屏幕上的编辑器、
另一台设备上同步过去的文字框（白板状态里的数据）。
"""

from __future__ import annotations

import base64
import io

import pytest

from e2e.support import (
    IPAD_UA,
    app_constant,
    draw,
    enable_pk_picker,
    finger_hold,
    new_page,
    open_mac,
    open_pages,
    open_touch,
    pencil_stroke,
    stroke_count,
    wait_online,
    wait_page_ms,
    wait_strokes,
)

TEXT_MAC = '#toolbar button[aria-label="文字"]'
STRIP = "#props"  # Mac 工具下面的选项条
EDITOR = "#ui .text-editor"

TEXTS = "() => whiteboard.state.strokes.filter((s) => s.tool === 'text').map((s) => ({x: s.x, p: s.p, fs: s.fs, b: s.b || null, br: s.br || null}))"


def texts(page):
    return page.evaluate(TEXTS)


def wait_text(page, want, timeout=4000):
    """等到白板上有一个文字框的字是 ``want``。"""
    page.wait_for_function(
        f"(want) => ({TEXTS})().some((t) => t.x === want)",
        arg=want,
        timeout=timeout,
    )


def drag(page, start, end, steps=8):
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=steps)
    page.mouse.up()


def scale(page):
    return page.evaluate("() => whiteboard.viewport.scale")


def world(page, x, y):
    return page.evaluate("([x, y]) => whiteboard.toWorld(x, y)", [x, y])


@pytest.mark.webkit
def test_drag_a_box_type_and_it_appears_on_the_other_device(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (620, 320))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("牛顿第二定律")
    wait_text(other, "牛顿第二定律")  # 边打边同步
    mac.mouse.click(900, 600)  # 点别处结束
    mac.wait_for_selector(EDITOR, state="hidden")
    [box] = texts(other)
    x0, y0 = world(mac, 300, 200)
    x1, y1 = world(mac, 620, 320)
    assert abs(box["p"][0] - x0) < 1 and abs(box["p"][1] - y0) < 1
    assert abs(box["p"][3] - x1) < 1 and abs(box["p"][4] - y1) < 1


def test_the_t_key_picks_text_and_a_click_types_without_a_box(browser, server):
    """点一下就打字（照 Excalidraw）：只有光标、不画框，字往右长，回车才换行。"""
    mac, other = open_pages(browser, server.port)
    mac.mouse.move(500, 400)
    mac.keyboard.press("t")
    assert mac.get_attribute(TEXT_MAC, "aria-checked") == "true"
    mac.mouse.click(400, 300)
    mac.wait_for_selector(EDITOR, state="visible")
    assert mac.is_hidden("#ui .text-frame")  # 编辑中没有框
    line = "物体的加速度与所受合力成正比，与质量成反比，加速度的方向与合力的方向相同"
    mac.keyboard.type(line)
    mac.keyboard.press("Enter")
    mac.keyboard.type("F = ma")
    mac.keyboard.press("Escape")
    wait_text(other, line + "\nF = ma")
    [box] = texts(other)
    assert box["br"] is None  # 只在回车处换行
    width = box["p"][3] - box["p"][0]
    assert width > 25 * box["fs"]  # 一长行没有被框住，框跟着字变宽
    height = box["p"][4] - box["p"][1]
    assert 2 * box["fs"] < height < 4 * box["fs"]  # 两行高
    # 字的开头就在点的地方
    x0, _ = world(mac, 400, 300)
    assert abs(box["p"][0] + 0.4 * box["fs"] - x0) < 1
    # 在空白处字在屏幕上大约 17 点
    assert 14 <= box["fs"] * scale(mac) <= 20


def test_an_empty_box_is_not_kept_and_leaves_nothing_to_undo(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(EDITOR, state="hidden")
    assert texts(mac) == [] and texts(other) == []
    assert mac.get_attribute('#historybar button[aria-label="撤销"]', "disabled") is not None


def test_undo_removes_a_new_box_in_one_step_and_redo_brings_it_back(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("第一行")
    mac.keyboard.press("Enter")
    mac.keyboard.type("第二行")
    mac.keyboard.press("Escape")
    wait_text(other, "第一行\n第二行")
    mac.keyboard.press("Meta+z")
    wait_strokes(other, 0)
    mac.keyboard.press("Meta+Shift+z")
    wait_text(other, "第一行\n第二行")


def test_click_a_box_to_change_its_text_and_undo_goes_back_to_before(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("加速度")
    mac.keyboard.press("Escape")
    wait_text(other, "加速度")
    mac.mouse.dblclick(560, 260)  # 点两下：接着改，光标在点的地方（这里在字的后面）
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("End")
    mac.keyboard.type("与合力成正比")
    mac.keyboard.press("Escape")
    wait_text(other, "加速度与合力成正比")
    assert len(texts(other)) == 1
    mac.keyboard.press("Meta+z")
    wait_text(other, "加速度")


def test_one_click_selects_a_finished_box_and_two_clicks_edit_it(browser, server):
    """写完之后点一下框：只选中（边框、圆点、选项条上的删除），可以直接拖；点两下才进入编辑（用户 2026-12-13）。"""
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    mac.mouse.click(400, 300)
    mac.keyboard.type("加速度")
    mac.mouse.click(900, 650)  # 点别处结束，不选中
    mac.wait_for_selector(EDITOR, state="hidden")
    wait_text(other, "加速度")
    mac.wait_for_selector("#ui .text-selection", state="hidden")
    x0, y0, x1, y1 = box_on_screen(mac)
    middle = ((x0 + x1) / 2, (y0 + y1) / 2)
    mac.mouse.click(*middle)
    mac.wait_for_selector("#ui .text-selection", state="visible")
    assert mac.is_hidden(EDITOR), "点一下不进入编辑"
    assert mac.is_visible(f'{STRIP} button[aria-label="删除"]')
    # 选中之后过一会儿再点一下，还是选中，不进入编辑
    wait_page_ms(mac, 500)  # 超过算点两下的间隔（text-tool.js 的 DOUBLE_TAP_MS，400 毫秒）
    mac.mouse.click(*middle)
    assert mac.is_hidden(EDITOR)  # 进入编辑是松手时同步做的，click 返回时已经见分晓
    # 没选中的框也能按住直接拖走
    mac.mouse.click(900, 650)
    mac.wait_for_selector("#ui .text-selection", state="hidden")
    before = texts(other)[0]["p"][0]
    drag(mac, middle, (middle[0] + 120, middle[1]))
    other.wait_for_function(
        "(want) => Math.abs(whiteboard.state.strokes[0].p[0] - want) < 1", arg=before + 120 / scale(mac)
    )
    assert mac.is_hidden(EDITOR)
    # 点两下进入编辑
    x0, y0, x1, y1 = box_on_screen(mac)
    mac.mouse.dblclick((x0 + x1) / 2, (y0 + y1) / 2)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("ControlOrMeta+ArrowRight")  # Mac 上 End 键只滚动，不移动光标
    mac.keyboard.type("a")
    mac.keyboard.press("Escape")
    wait_text(other, "加速度a")


def test_long_text_wraps_inside_the_box_and_the_box_grows_down(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (460, 240))
    mac.keyboard.type("物体的加速度与所受合力成正比，与质量成反比，加速度的方向与合力的方向相同")
    mac.keyboard.press("Escape")
    wait_text(other, "物体的加速度与所受合力成正比，与质量成反比，加速度的方向与合力的方向相同")
    [box] = texts(other)
    assert box["br"], "长的一行要在框里换行"
    drawn_bottom = world(mac, 460, 240)[1]
    grown = other.evaluate(
        "() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); return whiteboard.strokeBBox(s).y1; }"
    )
    assert grown > drawn_bottom + box["fs"]  # 字多了框往下长，不裁字


def test_a_box_being_edited_on_one_device_cannot_be_edited_on_another(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("实验结论")
    wait_text(other, "实验结论")
    other.tap(TEXT_MAC)
    # 另一台设备上这个框标着谁在改；点它不进入编辑
    other.wait_for_selector("#ui .text-lock:has-text('正在编辑')")
    x0, y0, x1, y1 = other.evaluate(
        "() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); const b = whiteboard.strokeBBox(s); "
        "const [a, c] = [whiteboard.viewport.toScreen(b.x0, b.y0), whiteboard.viewport.toScreen(b.x1, b.y1)]; "
        "const r = document.getElementById('stage').getBoundingClientRect(); return [a[0] + r.left, a[1] + r.top, c[0] + r.left, c[1] + r.top]; }"
    )
    other.touchscreen.tap((x0 + x1) / 2, (y0 + y1) / 2)  # 点两下想改字
    other.touchscreen.tap((x0 + x1) / 2, (y0 + y1) / 2)
    other.wait_for_selector(".notice:has-text('正在编辑这个文字框')")
    assert other.is_hidden(EDITOR)
    # Mac 改完之后就能改了
    mac.keyboard.press("Escape")
    other.wait_for_selector("#ui .text-lock", state="detached")
    other.touchscreen.tap((x0 + x1) / 2, (y0 + y1) / 2)
    other.touchscreen.tap((x0 + x1) / 2, (y0 + y1) / 2)
    other.wait_for_selector(EDITOR, state="visible")


def test_pinyin_still_being_composed_is_not_sent_to_other_devices(browser, server):
    mac, other = open_pages(browser, server.port)
    # 另一台设备把收到的每一版字都记下来
    other.evaluate(
        "() => { window.__seen = []; whiteboard.on('change', () => { for (const s of whiteboard.state.strokes) "
        "if (s.tool === 'text') window.__seen.push(s.x); }); }"
    )
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type("答：")
    wait_text(other, "答：")
    cdp = mac.context.new_cdp_session(mac)
    for typed in ("n", "ni", "niu"):
        cdp.send("Input.imeSetComposition", {"text": typed, "selectionStart": len(typed), "selectionEnd": len(typed)})
    # 组字停在 niu 上超过一次同步的间隔：这时候要是会发，就已经发出去了
    wait_page_ms(mac, 2 * app_constant("whiteboard/web/static/js/text-tool.js", "SYNC_MS"))
    cdp.send("Input.insertText", {"text": "牛"})
    wait_text(other, "答：牛")
    seen = other.evaluate("() => window.__seen")
    assert not any("n" in text for text in seen), seen
    mac.keyboard.press("Escape")
    # 整次输入撤销一步
    mac.keyboard.press("Meta+z")
    other.wait_for_function("() => !whiteboard.state.strokes.some((s) => s.tool === 'text')")


# ------------------------------------------------------------------ 选中、挪、改大小、格式条

SELECTION = "#ui .text-selection"
BAR = "#ui .text-format"


def box_on_screen(page):
    """第一个文字框（含往下长的部分）在屏幕上的 [x0, y0, x1, y1]。"""
    return page.evaluate(
        "() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); const b = whiteboard.strokeBBox(s); "
        "const [a, c] = [whiteboard.viewport.toScreen(b.x0, b.y0), whiteboard.viewport.toScreen(b.x1, b.y1)]; "
        "const r = document.getElementById('stage').getBoundingClientRect(); return [a[0] + r.left, a[1] + r.top, c[0] + r.left, c[1] + r.top]; }"
    )


def pen_drag(page, start, end, steps=8):
    """触摸设备上用 Pencil 拖。"""
    draw(
        page,
        [
            (start[0] + (end[0] - start[0]) * i / steps, start[1] + (end[1] - start[1]) * i / steps)
            for i in range(steps + 1)
        ],
    )


def typed_box(mac, other, text="牛顿第二定律", start=(300, 200), end=(600, 300), pull=drag):
    """拖一个框、打字、按 Esc：框留在选中的样子。触摸设备上 ``pull`` 用 :func:`pen_drag`。"""
    mac.click(TEXT_MAC)
    pull(mac, start, end)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type(text)
    mac.keyboard.press("Escape")
    wait_text(other, text)
    mac.wait_for_selector(SELECTION, state="visible")


def test_escape_leaves_the_box_selected_with_eight_handles_and_the_format_bar(browser, server):
    """触摸设备（Mac 上的样子在 test_mac_select.py）。"""
    other, tablet = open_pages(browser, server.port)
    typed_box(tablet, other, pull=pen_drag)
    assert tablet.locator(f"{SELECTION} .text-handle:visible").count() == 8
    bar = tablet.locator(BAR).bounding_box()
    x0, y0, _, _ = box_on_screen(tablet)
    assert bar["y"] + bar["height"] <= y0  # 格式条在框的上方
    assert abs(bar["x"] - x0) < 2
    assert tablet.locator(f"{BAR} .tf-number").inner_text() == str(round(texts(tablet)[0]["fs"]))
    draw(tablet, [(900, 650)])  # 点空白处：取消选中，不新建
    tablet.wait_for_selector(SELECTION, state="hidden")
    assert tablet.is_hidden(BAR) and len(texts(tablet)) == 1


def test_drag_a_box_to_move_it_and_undo_puts_it_back(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    before = texts(other)[0]["p"]
    drag(mac, (450, 215), (550, 415))
    k = 1 / scale(mac)
    other.wait_for_function(
        "(want) => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); return s && Math.abs(s.p[1] - want) < 1; }",
        arg=before[1] + 200 * k,
    )
    after = texts(other)[0]["p"]
    assert abs(after[0] - (before[0] + 100 * k)) < 1
    assert texts(other)[0]["x"] == "牛顿第二定律"
    mac.keyboard.press("Meta+z")
    other.wait_for_function(
        "(want) => Math.abs(whiteboard.state.strokes.find((s) => s.tool === 'text').p[1] - want) < 1", arg=before[1]
    )


def test_corner_resizes_like_a_window_and_keeps_the_type_size(browser, server):
    """触摸设备上拖角是改框的大小（Mac 上拖角连字一起放大，见 test_mac_select.py）。"""
    other, tablet = open_pages(browser, server.port)
    typed_box(tablet, other, "物体的加速度与所受合力成正比，与质量成反比", pull=pen_drag)
    fs = texts(other)[0]["fs"]
    x0, y0, x1, y1 = box_on_screen(tablet)
    pen_drag(tablet, (x1, y1), (x1 - 150, y1 + 120))
    other.wait_for_function(
        "(w) => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); return s.p[3] - s.p[0] < w; }",
        arg=(x1 - x0 - 100) / scale(tablet),
    )
    box = texts(other)[0]
    assert box["fs"] == fs  # 字号不变
    assert box["br"], "变窄之后重新换行"
    assert box["p"][4] - box["p"][1] > (y1 - y0) / scale(tablet)  # 也变高了


def test_the_bottom_edge_cannot_go_above_the_last_line(browser, server):
    other, tablet = open_pages(browser, server.port)
    typed_box(tablet, other, "第一行\n第二行\n第三行", start=(300, 200), end=(600, 420), pull=pen_drag)
    x0, y0, x1, y1 = box_on_screen(tablet)
    pen_drag(tablet, ((x0 + x1) / 2, y1), ((x0 + x1) / 2, y0 + 10))
    other.wait_for_function(
        "(h) => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); return s.p[4] - s.p[1] < h; }",
        arg=(y1 - y0) / scale(tablet) - 1,
    )
    box = texts(other)[0]
    assert box["p"][4] - box["p"][1] >= 3 * 1.4 * box["fs"]  # 三行字还装得下


def test_the_format_bar_changes_size_colour_and_bold(browser, server):
    """触摸设备：框上方的格式条（Mac 上这些在选项条里，见 test_mac_select.py）。"""
    other, tablet = open_pages(browser, server.port)
    typed_box(tablet, other, "加速度", pull=pen_drag)
    fs = texts(other)[0]["fs"]
    tablet.click(f"{BAR} .tf-size")
    items = tablet.locator("#ui .text-format-menu [role=menuitemradio]")
    assert items.count() == 4
    items.nth(2).click()  # 大那一档
    other.wait_for_function("(fs) => whiteboard.state.strokes[0].fs > fs * 1.4", arg=fs)
    tablet.click(f"{BAR} .tf-color")
    tablet.click('#ui .text-format-menu [aria-label="红色"]')
    other.wait_for_function("() => whiteboard.state.strokes[0].color === '#ff3b30'")
    tablet.click(f"{BAR} .tf-bold")
    other.wait_for_function("() => JSON.stringify(whiteboard.state.strokes[0].b) === '[0,3]'")
    assert tablet.get_attribute(f"{BAR} .tf-bold", "aria-pressed") == "true"
    # 下一次新建的框用上次选的大小和颜色
    draw(tablet, [(900, 650)])
    draw(tablet, [(400, 600)])
    tablet.keyboard.type("F")
    tablet.keyboard.press("Escape")
    wait_text(other, "F")
    new = [t for t in texts(other) if t["x"] == "F"][0]
    assert new["fs"] > fs * 1.4
    assert other.evaluate("() => whiteboard.state.strokes.find((s) => s.x === 'F').color") == "#ff3b30"


def test_bold_while_typing_applies_to_the_selected_words_only(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    mac.mouse.click(400, 300)
    mac.keyboard.type("牛顿第二定律：F = ma")
    for _ in range(8):
        mac.keyboard.press("Shift+ArrowLeft")
    mac.keyboard.press("Meta+b")
    mac.keyboard.press("Escape")
    other.wait_for_function("() => JSON.stringify((whiteboard.state.strokes[0] || {}).b) === '[5,13]'")


def test_delete_removes_a_selected_box_and_undo_brings_it_back(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    mac.keyboard.press("Backspace")
    wait_strokes(other, 0)
    mac.keyboard.press("Meta+z")
    wait_text(other, "牛顿第二定律")


def test_the_lasso_picks_up_text_boxes_with_ink_and_moves_them(browser, server):
    mac, other = open_pages(browser, server.port)
    drag(mac, (320, 270), (500, 290))  # 字下面画一道
    typed_box(mac, other, "受力分析")
    before = texts(other)[0]["p"]
    mac.click('#toolbar button[aria-label="选择"]')
    ring = [(260, 180), (640, 180), (640, 330), (260, 330), (260, 180)]
    mac.mouse.move(*ring[0])
    mac.mouse.down()
    for point in ring[1:]:
        mac.mouse.move(*point, steps=4)
    mac.mouse.up()
    mac.wait_for_selector("#ui .lasso-outline", state="visible")
    drag(mac, (450, 230), (450, 430))
    other.wait_for_function(
        "(want) => Math.abs(whiteboard.state.strokes.find((s) => s.tool === 'text').p[1] - want) < 1",
        arg=before[1] + 200 / scale(mac),
    )
    assert texts(other)[0]["x"] == "受力分析"
    line = other.evaluate("() => whiteboard.state.strokes.find((s) => s.tool !== 'text').p[1]")
    assert line > before[1] + 200 / scale(mac)  # 那一道也跟着挪了


# ------------------------------------------------------------------ 默认字号、颜色从周围来

DROP_FILE = """([name, type, base64]) => {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, { type }));
  for (const kind of ["dragover", "drop"]) {
    window.dispatchEvent(new DragEvent(kind, { dataTransfer: data, bubbles: true, cancelable: true }));
  }
}"""


def text_pdf(font_size=11, size=(595, 842)):
    """一页有文字层的 PDF：一行标题，十行正文（字号 ``font_size``）。"""
    ops = ["BT", f"/F1 20 Tf 1 0 0 1 72 {size[1] - 72} Tm (Title) Tj"]
    for i in range(10):
        ops.append(f"/F1 {font_size} Tf 1 0 0 1 72 {size[1] - 120 - i * font_size * 1.6} Tm (Body line {i}) Tj")
    ops.append("ET")
    stream = "\n".join(ops).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


def drop(page, name, kind, data):
    before = page.evaluate("() => whiteboard.state.id")
    page.evaluate(DROP_FILE, [name, kind, base64.b64encode(data).decode()])
    page.wait_for_function(
        "(was) => whiteboard.state.id !== was && !!(whiteboard.state.meta.data || {}).doc", arg=before, timeout=20000
    )


def page_middle(page):
    """把第一页的中间滚到屏幕中间，返回它的窗口坐标。"""
    return page.evaluate(
        """() => {
          const layer = whiteboard.state.layers.find((l) => l.sheet);
          const x = layer.x + layer.width / 2;
          const y = layer.y + (layer.height || layer.width) / 2;
          const v = whiteboard.viewport;
          v.x = whiteboard.renderer.viewW / 2 - x * v.scale;
          v.y = whiteboard.renderer.viewH / 2 - y * v.scale;
          whiteboard.renderer.requestFull();
          whiteboard.emit("view");
          const rect = whiteboard.input.stage.getBoundingClientRect();
          return [rect.left + whiteboard.renderer.viewW / 2, rect.top + whiteboard.renderer.viewH / 2];
        }"""
    )


def type_at(page, x, y, text):
    page.mouse.click(x, y)
    page.wait_for_selector(EDITOR, state="visible")
    page.keyboard.type(text)
    page.keyboard.press("Escape")


def test_text_below_a_box_continues_with_its_size_and_colour(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other, "第一点", start=(300, 200), end=(600, 260))
    mac.click(f'{STRIP} button[aria-label^="字号"]')
    mac.locator("[role=menu] [role=menuitemradio]").nth(3).click()
    mac.click(f'{STRIP} [aria-label="蓝色"]')
    other.wait_for_function("() => whiteboard.state.strokes[0].color === '#007aff'")
    first = texts(other)[0]
    mac.mouse.click(900, 650)  # 取消选中
    _, _, _, y1 = box_on_screen(mac)
    type_at(mac, 320, y1 + 12, "第二点")
    wait_text(other, "第二点")
    second = [t for t in texts(other) if t["x"] == "第二点"][0]
    assert second["fs"] == first["fs"]
    assert other.evaluate("() => whiteboard.state.strokes.find((s) => s.x === '第二点').color") == "#007aff"


def test_text_on_a_pdf_page_matches_the_body_text(browser, server):
    mac, other = open_pages(browser, server.port)
    drop(mac, "讲义.pdf", "application/pdf", text_pdf(11))
    mac.click(TEXT_MAC)
    x, y = page_middle(mac)
    mac.wait_for_function("() => { const t = whiteboard.text; return t.docSizes && t.docSizes.sizes; }")
    type_at(mac, x, y, "答：")
    wait_text(other, "答：")
    assert texts(other)[0]["fs"] == 11


def test_text_next_to_handwriting_matches_its_height(browser, server):
    mac, other = open_pages(browser, server.port)
    # 五个手写的「字」，每个大约 40 个单位高
    k = 1 / scale(mac)
    for i in range(5):
        left = 300 + i * 50
        draw_points = [(left, 300), (left + 20, 340), (left + 30, 300), (left + 10, 330)]
        mac.mouse.move(*draw_points[0])
        mac.mouse.down()
        for point in draw_points[1:]:
            mac.mouse.move(*point, steps=3)
        mac.mouse.up()
    wait_strokes(other, 5)
    mac.click(TEXT_MAC)
    type_at(mac, 560, 320, "x")
    wait_text(other, "x")
    fs = texts(other)[0]["fs"]
    assert 30 * k <= fs <= 46 * k


def test_zooming_in_makes_new_text_smaller_on_the_board_but_the_same_on_screen(browser, server):
    mac, other = open_pages(browser, server.port)
    mac.evaluate("() => { whiteboard.zoom(2); }")
    mac.click(TEXT_MAC)
    type_at(mac, 500, 400, "小")
    wait_text(other, "小")
    fs = texts(other)[0]["fs"]
    assert 14 <= fs * scale(mac) <= 20


def test_new_text_on_a_dark_page_is_white(browser, server):
    from PIL import Image

    mac, other = open_pages(browser, server.port)
    buffer = io.BytesIO()
    Image.new("RGB", (1200, 800), (24, 32, 48)).save(buffer, "PNG")
    drop(mac, "幻灯片.png", "image/png", buffer.getvalue())
    mac.click(TEXT_MAC)
    x, y = page_middle(mac)
    mac.wait_for_function(
        "([x, y]) => { const c = whiteboard.renderer.base; const r = c.width / whiteboard.renderer.viewW; "
        "const s = whiteboard.input.stage.getBoundingClientRect(); "
        "const d = c.getContext('2d').getImageData(Math.round((x - s.left) * r), Math.round((y - s.top) * r), 1, 1).data; "
        "return d[0] < 80 && d[2] < 100; }",
        arg=[x, y],
    )  # 页面图片画出来了
    type_at(mac, x, y, "标题")
    wait_text(other, "标题")
    assert other.evaluate("() => whiteboard.state.strokes[0].color") == "#ffffff"


# ------------------------------------------------------------------- iPad

TEXT_PK = '#pk-host button[aria-label="文字"]'


def test_the_ipad_picker_has_text_after_the_lasso_and_a_pencil_tap_starts_typing(browser, server):
    mac, ipad = open_pages(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    order = ipad.evaluate(
        """() => ['套索', '文字', '尺子'].map((t) => {
             const r = document.querySelector(`#pk-host button[title="${t}"]`).getBoundingClientRect();
             return r.left + r.width / 2;
           })"""
    )
    assert order == sorted(order)
    # 长条长了一格，所有按钮都还在长条里
    inside = ipad.evaluate(
        """() => { const bar = document.querySelector('#pk-host .pk-bar').getBoundingClientRect();
             return [...document.querySelectorAll('#pk-host .pk-bar > .pk-el')].every((n) => {
               const r = n.getBoundingClientRect();
               return r.width === 0 || (r.left >= bar.left - 1 && r.right <= bar.right + 1); }); }"""
    )
    assert inside
    ipad.click(TEXT_PK)
    assert ipad.get_attribute(TEXT_PK, "aria-pressed") == "true"
    pencil_stroke(ipad, [(400, 300)])  # Pencil 点一下
    ipad.wait_for_selector(EDITOR, state="visible")
    ipad.keyboard.type("加速度")
    ipad.keyboard.press("Escape")
    wait_text(mac, "加速度")


def test_the_text_being_typed_stays_above_the_ipad_keyboard(browser, server):
    """屏幕键盘弹出来，可见区域变矮：正在打的字跟着往上挪，不被键盘挡住。"""
    ipad = open_touch(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    ipad.click(TEXT_PK)
    pencil_stroke(ipad, [(400, 620)])
    ipad.wait_for_selector(EDITOR, state="visible")
    ipad.keyboard.type("第一行")
    size = ipad.viewport_size
    ipad.set_viewport_size({"width": size["width"], "height": size["height"] - 380})  # 键盘占掉下面一截
    ipad.wait_for_function(
        f"() => document.querySelector('{EDITOR}').getBoundingClientRect().bottom <= window.visualViewport.height - 15"
    )
    ipad.keyboard.press("Enter")
    ipad.keyboard.type("第二行")
    ipad.keyboard.press("Enter")
    ipad.keyboard.type("第三行")  # 字往下长，还是在键盘上面
    ipad.wait_for_function(
        f"() => document.querySelector('{EDITOR}').getBoundingClientRect().bottom <= window.visualViewport.height - 15"
    )


def test_pencil_writing_inside_the_box_goes_to_the_box_not_the_board(browser, server):
    """iPad 的随手写（Scribble）把 Pencil 在输入框里写的字转成文字：编辑中的框上 Pencil 不能画成笔迹，
    也不能结束编辑。系统怎么认字测不了（写进发版检查表），这里看笔交没交给框。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    ipad.click(TEXT_PK)
    drag_pencil = [(300, 300), (700, 420)]
    pencil_stroke(ipad, drag_pencil)
    ipad.wait_for_selector(EDITOR, state="visible")
    ipad.keyboard.type("力")
    box = ipad.locator(EDITOR).bounding_box()
    y = box["y"] + box["height"] / 2
    pencil_stroke(ipad, [(box["x"] + 60 + 8 * i, y + (6 if i % 2 else -6)) for i in range(12)])
    assert ipad.is_visible(EDITOR)
    ipad.keyboard.type("学")
    ipad.keyboard.press("Escape")
    wait_text(mac, "力学")
    assert mac.evaluate("() => whiteboard.state.strokes.filter((s) => s.tool !== 'text').length") == 0


# ------------------------------------------------------------------- 编辑器里垫着的换行


def test_a_line_break_at_the_end_adds_one_line_not_two(browser, server):
    """行尾回车之后浏览器在编辑器里多垫一个换行让光标有地方放，它不是字：框只多一行，
    写完之后底边能拖到最后一行下面（用户 2026-12-13 截图：框多卡一行、拖不上去）。"""
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    mac.mouse.click(400, 300)
    mac.keyboard.type("hello")
    mac.keyboard.press("Enter")
    mac.keyboard.type("fjksaldkdald")
    mac.keyboard.press("Enter")
    mac.keyboard.press("Escape")
    wait_text(other, "hello\nfjksaldkdald\n")  # 看到的三行：hello、fjksaldkdald、一个空行
    box = texts(other)[0]
    height = box["p"][4] - box["p"][1]
    assert abs(height - (3 * 1.4 + 0.6) * box["fs"]) < 1
    # 重新打开：最后那个空行还在，再结束也不多出来
    x0, y0, x1, y1 = box_on_screen(mac)
    mac.mouse.dblclick(x0 + 20, y0 + 12)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("Escape")
    assert texts(mac)[0]["x"] == "hello\nfjksaldkdald\n"


@pytest.mark.webkit
def test_the_editor_ignores_the_placeholder_break_webkit_puts_inside_a_span(browser, server):
    """WebKit 把垫着的 <br> 放进最后一个 span、b 里面；Chromium 在 pre-wrap 里垫一个 "\\n"。"""
    mac = open_mac(browser, server.port)
    read = """(html) => import('/static/js/text-tool.js').then((m) => {
        const div = document.createElement('div'); div.innerHTML = html; return m.readEditor(div); })"""
    cases = {
        "<span>hello<br>fjk<br></span>": ("hello\nfjk", []),
        "<span>hello<br>fjk</span><b>粗<br></b>": ("hello\nfjk粗", [9, 10]),
        "hello\n\n": ("hello\n", []),
        "hello\nfjk": ("hello\nfjk", []),
        "<span>a</span><br><br>": ("a\n", []),
        "<div>a</div><div><br></div>": ("a\n", []),
    }
    for html, (text, bold) in cases.items():
        got = mac.evaluate(read, html)
        assert (got["text"], got["bold"]) == (text, bold), html


# 文字框在屏幕上画出来的深色像素数（只数框里那一块）
INK_IN_BOX = """() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text'); if (!s) return -1;
  const b = whiteboard.strokeBBox(s); const c = document.getElementById('base');
  const k = c.width / c.getBoundingClientRect().width;
  const [a, z] = [whiteboard.viewport.toScreen(b.x0, b.y0), whiteboard.viewport.toScreen(b.x1, b.y1)];
  const d = c.getContext('2d').getImageData(Math.round(a[0] * k), Math.round(a[1] * k),
    Math.max(1, Math.round((z[0] - a[0]) * k)), Math.max(1, Math.round((z[1] - a[1]) * k))).data;
  let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] < 300 && d[i + 3] > 200) n++;
  return n; }"""


@pytest.mark.webkit
def test_a_device_that_opens_the_board_later_draws_the_text_already_on_it(browser, server):
    """Mac 上写好的字，iPad 后打开这块白板也要画出来（用户 2026-12-13：iPad 启动之前就有的文字框不显示）。
    只看数据到了不够，要看屏幕上画出来了。"""
    mac = open_mac(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("牛顿第二定律")
    mac.keyboard.press("Escape")
    mac.mouse.click(900, 650)
    mac.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    on_mac = mac.evaluate(INK_IN_BOX)
    assert on_mac > 100
    ipad = open_touch(browser, server.port, picker=True)
    ipad.wait_for_function("() => whiteboard.state.strokes.some((s) => s.tool === 'text')")
    ipad.evaluate(
        "() => { const s = whiteboard.state.strokes[0]; const v = whiteboard.viewport;"
        " v.x = 200 - s.p[0] * v.scale; v.y = 200 - s.p[1] * v.scale; whiteboard.renderer.requestFull(); }"
    )
    ipad.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    assert ipad.evaluate(INK_IN_BOX) > on_mac * 0.5


def test_a_text_box_that_did_not_draw_is_reported_to_the_mac(browser, server):
    """iPad 上先有的文字框不显示，模拟器重现不出来（用户 2026-12-13）：页面自己查出没画出来的框，送进 Mac 的日志。
    灰盒：用 setHidden 让它画不出来，这是测试才有的入口。"""
    mac = open_mac(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("牛顿第二定律")
    mac.keyboard.press("Escape")
    mac.mouse.click(900, 650)
    mac.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    # 画出来的时候不报
    assert mac.evaluate("() => whiteboard.text.auditDrawn()") == []
    with mac.expect_request(
        lambda r: r.url.endswith("/api/debug") and "没画出来" in (r.post_data or ""), timeout=5000
    ) as sent:
        mac.evaluate(
            "() => { const s = whiteboard.state.strokes.find((s) => s.tool === 'text');"
            " whiteboard.renderer.setHidden([s.id]); whiteboard.renderer.requestFull(); }"
        )
        mac.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
        missing = mac.evaluate("() => whiteboard.text.auditDrawn()")
    assert len(missing) == 1
    body = sent.value.post_data
    assert '"missing":1' in body and '"len":6' in body


TEXT_SWITCH = '.panel-settings [role="switch"][aria-label="文字工具"]'


def test_board_settings_turn_the_text_tool_off_and_the_text_stays(browser, server):
    """用户 2026-12-13：加一个开关可以关掉文字编辑，日常用的时候防止出 bug。每台设备自己开关、记住；
    关掉后没有「文字」按钮、T 键不管用、点字什么也不发生，已有的字照常显示、照常同步。"""
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    drag(mac, (300, 200), (600, 300))
    mac.keyboard.type("牛顿第二定律")
    mac.keyboard.press("Escape")
    mac.click('#topbar button[aria-label="白板设置"]')
    assert mac.is_checked(TEXT_SWITCH)  # 默认打开
    mac.click(TEXT_SWITCH)
    mac.keyboard.press("Escape")
    # 正在用文字工具：换回钢笔，「文字」按钮不见了
    mac.wait_for_selector(TEXT_MAC, state="hidden")
    assert mac.evaluate("() => whiteboard.tool.tool") == "pen"
    assert mac.locator(f'{STRIP} button[aria-label^="字号"]').count() == 0
    # T 键不管用
    mac.mouse.click(900, 650)
    mac.keyboard.press("t")
    assert mac.evaluate("() => whiteboard.tool.tool") == "pen"
    # 双击字不会编辑，字还在、照常画出来
    mac.mouse.dblclick(400, 230)
    assert mac.locator(EDITOR).count() == 0 or mac.locator(EDITOR).is_hidden()
    mac.wait_for_function("() => !whiteboard.renderer.fullDirty && !whiteboard.renderer.dirty")
    assert mac.evaluate(INK_IN_BOX) > 100
    # 另一台设备不受影响
    assert other.locator(TEXT_MAC).is_visible()
    # 这台设备记住：重新打开还是关着
    mac.reload()
    mac.wait_for_function("() => whiteboard.state.strokes.some((s) => s.tool === 'text')")
    assert mac.locator(TEXT_MAC).is_hidden()
    mac.click('#topbar button[aria-label="白板设置"]')
    assert not mac.is_checked(TEXT_SWITCH)
    mac.click(TEXT_SWITCH)
    mac.wait_for_selector(TEXT_MAC, state="visible")


def test_the_ipad_picker_turns_the_text_tool_off_and_closes_the_gap(browser, server):
    mac, ipad = open_pages(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    ipad.click(TEXT_PK)
    width = "() => document.querySelector('#pk-host .pk-bar').getBoundingClientRect().width"
    before = ipad.evaluate(width)
    ipad.click("#pk-host button[data-act='more']")
    row = ipad.locator("#pk-host .pk-pop [data-toggle='textTool']")
    assert row.locator(".pk-switch").get_attribute("aria-checked") == "true"
    row.click()
    ipad.wait_for_selector(TEXT_PK, state="hidden")
    assert ipad.evaluate("() => whiteboard.tool.tool") == "pen"
    # 那一格的空位收掉：长条和外面的胶囊都短了，尺子紧挨着套索
    after = ipad.evaluate(width)
    assert after < before - 30, (before, after)
    capsule = "() => document.querySelector('#pk-host .pk-picker').getBoundingClientRect().width"
    ipad.wait_for_function(f"() => Math.abs(({capsule})() - {after}) < 2")
    gap = ipad.evaluate(
        """() => ['套索', '尺子'].map((t) =>
             document.querySelector(`#pk-host button[title="${t}"]`).getBoundingClientRect().left)"""
    )
    assert 0 < gap[1] - gap[0] < 70, gap
    assert mac.locator(TEXT_MAC).is_visible()  # Mac 上不受影响


MENU_ITEM = '.menu-layer:not(.leaving) .menu-item:has(.menu-label:text-is("{}"))'


def test_the_trash_in_the_format_bar_deletes_a_selected_box(browser, server):
    """用户 2026-12-17：没有垃圾桶，只能选中再按 delete，鼠标一个人做不完。选中的框，格式条最后有删除；
    打字时没有。删了能撤销。
    触摸设备上的样子；Mac 上在选项条里，见 test_mac_select.py。"""
    other, tablet = open_pages(browser, server.port)
    typed_box(tablet, other, pull=pen_drag)
    trash = tablet.locator('.text-format button[aria-label="删除"]')
    assert trash.is_visible()
    trash.click()
    other.wait_for_function("() => !whiteboard.state.strokes.some((s) => s.tool === 'text')")
    tablet.keyboard.press("Meta+Z")
    wait_text(other, "牛顿第二定律")
    # 打字时格式条上没有删除
    tablet.click(TEXT_MAC)
    pen_drag(tablet, (300, 450), (600, 550))
    tablet.wait_for_selector(EDITOR, state="visible")
    tablet.keyboard.type("x")
    assert tablet.locator(".text-format").is_visible() and not trash.is_visible()


def test_right_click_on_text_offers_edit_copy_and_delete_with_any_tool(browser, server):
    """用户 2026-12-17：对一个文字右键删除，根本没有反应。拿着钢笔也能右键：编辑文字、剪切、拷贝、复制、删除。"""
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    mac.click('#toolbar button[aria-label="钢笔"]')
    x0, y0, x1, y1 = box_on_screen(mac)
    mac.mouse.click((x0 + x1) / 2, (y0 + y1) / 2, button="right")
    labels = mac.locator(".menu-layer:not(.leaving) .menu-item .menu-label").all_inner_texts()
    assert labels == ["编辑文字", "剪切", "拷贝", "复制", "删除"]
    # 复制：旁边多一个一样的框
    mac.click(MENU_ITEM.format("复制"))
    other.wait_for_function("() => whiteboard.state.strokes.filter((s) => s.tool === 'text').length === 2")
    # 删除
    mac.mouse.click((x0 + x1) / 2, (y0 + y1) / 2, button="right")
    mac.click(MENU_ITEM.format("删除"))
    other.wait_for_function("() => whiteboard.state.strokes.filter((s) => s.tool === 'text').length === 1")
    # 编辑文字：进入编辑，光标在框里
    x0, y0, x1, y1 = box_on_screen(mac)
    mac.mouse.click((x0 + x1) / 2, (y0 + y1) / 2, button="right")
    mac.click(MENU_ITEM.format("编辑文字"))
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.press("End")
    mac.keyboard.type("!")
    mac.keyboard.press("Escape")
    wait_text(other, "牛顿第二定律!")


def test_copy_a_box_with_command_c_and_paste_it(browser, server):
    mac, other = open_pages(browser, server.port)
    typed_box(mac, other)
    mac.keyboard.press("Meta+C")
    mac.click('#toolbar button[aria-label="选择"]')
    mac.mouse.move(700, 600)
    mac.keyboard.press("Meta+V")
    other.wait_for_function("() => whiteboard.state.strokes.filter((s) => s.tool === 'text').length === 2")


def test_right_click_on_text_on_a_document_page_shows_the_text_menu(browser, server):
    """文档板上右键点字，出的是文字的菜单，不是页面的菜单。"""
    mac, other = open_pages(browser, server.port)
    drop(mac, "讲义.pdf", "application/pdf", text_pdf(11))
    mac.click(TEXT_MAC)
    x, y = page_middle(mac)
    drag(mac, (x - 120, y - 30), (x + 120, y + 30))
    mac.keyboard.type("答案")
    mac.keyboard.press("Escape")
    wait_text(other, "答案")
    mac.mouse.click(x, y - 10, button="right")
    labels = mac.locator(".menu-layer:not(.leaving) .menu-item .menu-label").all_inner_texts()
    assert labels[0] == "编辑文字" and "删除" in labels, labels


def test_the_ipad_app_gets_scribble_only_while_a_box_is_edited(browser, server):
    """用户 2026-12-17：iPad 上写字时左下角冒出随手写的「字」。外壳只在编辑文字框时打开随手写：页面一打开就让外壳
    关掉，开始编辑时打开，结束编辑时再关上。外壳就是页面里多了一个 webkit.messageHandlers.whiteboard。"""
    ipad = new_page(browser, user_agent=IPAD_UA, touch=True)
    ipad.add_init_script(
        "window.__sent = []; window.webkit = { messageHandlers: { whiteboard: { postMessage: (m) => window.__sent.push(m.type) } } };"
    )
    ipad.goto(f"http://127.0.0.1:{server.port}/?role=ipad")
    wait_online(ipad)
    scribble = "() => window.__sent.filter((t) => t.startsWith('scribble'))"
    ipad.wait_for_function(f"() => ({scribble})().length > 0")
    assert ipad.evaluate(scribble) == ["scribbleOff"]
    enable_pk_picker(ipad)
    ipad.click(TEXT_PK)
    pencil_stroke(ipad, [(400, 300)])
    ipad.wait_for_selector(EDITOR, state="visible")
    ipad.wait_for_function(f"() => ({scribble})().at(-1) === 'scribbleOn'")
    ipad.keyboard.type("加速度")
    ipad.keyboard.press("Escape")
    ipad.wait_for_function(f"() => ({scribble})().at(-1) === 'scribbleOff'")


def test_tool_letters_type_into_a_text_box_instead_of_switching_tools(browser, server):
    """P M H E L T 切工具，但在文字框里打字时这些字母就是字。"""
    mac = open_mac(browser, server.port)
    mac.keyboard.press("t")
    mac.mouse.click(500, 400)
    mac.wait_for_selector(EDITOR)
    mac.keyboard.type("Help me plan")
    mac.keyboard.press("Escape")
    wait_text(mac, "Help me plan")
    assert mac.evaluate("() => whiteboard.tool.tool") == "text"


def test_a_finger_tap_selects_a_box_with_any_tool_and_its_trash_deletes_it(browser, server):
    """用户 2026-12-21：「当时说不用橡皮擦擦文字，但是你至少让手指能选中文字框和删除吧。」iPad 上拿着钢笔，
    手指点一下文字框就选中它，格式条最后的垃圾桶能删；点空白处取消选中，不新建框；之后 Pencil 照常写字。"""
    mac, ipad = open_pages(browser, server.port, picker=True)
    typed_box(mac, ipad)
    mac.mouse.click(900, 650)
    mac.wait_for_selector(SELECTION, state="hidden")
    assert ipad.evaluate("() => whiteboard.input.tool") != "text"
    x0, y0, x1, y1 = box_on_screen(ipad)
    finger_hold(ipad, (x0 + x1) / 2, (y0 + y1) / 2, 80)
    ipad.wait_for_selector(SELECTION, state="visible")
    finger_hold(ipad, 700, 650, 80)  # 点空白处：取消选中，也不新建框
    ipad.wait_for_selector(SELECTION, state="hidden")
    assert len(texts(ipad)) == 1
    finger_hold(ipad, (x0 + x1) / 2, (y0 + y1) / 2, 80)
    trash = ipad.locator(f'{BAR} button[aria-label="删除"]')
    trash.wait_for(state="visible")
    trash.tap()
    mac.wait_for_function("() => !whiteboard.state.strokes.some((s) => s.tool === 'text')")
    ipad.wait_for_selector(SELECTION, state="hidden")
    before = stroke_count(ipad)
    pencil_stroke(ipad, [(400, 500), (480, 540), (560, 520)])
    wait_strokes(ipad, before + 1)


OVERLAPS = """(selectors) => {
  const bar = document.querySelector('#ui .text-format').getBoundingClientRect();
  return selectors.filter((selector) => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return r.width && bar.left < r.right && bar.right > r.left && bar.top < r.bottom && bar.bottom > r.top;
  });
}"""


def test_the_format_bar_never_covers_the_buttons_at_the_top_of_the_ipad(browser, server):
    """文字框靠近屏幕顶边时，框上方的格式条不能盖住左上角的返回按钮、右上角那组按钮：上面不够就放到框下面。"""
    ipad = open_touch(browser, server.port, picker=True)
    enable_pk_picker(ipad)
    corners = ["#topleft", "#topright"]
    ipad.click(TEXT_PK)
    # 上面还有地方放格式条，但那里是返回按钮
    pen_drag(ipad, (30, 80), (300, 130))
    ipad.wait_for_selector(EDITOR, state="visible")
    ipad.keyboard.type("加速度")
    assert ipad.is_visible(BAR)
    assert ipad.evaluate(OVERLAPS, corners) == []
    ipad.keyboard.press("Escape")
    ipad.wait_for_selector(SELECTION, state="visible")
    assert ipad.evaluate(OVERLAPS, corners) == []
    # 右上角：一段字往右写到那组按钮底下
    draw(ipad, [(600, 600)])
    ipad.wait_for_selector(SELECTION, state="hidden")
    pen_drag(ipad, (900, 80), (1150, 130))
    ipad.wait_for_selector(EDITOR, state="visible")
    assert ipad.evaluate(OVERLAPS, corners) == []
    ipad.keyboard.type("力")
    ipad.keyboard.press("Escape")
    # 离顶边够远时照旧在框的上方
    draw(ipad, [(600, 600)])
    ipad.wait_for_selector(SELECTION, state="hidden")
    pen_drag(ipad, (30, 220), (300, 270))
    ipad.wait_for_selector(EDITOR, state="visible")
    bar = ipad.locator(BAR).bounding_box()
    assert bar["y"] + bar["height"] <= 220
