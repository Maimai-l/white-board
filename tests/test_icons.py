"""图标只有一套（docs/backlog/042-shared-icons.md）：都画在 ``icons.js`` 里，界面代码里不另画。

两边只有大小、粗细、颜色不同，图形是不是同一个在 ``tests/e2e/test_shared_icons.py`` 里看。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "whiteboard" / "web"
JS = WEB / "static" / "js"
ICONS = JS / "icons.js"
FILES = sorted(
    path
    for folder, pattern in (
        (WEB, "*.html"),
        (WEB, "*.js"),
        (WEB, "*.css"),
        (ROOT / "whiteboard", "*.py"),
        (ROOT / "packages" / "inksync" / "inksync" / "web", "*.js"),
    )
    for path in folder.rglob(pattern)
    if "vendor" not in path.parts and path != ICONS
)
DRAWN = re.compile(r"<(?:svg|path|rect|circle|ellipse|line|polyline|polygon)\b|data:image/svg", re.I)
# 不是图标，或者还不能放进 icons.js 的：一处一个理由。只减不增
ELSEWHERE = {
    "whiteboard/web/static/js/pkpicker.js": (5, "笔具盘里橡皮的立体图，和笔的照片是一套，当图片交给笔具盘"),
    "whiteboard/web/static/css/feedback.css": (1, "勾选框里放不进元素，勾只能写成背景图"),
    "whiteboard/web/static/js/text-format.js": (7, "文字格式条的三个图标，等 042 第 4 步换操作条时一起挪进来"),
}


def drawn(path):
    return len(DRAWN.findall(re.sub(r"^\s*(//|\*|/\*|#).*$", "", path.read_text("utf-8"), flags=re.M)))


def test_icons_are_drawn_in_one_place():
    """要一个新图标就加进 icons.js 的 ICONS，再用 icon()（Mac 上是 macIcon()）取。"""
    found = {str(path.relative_to(ROOT)): drawn(path) for path in FILES}
    more = {name: count for name, count in found.items() if count > ELSEWHERE.get(name, (0, ""))[0]}
    assert not more, f"这些文件里自己画了图标（现在的处数）：{more}"
    assert set(ELSEWHERE) <= {name for name, count in found.items() if count}, "已经不画了的从 ELSEWHERE 里去掉"


def names():
    """icons.js 里画了哪些：ICONS 和 TABLER 两张表最外一层的名字。"""
    found = []
    for table in re.findall(
        r"^(?:export )?const (?:ICONS|TABLER) = \{\n(.*?)^\};", ICONS.read_text("utf-8"), flags=re.M | re.S
    ):
        found += re.findall(r'^  "?([\w-]+)"?:', table, flags=re.M)
    return found


def test_every_icon_exists_once_and_is_used():
    have = names()
    assert len(have) > 40 and len(have) == len(set(have))
    code = "\n".join(path.read_text("utf-8") for path in JS.glob("*.js") if path != ICONS)
    asked = set(re.findall(r'\b(?:icon|macIcon|iconButton|barButton|rowIcon)\("([\w-]+)"', code))
    assert asked <= set(have), "用了 icons.js 里没有的图标，屏幕上是空的"
    # 提示条、对话框的图标是名字写在别处、当数据传过去的，那里的名字也要有
    passed = set(re.findall(r'"(tabler-[\w-]+)"', code))
    passed |= set(re.findall(r'\b(?:message|toast)\([^;\n]*?, "([a-zA-Z-]+)"', code))
    assert "connect" in passed and passed <= set(have), "提示条用了 icons.js 里没有的图标"
    unused = [name for name in have if f'"{name}"' not in code and not re.search(rf"\b{name}:", code)]
    assert not unused, "没有地方用的图标删掉"
