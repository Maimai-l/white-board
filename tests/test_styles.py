"""白板页面的样式分在几个文件里（``whiteboard/web/static/css/``），引用的顺序就是层叠的顺序：
同样权重的规则后面的压过前面的，换个顺序或漏掉一个，界面会悄悄变样。这里把顺序写死。
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "whiteboard" / "web"
CSS = WEB / "static" / "css"

# Mac 的几份压过前面通用的，narrow（iPad 分屏）压过所有
ORDER = [
    "base",  # 颜色和尺寸的变量、画布、尺子、基础控件
    "picker",  # 笔具盘，和界面各层的上下关系
    "popups",  # 弹出框、暗底、权限那几行
    "library",  # 白板库
    "menus",  # 菜单、拖文件进来、消息条、确认框、诊断
    "export",  # 导出对话框、调整页框
    "frame",  # 外框（顶栏、左上角一条）、面板、消息条的位置
    "motion",  # 动效
    "settings",  # 白板库里的设置页
    "tools",  # 页码滑条、套索、文字
    "mac",  # Mac 的顶栏、选项条、菜单、面板
    "mac-library",  # Mac 的白板库、确认框
    "mac-export",  # Mac 的导出和导入、界面的字体
    "feedback",  # 提交反馈的窗口、提示和设置里的一组
    "narrow",  # iPad 分屏
]


def test_the_page_loads_every_style_file_in_a_fixed_order():
    html = (WEB / "index.html").read_text("utf-8")
    assert re.findall(r'<link rel="stylesheet" href="/static/css/([^"]+)\.css">', html) == ORDER
    assert html.count("stylesheet") == len(ORDER), "样式只用上面这种写法引用"
    assert sorted(path.stem for path in CSS.glob("*.css")) == sorted(ORDER), "有样式文件没有被引用"


def test_every_style_file_is_whole():
    """切开或移动时少了半个括号，浏览器会丢掉后面的规则，不报错。"""
    for path in CSS.glob("*.css"):
        text = re.sub(r"/\*.*?\*/", "", path.read_text("utf-8"), flags=re.S)
        assert "/*" not in text and "*/" not in text, f"{path.name}：注释没有配对"
        assert text.count("{") == text.count("}"), f"{path.name}：括号没有配对"
        assert "@import" not in text, f"{path.name}：不用 @import，它会让下载排队"


def test_buttons_and_the_search_box_look_the_same_on_ipados_15():
    """iPadOS 15 的 Safari 给按钮和输入框默认加外边距、在搜索框里自带一个放大镜，``base.css`` 里去掉。

    只能查规则写着没有：测试用的 Chromium 和 WebKit 都是新的，本来就没有这两样，去掉规则排出来也一样；
    要看真的效果得有一台停在 iPadOS 15 的 iPad。
    """
    base = re.sub(r"/\*.*?\*/", "", (CSS / "base.css").read_text("utf-8"), flags=re.S)
    rules = {" ".join(name.split()): " ".join(body.split()) for name, body in re.findall(r"([^{}]+){([^{}]*)}", base)}
    controls = ':where(button, select, textarea, input:not([type="checkbox"], [type="radio"]))'
    assert rules.get(controls) == "margin: 0;"
    assert rules.get('input[type="search"]::-webkit-search-decoration') == "display: none;"
