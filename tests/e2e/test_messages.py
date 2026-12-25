"""消息条：同时有几条时往下排开，不互相盖住；导入一个文件只有一条消息，进行中的那条直接变成结果。

用户反馈：从访达拖一个 PDF 进来，弹出两个打不开的提示，后一个把前一个盖住了。
"""

from __future__ import annotations

import base64
import io

import pytest

from e2e.more import more_pick
from e2e.support import draw, enable_pk_picker, open_mac, open_touch, pencil_stroke, wait_strokes
from e2e.test_ui_hard import open_on_ipad
from e2e.ui_check import MAC_SIZES, TOUCH_SIZES, look, mac_window

DROP_FILE = """([name, type, base64]) => {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const data = new DataTransfer();
  data.items.add(new File([bytes], name, { type }));
  for (const kind of ["dragover", "drop"]) {
    window.dispatchEvent(new DragEvent(kind, { dataTransfer: data, bubbles: true, cancelable: true }));
  }
}"""

BOXES = """() => [...document.querySelectorAll('.notice:not(.leaving)')].map((n) => {
  const r = n.getBoundingClientRect();
  return { text: n.innerText, top: r.top, bottom: r.bottom, left: r.left, right: r.right };
})"""


def overlapping(boxes):
    return [
        (a["text"], b["text"])
        for i, a in enumerate(boxes)
        for b in boxes[i + 1 :]
        if a["top"] < b["bottom"] and b["top"] < a["bottom"] and a["left"] < b["right"] and b["left"] < a["right"]
    ]


def test_messages_stack_instead_of_covering_each_other(browser, server):
    for page in (open_mac(browser, server.port), open_touch(browser, server.port)):
        page.evaluate("() => { whiteboard.ui.message('第一条'); whiteboard.ui.message(['第二条', '有两行']); }")
        page.wait_for_function("() => document.querySelectorAll('.notice:not(.leaving)').length === 2")
        page.wait_for_function("() => document.getAnimations().every((a) => a.playState !== 'running')")
        boxes = page.evaluate(BOXES)
        assert not overlapping(boxes), boxes
        assert boxes[0]["bottom"] <= boxes[1]["top"], boxes  # 新的排在下面


def test_a_file_that_cannot_be_opened_gives_one_message(browser, server):
    mac = open_mac(browser, server.port)
    bad = base64.b64encode(b"this is not a pdf").decode()
    mac.evaluate(DROP_FILE, ["坏掉的.pdf", "application/pdf", bad])
    mac.wait_for_selector('.notice:not(.leaving):has-text("无法打开 坏掉的.pdf")')
    mac.wait_for_function("() => document.querySelectorAll('.notice:not(.leaving)').length === 1")
    assert mac.locator(".notice:not(.leaving)").inner_text() == "无法打开 坏掉的.pdf"


def pdf_base64(pages):
    pypdf = pytest.importorskip("pypdf")
    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    buffer = io.BytesIO()
    writer.write(buffer)
    return base64.b64encode(buffer.getvalue()).decode()


def test_a_textbook_pdf_dropped_on_the_window_opens(browser, server):
    """用户反馈：拖进几百页的教材 PDF 提示打不开（画布高度超了上限）。拖进来要能打开，
    第一页的图能加载出来。"""
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    mac.evaluate(DROP_FILE, ["教材.pdf", "application/pdf", pdf_base64(300)])
    mac.click('.import-dialog .lib-btn.primary:has-text("导入 300 页")', timeout=20000)
    mac.wait_for_function(
        "(was) => whiteboard.state.id !== was && !!whiteboard.state.meta?.data?.doc", arg=before, timeout=20000
    )
    assert mac.evaluate("() => whiteboard.state.meta.data.doc.pages.length") == 300
    mac.locator('.notice:has-text("正在导入")').wait_for(state="detached")
    assert mac.locator('.notice:has-text("无法打开")').count() == 0
    mac.wait_for_function(
        "() => performance.getEntriesByType('resource').some((e) => /\\/api\\/doc\\/[^/]+\\/0\\?/.test(e.name))",
        timeout=20000,
    )


def test_a_pdf_over_the_page_limit_asks_which_pages_to_import(browser, server):
    """一块白板最多 400 页：更长的 PDF 在导入对话框里选，不再悄悄只导入前 400 页。"""
    mac = open_mac(browser, server.port)
    before = mac.evaluate("() => whiteboard.state.id")
    mac.evaluate(DROP_FILE, ["大部头.pdf", "application/pdf", pdf_base64(410)])
    primary = mac.locator(".import-dialog .lib-btn.primary")
    primary.wait_for(timeout=20000)
    assert mac.locator(".import-dialog .export-range-error").inner_text() == "一块白板最多 400 页"
    assert primary.is_disabled()
    mac.fill(".import-dialog .export-range-field", "11-410")
    mac.click('.import-dialog .lib-btn.primary:has-text("导入 400 页")')
    mac.wait_for_function(
        "(was) => whiteboard.state.id !== was && !!whiteboard.state.meta?.data?.doc", arg=before, timeout=20000
    )
    assert mac.evaluate("() => whiteboard.state.meta.data.doc.src.slice(0, 2)") == [10, 11]
    assert mac.evaluate("() => whiteboard.state.meta.data.doc.pages.length") == 400


SHOWN = """() => [...document.querySelectorAll('.notice:not(.leaving)')].map((n) => n.innerText)"""


def shows(page, *texts):
    """屏幕上正好是这几条，从上到下。"""
    page.wait_for_function(
        "(want) => JSON.stringify([...document.querySelectorAll('.notice:not(.leaving)')].map((n) => n.innerText))"
        " === JSON.stringify(want)",
        arg=list(texts),
        timeout=5000,
    )


def say(page, text, icon="info"):
    page.evaluate("([text, icon]) => __t.say(text, icon)", [text, icon])


def test_at_most_three_messages_and_ordinary_ones_give_way(browser, server):
    page = mac_window(browser, server.port, (800, 560))
    page.evaluate("() => __t.hush()")
    for text in ("一", "二", "三", "四"):
        say(page, text)
    shows(page, "二", "三", "四")  # 最早的普通消息让位

    say(page, "正在导入 讲义.pdf…", "doc")
    say(page, "无法打开 坏掉的.pdf", "close")
    shows(page, "四", "正在导入 讲义.pdf…", "无法打开 坏掉的.pdf")
    say(page, "五")
    say(page, "六")  # 只顶掉普通的，进行中的和出错的留着
    shows(page, "正在导入 讲义.pdf…", "无法打开 坏掉的.pdf", "六")

    say(page, "导出失败", "close")
    say(page, "无法拷贝", "close")  # 三条都要看到：等着，不丢
    say(page, "七")
    shows(page, "正在导入 讲义.pdf…", "无法打开 坏掉的.pdf", "导出失败")
    page.click('.notice:has-text("无法打开")')
    shows(page, "正在导入 讲义.pdf…", "导出失败", "无法拷贝")  # 出错的先于普通的
    page.click('.notice:has-text("导出失败")')
    shows(page, "正在导入 讲义.pdf…", "无法拷贝", "七")


def test_the_result_of_an_import_is_not_lost_behind_other_messages(browser, server):
    """进行中的那条自己变成结果；它还在等位置时出的结果，轮到它时显示的是结果。"""
    page = mac_window(browser, server.port, (800, 560))
    page.evaluate("() => __t.hush()")
    for text in ("第一个错误", "第二个错误", "第三个错误"):
        say(page, text, "close")
    page.evaluate("() => { window.importing = __t.saying('正在导入 讲义.pdf…', 'doc'); }")
    page.evaluate("() => void importing.update('无法打开 讲义.pdf', 'close', 600000)")
    page.click('.notice:has-text("第一个错误")')
    shows(page, "第二个错误", "第三个错误", "无法打开 讲义.pdf")


def phones(count):
    return [{"label": f"教室里的第 {n} 台 iPad"} for n in range(1, count + 1)]


def test_many_devices_leaving_at_once_are_one_message(browser, server):
    page = mac_window(browser, server.port, (800, 560))
    page.evaluate("(list) => { __t.devicesSeen(list); __t.hush(); }", phones(12))
    page.evaluate("(list) => __t.devicesSeen(list)", phones(11))
    shows(page, "教室里的第 12 台 iPad 已断开")
    for left in (9, 4, 0):  # 服务端一台一台地报
        page.evaluate("(list) => __t.devicesSeen(list)", phones(left))
    shows(page, "12 台设备已断开")
    page.evaluate("(list) => __t.devicesSeen(list)", phones(2))
    shows(page, "10 台设备已断开", "2 台设备已连接")
    page.evaluate("() => __t.hush()")
    page.evaluate("(list) => __t.devicesSeen(list)", phones(1))
    page.evaluate("(list) => __t.devicesSeen(list)", phones(2))
    shows(page, "教室里的第 2 台 iPad 已连接")  # 断开又连回来：不再说它断开了


LONG = "无法打开 " + "二〇二六年秋季学期高等数学期中复习提纲和历年真题" * 2 + ".pdf"


@pytest.mark.parametrize("dialog", ["confirm", "export"])
@pytest.mark.parametrize("where", ["mac-min", "ipad", "ipad-portrait", "ipad-third"])
def test_messages_never_cover_the_buttons_of_a_dialog(browser, server, where, dialog):
    sizes = {**MAC_SIZES, **TOUCH_SIZES}
    if where == "mac-min":
        page = mac_window(browser, server.port, sizes[where])
        opener = {
            "confirm": lambda: (
                page.click('#topbar button[aria-label="白板设置"]'),
                page.click(".panel-settings .clear-btn"),
            ),
            "export": lambda: page.click('#topbar button[aria-label="导出"]'),
        }[dialog]
    else:
        page = open_on_ipad(browser, server.port, sizes[where])
        enable_pk_picker(page)
        opener = {"confirm": lambda: more_pick(page, "清空白板…"), "export": lambda: more_pick(page, "导出…")}[dialog]
    if where == "mac-min":
        draw(page, [(300, 300), (420, 360)], pointer_type="mouse")
        wait_strokes(page, 1)
    else:
        pencil_stroke(page, [(200, 400), (240, 440)])
        wait_strokes(page, 1)
    opener()
    page.wait_for_selector(".dialog, .export-dialog")
    for _ in range(4):
        say(page, LONG, "close")
    look(page, f"{where}-notices-over-{dialog}")  # 留一张截图
    assert len(page.evaluate(SHOWN)) == 3
    buttons = page.locator(".dialog button, .export-footer button")
    assert buttons.count() >= 2
    for button in buttons.all():
        button.click(trial=True, timeout=3000)  # 被盖住就点不到
