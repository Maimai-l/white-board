"""附属模块坏了不拖垮整个应用（``whiteboard/web/static/js/parts.js``，033 的 B3）：页面脚本之间的两条约定。

坏掉时页面上是什么样，在 ``tests/e2e/test_broken_parts.py``。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "whiteboard" / "web" / "static" / "js"
SDK = ROOT / "packages" / "inksync" / "inksync" / "web"
PARTS = (JS / "parts.js").read_text("utf-8")
PART_FILES = set(re.findall(r'import\("\./([\w-]+\.js)"\)', PARTS))

# 核心：这些坏了页面就起不来。要加一个，先想它是不是打开、书写、同步、保存离不了的，或者几处都要用的小工具
CORE = {
    "app.js",
    "away.js",
    "boards.js",
    "devices.js",
    "icons.js",
    "mac-chrome.js",
    "motion.js",
    "notices.js",
    "overlays.js",
    "paired.js",
    "parts.js",
    "tools-state.js",
    "ui-common.js",
    "ui-dialogs.js",
    "ui-menu.js",
    "ui.js",
}


def static_imports(path):
    text = path.read_text("utf-8")
    for spec in re.findall(r'^(?:import|export)\s+(?:[\w*{}\s,]+\sfrom\s+)?"([^"]+)";', text, flags=re.M):
        if spec == "/inksync/version.js" or path.parent == SDK and spec == "./version.js":
            continue  # 服务端现写的，没有这个文件
        yield SDK / spec.removeprefix("/inksync/") if spec.startswith("/inksync/") else (path.parent / spec).resolve()


def test_the_core_does_not_import_any_part():
    """核心的文件写了 ``import ... from "./lasso.js"`` 的话，lasso.js 一坏整个页面都是空的。"""
    seen, todo = set(), [JS / "app.js"]
    while todo:
        path = todo.pop()
        if path not in seen:
            seen.add(path)
            todo.extend(static_imports(path))
    core = {path.name for path in seen if path.parent == JS}
    assert len(PART_FILES) == 16
    assert core == CORE
    assert not core & PART_FILES
    assert not list(static_imports(JS / "parts.js")), "parts.js 自己不 import 别的文件（见它的开头）"


def stand_in(name):
    body = re.search(rf"^export const {name} = {{\n(.*?)^}};", PARTS, flags=re.M | re.S).group(1)
    return set(re.findall(r"^  (\w+)[:(]", body, flags=re.M))


def used(owner, files, local):
    """``files`` 里从 ``app.<owner>`` 上取的每个名字。``local`` 是「文件: 里面叫它什么」。"""
    names = set()
    for file in files:
        text = re.sub(r"//.*|/\*.*?\*/", "", (JS / file).read_text("utf-8"))
        names |= set(re.findall(rf"\b(?:this\.app|this)\.{owner}\.(\w+)", text))
        if file in local:
            names |= set(re.findall(rf"(?<![.\w]){owner}\.(\w+)", text))
    return names - {"js"}  # "./lasso.js"


def test_the_stand_ins_have_everything_other_files_use():
    """套索、文字、滑条没建成时顶替它们的东西（NO_LASSO 等）缺一项，用到它的地方就会抛错。"""
    # 右边这几个只在它真的在的时候才走到：描边要画在套索那一层里，剪贴板先看 missing
    only_with_lasso = {"copyStrokes", "duplicateStrokes", "clipboard", "mouseAt", "pasteAt"}
    lasso = (
        used(
            "lasso", ["app.js", "groups.js", "picture-tool.js", "text-tool.js"], {"app.js", "groups.js", "text-tool.js"}
        )
        - only_with_lasso
    )
    text = used(
        "text",
        ["app.js", "groups.js", "lasso.js", "mac-hover.js", "picture-tool.js"],
        {"groups.js", "lasso.js", "mac-hover.js"},
    )
    pictures = used(
        "pictureTool",
        ["app.js", "groups.js", "lasso.js", "mac-hover.js", "text-tool.js"],
        {"app.js", "groups.js", "mac-hover.js"},
    )
    # 套索把按在文字框、图片上的那一下转交给它们，写的是 drag.tool
    lent = {"press", "onMove", "onEnd", "cancelDrag"}
    text |= lent
    pictures |= lent
    groups = used("groups", ["app.js", "lasso.js", "picture-tool.js", "text-tool.js"], {"picture-tool.js"})
    scrubber = used("scrubber", ["app.js"], set())
    assert {"claim", "hits", "selection"} <= lasso and {"flush", "press", "handleAt"} <= text and "onView" in scrubber
    assert lasso <= stand_in("NO_LASSO")
    assert text <= stand_in("NO_TEXT")
    assert {"claimOver", "select", "contextItems"} <= pictures <= stand_in("NO_PICTURES")
    assert {"whole", "takes", "menuItems"} <= groups <= stand_in("NO_GROUPS")
    assert scrubber <= stand_in("NO_SCRUBBER")
    # 这几个在 app.js 里先看过 missing
    feedback = used("feedback", ["app.js"], set()) - {"open", "copyLog", "settingsRows"}
    assert "onMessage" in feedback and feedback <= stand_in("NO_FEEDBACK")
