"""打开真正的 Mac 窗口，核对只有在 Mac 应用里才有的东西都在（``run.py --check-window <目录>``）。

浏览器测试里的本机接口是假的，1.3.3 的窗口认不出自己是 Mac 应用（没有二维码、权限和存储位置），
测试照样全绿。所以打包之后、发布之前，用打出来的应用真的开一次窗口，点到设置里看（.github/actions/package）。

结果写进 ``result.json``：``ok``、``problems`` 和看到的内容；窗口的样子存成 ``board.png``、``settings.png``。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List

from . import capture
from .page import HAS_BOARDS, Page, PageError

log = logging.getLogger(__name__)

# 白板打开之后每一样最多等几秒：几样都没有时，也要赶在外面的两分钟之前把缺了什么写下来
LIMIT = 8.0

SECTIONS = ["已配对设备", "浏览器访问权限", "存储位置"]

BUTTONS = "[...document.querySelectorAll('#topbar button')].map((b) => b.getAttribute('aria-label') || b.textContent)"
TITLES = "[...document.querySelectorAll('.lib-settings .settings-title')].map((h) => h.textContent)"
LIBRARY = "document.querySelector('#topbar button[aria-label=\"白板库\"]')"
ADD = "document.querySelector('.lib-settings [data-panel-anchor=add]')"
SETTINGS = "[...document.querySelectorAll('.lib-nav')].find((n) => n.textContent.includes('设置'))"


def look(page: Page, picture: Callable[[str], None]) -> Dict[str, Any]:
    """像用户一样从白板点到设置，记下看到的。``picture`` 存一张现在的样子。"""
    seen: Dict[str, Any] = {}
    problems: List[str] = []

    def expect(name: str, expression: str, needs: str, missing: str, limit: float = LIMIT) -> None:
        try:
            seen[name] = page.ask(expression, needs, limit)
        except PageError as exc:
            log.error("windowcheck.look：%s：%s", missing, exc)
            problems.append(missing)

    expect("board", "true", HAS_BOARDS, "白板没有打开", 60.0)
    if problems:
        picture("board")
        return {"ok": False, "problems": problems, "seen": seen}
    expect("topbar", BUTTONS, f"{BUTTONS}.includes('连接其他设备')", "顶栏没有「连接其他设备」")
    picture("board")
    expect("library", f"({LIBRARY}.click(), true)", LIBRARY, "顶栏没有「白板库」")
    expect("opened", f"({SETTINGS}.click(), true)", SETTINGS, "白板库里没有「设置」")
    wanted = json.dumps(SECTIONS, ensure_ascii=False)
    expect("sections", TITLES, f"{wanted}.every((t) => {TITLES}.includes(t))", f"设置里缺少其中的内容：{SECTIONS}")
    expect("adding", f"({ADD}.click(), true)", ADD, "设置里没有「添加设备…」")
    expect(
        "code",
        "document.querySelector('.panel-connect .connect-qr').naturalWidth",
        "document.querySelector('.panel-connect .connect-qr')?.naturalWidth > 0",
        "连接面板里没有二维码",
    )
    expect(
        "folder",
        "document.querySelector('.lib-settings .store-list .addr').textContent",
        "document.querySelector('.lib-settings .store-list .addr')?.textContent",
        "设置里没有存储位置的路径",
    )
    picture("settings")
    return {"ok": not problems, "problems": problems, "seen": seen}


def run(page: Page, window: Any, out: Path) -> None:
    """看一遍，写下结果，关窗口。出什么错都要写下结果：外面等的是这个文件。"""
    out.mkdir(parents=True, exist_ok=True)

    def picture(name: str) -> None:
        png = capture.window_png()
        if png:
            (out / f"{name}.png").write_bytes(png)

    try:
        result = look(page, picture)
    except Exception as exc:  # noqa: BLE001 - 写进结果，检查算没通过
        log.exception("windowcheck.run：检查没有做完")
        result = {"ok": False, "problems": [f"检查没有做完：{exc!r}"], "seen": {}}
    partial = out / "result.part"
    partial.write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    partial.replace(out / "result.json")
    window.destroy()
