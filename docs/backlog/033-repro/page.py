"""033 里要开浏览器的重现脚本：python docs/backlog/033-repro/page.py（先 make deps）。"""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT)]

from playwright.sync_api import sync_playwright  # noqa: E402

from e2e import support as s  # noqa: E402
from e2e.test_chrome import remote_ipad  # noqa: E402

FILL = """(k) => whiteboard.insertStrokes([...Array(1000)].map((_, i) => {
  const x = (i % 50) * 20, y = (k * 20 + Math.floor(i / 50)) * 12;
  return { id: `u${k}-${i}`, tool: 'pen', color: '#000000', w: 3, p: [x, y, .5, x + 9, y + 5, .5] };
}))"""
TOOLS = "() => ({ 实际: whiteboard.tool.tool, 笔具盘: whiteboard.ui.pk.current })"


def switch_mid_stroke(browser, port):
    mac, ipad = s.open_pages(browser, port)
    old = ipad.evaluate("() => whiteboard.state.id")
    s.fire(ipad, "down", 300, 600, "pen", 21)
    for i in range(8):
        s.fire(ipad, "move", 300 + i * 10, 600, "pen", 21)
    mac.evaluate("() => whiteboard.actions().onNewBoard('board')")
    ipad.wait_for_function("(old) => whiteboard.state.id !== old", arg=old)
    for i in range(8, 16):
        s.fire(ipad, "move", 300 + i * 10, 600, "pen", 21)
    s.fire(ipad, "up", 460, 600, "pen", 21)
    s.wait_strokes(mac, 1)
    return {"新白板上多出来的笔画": s.stroke_count(mac)}


def offline_then_switch(browser, port):
    """iPad（没有「管理白板」权限，默认就是这样）断线时写了三笔，期间 Mac 换了白板，然后连上。"""
    mac = s.open_mac(browser, port)
    ipad = remote_ipad(browser, port)
    old = mac.evaluate("() => whiteboard.state.id")
    ipad.context.set_offline(True)
    ipad.wait_for_function("() => whiteboard.net.status === 'offline'", timeout=30000)
    for y in (300, 400, 500):
        s.draw(ipad, [(300, y), (350, y + 20), (400, y)])
    s.wait_strokes(ipad, 3)
    mac.evaluate("() => whiteboard.actions().onNewBoard('board')")
    mac.wait_for_function("(old) => whiteboard.state.id !== old", arg=old)
    ipad.context.set_offline(False)
    ipad.wait_for_function("() => whiteboard.net.status === 'online' && !whiteboard.net.outbox.length", timeout=30000)
    mac.evaluate("(old) => whiteboard.actions().onSelectBoard(old)", old)
    mac.wait_for_function("(old) => whiteboard.state.id === old", arg=old)
    return {"断线时写了": 3, "回到那块白板，Mac 上还剩": s.stroke_count(mac)}


def undo_big_clear(browser, port):
    mac, ipad = s.open_pages(browser, port)
    for k in range(3):
        mac.evaluate(FILL, k)
    s.wait_strokes(ipad, 3000, 15000)
    mac.evaluate("() => whiteboard.actions().onClear()")
    s.wait_strokes(ipad, 0, 9000)
    mac.keyboard.press("ControlOrMeta+z")
    ipad.wait_for_function("() => whiteboard.state.strokes.length > 0")
    mac.wait_for_function("() => whiteboard.net.status === 'online'")
    return {"撤销后 Mac": s.stroke_count(mac), "撤销后 iPad": s.stroke_count(ipad)}


def ipad_keyboard(browser, port):
    ipad = s.new_page(browser, user_agent=s.IPAD_UA, touch=True)
    ipad.goto(f"http://127.0.0.1:{port}/?role=ipad")
    s.wait_online(ipad)
    ipad.wait_for_function("() => !!whiteboard.ui.pk")
    count = s.stroke_count(ipad)
    s.draw(ipad, [(300, 300), (400, 400), (450, 300)])
    s.wait_strokes(ipad, count + 1)
    ipad.click('button[aria-label="导出"]')
    ipad.wait_for_selector(".export-dialog")
    ipad.evaluate("() => document.activeElement.blur()")
    ipad.keyboard.press("Control+z")
    undone = count + 1 - s.stroke_count(ipad)
    ipad.keyboard.press("Escape")
    ipad.wait_for_selector(".export-dialog", state="detached")
    ipad.keyboard.press("e")
    ipad.locator('.pk-tool[data-tool="pen"]').click()
    return {"导出对话框开着，撤销掉的笔画": undone, "按 E 再点钢笔": ipad.evaluate(TOOLS)}


CASES = [
    ("A1 写到一半换白板", switch_mid_stroke),
    ("A2 断线时写字，Mac 换了白板", offline_then_switch),
    ("A3 3000 笔清空后撤销", undo_big_clear),
    ("C1 C2 iPad 外接键盘", ipad_keyboard),
]

if __name__ == "__main__":
    with sync_playwright() as p:
        path = s.chromium_path()
        chromium = p.chromium.launch(**({"executable_path": path} if path else {}))
        for name, case in CASES:
            server = s.start_server(Path(tempfile.mkdtemp()))
            print(f"{name}：{case(chromium, server.port)}", flush=True)
        os._exit(0)
