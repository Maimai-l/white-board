"""2026-12-22 独立审校找出的测试缺口里，浏览器里测不到的两块（只在 Mac 上跑的代码，用假的系统接口测）。

- 窗口的事件接到了红绿灯和页面上（whiteboard/titlebar.py 的 install）。摆放本身在 test_titlebar.py。
- Mac 上给苹方没有的字找字体（whiteboard/textpdf.py 的 _mac_substitute）。真的字体在发版检查表里对照。
"""

from __future__ import annotations

import sys
import types

import pytest

from test_textpdf import make_blank_pdf, page_text, text_box, tiny_font
from test_titlebar import Rect, Window, fake_appkit
from whiteboard import docs, textpdf, titlebar

# ------------------------------------------------------------------- 标题栏


class Event:
    """pywebview 的窗口事件：``+=`` 挂上，``set`` 触发。"""

    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def set(self, *args):
        for handler in self.handlers:
            handler(*args)


class Main:
    """主线程排着的活：callAfter 放进来，run 一起做完。"""

    def __init__(self):
        self.queue = []

    def callAfter(self, job, *args):
        self.queue.append(lambda: job(*args))

    def run(self):
        while self.queue:
            self.queue.pop(0)()


@pytest.fixture
def installed(monkeypatch):
    """装好事件、还没显示的窗口：``(pywebview 的窗口, 主线程, 系统挪一下窗口里的东西)``。"""
    fake_appkit(monkeypatch)
    watchers = []
    center = types.SimpleNamespace(
        addObserverForName_object_queue_usingBlock_=lambda _name, view, _queue, block: watchers.append((view, block))
    )
    module = sys.modules["AppKit"]
    module.NSNotificationCenter = types.SimpleNamespace(defaultCenter=lambda: center)
    module.NSViewFrameDidChangeNotification = "frame"
    main = Main()
    monkeypatch.setitem(sys.modules, "PyObjCTools", types.SimpleNamespace(AppHelper=main))
    monkeypatch.setattr(sys, "platform", "darwin")

    names = ("before_show", "shown", "resized", "maximized", "restored")
    scripts = []
    window = types.SimpleNamespace(
        native=None,
        events=types.SimpleNamespace(**{name: Event() for name in names}),
        evaluate_js=scripts.append,
        scripts=scripts,
    )
    titlebar.install(window)
    window.native = Window()

    def system_moves(view, frame):
        view.setFrame_(frame)
        for watched, block in watchers:
            if watched is view:
                block(None)

    return window, main, system_moves


def lights(window):
    return [(button.frame().origin.x, button.frame().origin.y) for button in window.native.buttons]


PLACED = [(20, 18), (42, 18), (64, 18)]


def scatter(window):
    """系统按默认位置重排：全屏来回、改窗口大小时都会。"""
    for index, button in enumerate(window.native.buttons):
        button.setFrame_(Rect(7 + 20 * index, 6, 14, 16))


def test_the_lights_are_in_place_when_the_window_appears_and_stay_there(installed):
    window, main, system_moves = installed
    window.events.before_show.set()
    assert lights(window) == PLACED  # 不等主线程的下一轮：窗口露出来的那一刻就在位置上
    # 窗口开着的时候切换深浅外观：系统放回默认位置，马上又摆好
    system_moves(window.native.buttons[0], Rect(7, 6, 14, 16))
    assert lights(window) == PLACED
    for event, args in (("shown", ()), ("resized", (1000, 700))):
        main.run()
        scatter(window)
        getattr(window.events, event).set(*args)
        main.run()
        assert lights(window) == PLACED, event


def test_full_screen_tells_the_page_and_the_lights_come_back_after_it(installed):
    """全屏时没有红绿灯，页面的顶栏不用给它们让位；退出全屏两样都恢复。"""
    window, main, _ = installed
    window.events.before_show.set()
    main.run()
    window.native.mask = titlebar.FULLSCREEN_MASK
    window.events.maximized.set()
    main.run()
    assert window.scripts == ["document.documentElement.dataset.window = 'full'"]

    scatter(window)
    window.native.mask = 0
    window.events.restored.set()
    main.run()
    assert window.scripts[1:] == ["document.documentElement.dataset.window = 'inset'"]
    assert lights(window) == PLACED


# --------------------------------------------------------------- 苹方没有的字


@pytest.fixture
def mac_fonts(tmp_path, monkeypatch):
    """假的 CoreText：``answers[字] = (字体文件, PostScript 名)``，问过的记在 ``asked``。主字体里只有 a。"""
    from whiteboard import inkraster

    answers, asked = {}, []

    def create_for_string(base, ch, span):
        asked.append((base, ch, span))
        path, name = answers[ch]
        return types.SimpleNamespace(fontName=lambda: name, path=path)

    def copy_attribute(found, key):
        assert key == "NSCTFontFileURLAttribute"
        return types.SimpleNamespace(path=lambda: found.path)

    font = types.SimpleNamespace(fontWithName_size_=lambda name, _size: name)
    monkeypatch.setitem(sys.modules, "AppKit", types.SimpleNamespace(NSFont=font))
    functions = {"CTFontCreateForString": create_for_string, "CTFontCopyAttribute": copy_attribute}
    monkeypatch.setattr(textpdf, "_core_text", lambda: functions)
    main = tiny_font(tmp_path / "main.ttf", "a")
    monkeypatch.setattr(textpdf, "font_chain", lambda: (textpdf.FacePair(main, None),))
    monkeypatch.setattr(textpdf.sys, "platform", "darwin")
    textpdf._substitute.cache_clear()

    def dark(stroke):
        from PIL import Image

        canvas = Image.new("RGBA", (300, 120), (255, 255, 255, 255))
        inkraster.paint_strokes(canvas, [stroke])
        return sum(canvas.convert("L").histogram()[:100])

    yield types.SimpleNamespace(answers=answers, asked=asked, dark=dark, path=tmp_path)
    textpdf._substitute.cache_clear()


@pytest.mark.parametrize("bold", [False, True])
def test_a_mac_exports_characters_pingfang_lacks(mac_fonts, caplog, bold):
    """韩文、⇒ 用系统在屏幕上换的那个字体；粗体时那个字体没有粗的，描粗。"""
    tiny_font(mac_fonts.path / "other.ttf", "한⇒")
    for ch in "한⇒":
        mac_fonts.answers[ch] = (str(mac_fonts.path / "other.ttf"), "Tiny-Regular")
    box = text_box(0, "한⇒", **({"b": [0, 2]} if bold else {}))
    path = docs.export_pdf(make_blank_pdf(mac_fonts.path / "blank.pdf"), [box], mac_fonts.path / "out.pdf")
    assert page_text(path.read_bytes()) == "한⇒"
    assert "没有字形" not in caplog.text
    base = "PingFangSC-Semibold" if bold else "PingFangSC-Regular"
    assert {(font, ch, span) for font, ch, span in mac_fonts.asked} == {(base, ch, (0, 1)) for ch in "한⇒"}
    if bold:
        assert mac_fonts.dark(box) > mac_fonts.dark(text_box(0, "한⇒")) * 1.05


def test_a_mac_asks_for_an_astral_character_as_a_pair(mac_fonts):
    """CoreText 按 UTF-16 数长度：𝑎 占两个单位，按一个问会得到占位字体。"""
    tiny_font(mac_fonts.path / "math.ttf", "𝑎")
    mac_fonts.answers["𝑎"] = (str(mac_fonts.path / "math.ttf"), "Tiny-Regular")
    assert mac_fonts.dark(text_box(0, "𝑎")) > 50
    assert [span for _, _, span in mac_fonts.asked] == [(0, 2)]


def test_the_placeholder_font_of_a_mac_is_not_exported(mac_fonts, caplog):
    """哪个字体都没有的字，系统给的是 LastResort：它「有」每一个字，画出来却是方框。记一行日志，不嵌它。"""
    tiny_font(mac_fonts.path / "LastResort.ttf", "\ue123")
    mac_fonts.answers["\ue123"] = (str(mac_fonts.path / "LastResort.ttf"), "LastResort")
    content = textpdf.text_content([text_box(0, "a\ue123")])
    assert "没有字形" in caplog.text
    assert len(content.fonts) == 1  # 只嵌了主字体


def test_a_font_of_pictures_is_not_embedded(mac_fonts, caplog):
    """字体里只有图片的字，放不进 PDF 的文字：当成没有，记一行日志，别的字照常。苹果的彩色表情另外画（emoji.py）。"""
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables.DefaultTable import DefaultTable

    tiny_font(mac_fonts.path / "tiny.ttf", "✿")
    font = TTFont(str(mac_fonts.path / "tiny.ttf"))
    font["sbix"] = DefaultTable("sbix")
    font["sbix"].data = b"\0\1\0\1\0\0\0\0"
    font.save(str(mac_fonts.path / "emoji.ttf"))
    mac_fonts.answers["✿"] = (str(mac_fonts.path / "emoji.ttf"), "Tiny-Regular")
    content = textpdf.text_content([text_box(0, "a✿")])
    assert "没有字形" in caplog.text
    assert len(content.fonts) == 1


def test_bold_characters_from_another_font_ask_for_its_bold(mac_fonts, monkeypatch):
    """Mac 以外（从源码在 Linux 上跑）：粗体的字先找那个字体的粗体，找到了就用它。"""
    monkeypatch.setattr(textpdf.sys, "platform", "linux")
    faces = {"normal": tiny_font(mac_fonts.path / "n.ttf", "한"), "bold": tiny_font(mac_fonts.path / "b.ttf", "한")}
    monkeypatch.setattr(
        textpdf, "_fc_match", lambda pattern: faces["bold" if ":weight=demibold" in pattern else "normal"]
    )
    used = []
    shared = textpdf._shared_face
    monkeypatch.setattr(textpdf, "_shared_face", lambda path, index: used.append(path) or shared(path, index))
    textpdf.text_content([text_box(0, "한")])
    textpdf.text_content([text_box(0, "한", b=[0, 1])])
    assert used == [faces["normal"].path, faces["bold"].path]
