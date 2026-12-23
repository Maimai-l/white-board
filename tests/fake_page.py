"""假的白板页面：给假的 pywebview 窗口回答 ``evaluate_js``。

和 Mac 上一样，``loaded`` 到的时候页面脚本还没跑完：每次载入后头 ``late`` 次提问时 ``whiteboard``
还不存在。真的页面怎么回答这些脚本，见 tests/e2e/test_mac_open.py。
"""

from __future__ import annotations

import json
import re

MESSAGE = re.compile(r"\bui\.message\((.*?), 'close', 6000\)")
STAGED = re.compile(r"\bimportStaged\((\{.*?\}), (\".*?\")\)", re.S)
LOAD = re.compile(r"\|\| '0'\) !== '(\d+)'")


class FakePage:
    def __init__(self, folder="", late=3):
        self.folder, self.late = folder, late
        self.messages = []  # 显示过的消息
        self.staged = []  # 弹出过的导入对话框：（暂存的原件，文件夹）
        self.load("")

    def load(self, content):
        self.number = (re.search(r"[?&]load=(\d+)", content) or [0, "0"])[1]
        self.questions = 0

    def evaluate(self, script):
        self.questions += 1
        asked = LOAD.search(script)  # 脚本自己核对页面的：没准备好时回答 null
        if self.questions <= self.late or (asked and asked[1] != self.number):
            if asked:
                return None
            raise RuntimeError("ReferenceError: Can't find variable: whiteboard")
        value = None
        if message := MESSAGE.search(script):
            self.messages.append(json.loads(message[1]))
        elif staged := STAGED.search(script):
            self.staged.append((json.loads(staged[1]), json.loads(staged[2])))
        elif "dropFolder" in script:
            value = self.folder
        return {"value": value} if asked else value
