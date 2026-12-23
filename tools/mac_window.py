#!/usr/bin/env python3
"""打开真正的 Mac 窗口（WKWebView），用 AppKit 的鼠标和键盘事件像人一样操作，再截窗口图。

端到端测试在 Chromium 里跑，测不到只有 Mac 窗口才有的：红绿灯、系统字体、快捷键被菜单拿走、
右键菜单、原生的导出。在测试 Mac 上用它跑一段场景脚本（docs/agent/pitfalls/devices.zh-CN.md）：

    HOME=<独立目录> python tools/mac_window.py <输出目录> <场景.py>

HOME 指到别处，是为了不碰这台机器上已有的配置和白板。场景脚本里可以直接用 ``win``（下面的 Win）、
``out``、``port``、``time``。事件是直接交给应用自己的窗口的，不需要「辅助功能」权限，也不会动别的窗口。
"""

import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
out, scenario = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path[:0] = [str(ROOT)]
os.chdir(ROOT)
sys.argv[0] = str(ROOT / "run.py")  # pywebview 按它找网页根目录，相对路径在 chdir 之后就不对了
out.mkdir(parents=True, exist_ok=True)
import AppKit  # noqa: E402
import webview  # noqa: E402
from PyObjCTools import AppHelper  # noqa: E402
from whiteboard import app  # noqa: E402
from whiteboard.config import Config  # noqa: E402


def on_main(fn):
    box, done = {}, threading.Event()

    def run():
        try:
            box["v"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        done.set()

    AppHelper.callAfter(run)
    if not done.wait(15):
        raise TimeoutError("主线程 15 秒没有回应")
    if "e" in box:
        raise box["e"]
    return box.get("v")


class Win:
    def __init__(self):
        self.w = webview.windows[0]
        self.ns = self.w.native
        self.n = 0
        self.target = None
        self.out = out
        self.saved = []

    def js(self, code):
        return self.w.evaluate_js(code)

    def wait(self, code, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(f"!!({code})"):
                return
            time.sleep(0.08)
        raise TimeoutError(code)

    def _mouse(self, method, kind, x, y, clicks=1):
        """直接交给点中的那个视图。经 NSApp.sendEvent 的话，窗口不在最前时 AppKit 把点击只当成激活。"""

        def send():
            content = self.ns.contentView()
            point = (x, content.frame().size.height - y)
            self.n += 1
            event = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
                kind,
                point,
                0,
                AppKit.NSProcessInfo.processInfo().systemUptime(),
                self.ns.windowNumber(),
                None,
                self.n,
                clicks,
                1.0,
            )
            # 拖动中的事件都归按下时那个视图
            if method in ("mouseMoved_", "mouseDown_", "rightMouseDown_") or self.target is None:
                self.target = content.hitTest_(point)
            getattr(self.target, method)(event)

        on_main(send)

    def move(self, x, y):
        self._mouse("mouseMoved_", AppKit.NSEventTypeMouseMoved, x, y, 0)
        time.sleep(0.05)

    def click(self, x, y, clicks=1):
        self.move(x, y)
        for i in range(1, clicks + 1):
            self._mouse("mouseDown_", AppKit.NSEventTypeLeftMouseDown, x, y, i)
            time.sleep(0.04)
            self._mouse("mouseUp_", AppKit.NSEventTypeLeftMouseUp, x, y, i)
            time.sleep(0.06)
        time.sleep(0.25)

    def right(self, x, y):
        self.move(x, y)
        self._mouse("rightMouseDown_", AppKit.NSEventTypeRightMouseDown, x, y)
        time.sleep(0.04)
        self._mouse("rightMouseUp_", AppKit.NSEventTypeRightMouseUp, x, y)
        time.sleep(0.35)

    def drag(self, points):
        self.move(*points[0])
        self._mouse("mouseDown_", AppKit.NSEventTypeLeftMouseDown, *points[0])
        for p in points[1:]:
            time.sleep(0.016)
            self._mouse("mouseDragged_", AppKit.NSEventTypeLeftMouseDragged, *p)
        time.sleep(0.03)
        self._mouse("mouseUp_", AppKit.NSEventTypeLeftMouseUp, *points[-1])
        time.sleep(0.2)

    def key(self, chars, code, flags=0):
        def send(kind):
            e = AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
                kind,
                (0, 0),
                flags,
                AppKit.NSProcessInfo.processInfo().systemUptime(),
                self.ns.windowNumber(),
                None,
                chars,
                chars,
                False,
                code,
            )
            AppKit.NSApp.sendEvent_(e)

        on_main(lambda: send(AppKit.NSEventTypeKeyDown))
        on_main(lambda: send(AppKit.NSEventTypeKeyUp))
        time.sleep(0.12)

    def cmd(self, ch):
        """⌘ 组合键，按 AppKit 派发的顺序：先问窗口里的视图（网页），再问菜单栏。窗口不在最前也送得到。"""
        code = {"a": 0, "x": 7, "c": 8, "v": 9, "b": 11, "d": 2, "z": 6}[ch]

        def send():
            event = AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
                AppKit.NSEventTypeKeyDown,
                (0, 0),
                AppKit.NSEventModifierFlagCommand,
                AppKit.NSProcessInfo.processInfo().systemUptime(),
                self.ns.windowNumber(),
                None,
                ch,
                ch,
                False,
                code,
            )
            if not self.ns.performKeyEquivalent_(event):
                AppKit.NSApp.mainMenu().performKeyEquivalent_(event)

        on_main(send)
        time.sleep(0.35)

    def type(self, text):
        # 走输入法那条路（NSTextInputClient），中文和系统输入法送进来的一样
        def insert(s):
            r = self.ns.firstResponder()
            r.insertText_replacementRange_(s, (AppKit.NSNotFound, 0))

        for part in text.split("\n"):
            if part:
                on_main(lambda p=part: insert(p))
                time.sleep(0.15)
            if part is not text.split("\n")[-1]:
                self.key("\r", 36)

    def box(self, sel):
        r = self.js(
            f"(()=>{{const e=[...document.querySelectorAll({json.dumps(sel)})].find(e=>e.getClientRects().length); if(!e) return null; const r=e.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]}})()"
        )
        if not r:
            raise LookupError(sel)
        return r

    def tap(self, sel, clicks=1):
        x, y, w, h = self.box(sel)
        self.click(x + w / 2, y + h / 2, clicks)

    def tap_text(self, text, scope="button,[role=menuitem],[role=switch],label"):
        r = self.js(
            "(()=>{const e=[...document.querySelectorAll(%s)].filter(e=>e.getClientRects().length&&e.textContent.trim().startsWith(%s)).pop(); if(!e) return null; const r=e.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]})()"
            % (json.dumps(scope), json.dumps(text))
        )
        if not r:
            raise LookupError(text)
        self.click(r[0] + r[2] / 2, r[1] + r[3] / 2)

    def hover(self, sel):
        x, y, w, h = self.box(sel)
        self.move(x + w / 2 - 3, y + h / 2)
        self.move(x + w / 2, y + h / 2)

    def shot(self, name):
        subprocess.run(
            ["screencapture", "-x", "-o", f"-l{self.ns.windowNumber()}", str(out / f"{name}.png")], check=True
        )

    def size(self, w, h):
        def go():
            f = self.ns.frame()
            self.ns.setFrame_display_(AppKit.NSMakeRect(f.origin.x, f.origin.y + f.size.height - h, w, h), True)

        on_main(go)
        time.sleep(0.6)


def drive():
    code = 1
    try:
        time.sleep(1.5)
        win = Win()
        on_main(lambda: (AppKit.NSApp.activateIgnoringOtherApps_(True), win.ns.makeKeyAndOrderFront_(None)))
        win.wait("window.whiteboard && whiteboard.net.status==='online'", 20)
        time.sleep(0.8)
        ns = {"win": win, "out": out, "port": PORT, "time": time, "json": json, "on_main": on_main, "AppKit": AppKit}
        exec(compile(scenario.read_text("utf-8"), str(scenario), "exec"), ns)
        code = 0
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
        try:
            win.shot("FAILED")
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    print("exit", code, flush=True)
    webview.windows[0].destroy()


def save_path(self, suggested):
    path = out / suggested
    print("保存对话框建议的文件名：", suggested, flush=True)
    return str(path)


app.NativeApi._ask_save_path = save_path
PORT = 18848
config = Config()
config.set_runtime(port=PORT, data_dir=str(out / "data"))
real_start = webview.start


def start(func=None, *a, **k):
    def both():
        if func:
            func()
        threading.Thread(target=drive, daemon=True).start()

    return real_start(both, *a, **k)


webview.start = start
app.run(config, advertise=False, bonjour=False)
