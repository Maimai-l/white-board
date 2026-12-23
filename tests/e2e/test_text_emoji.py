"""文字框里有表情时，粗体和自动换行都落在对的地方：重新打开之后、另一台设备上、导出的 PDF 里。

粗体和换行的位置按 UTF-16 数，一个表情占两个（docs/format.md「文字框」）；按字数去数的地方，
表情后面的粗体会整个丢掉或者错位。黑盒：像用户一样打字、选字、加粗，看画出来的分段和导出的字。
"""

from __future__ import annotations

import ctypes

import pytest

from e2e.support import open_pages, wait_online
from e2e.test_export_dialog import EXPORT, download
from e2e.test_export_pens_on_screen import paper
from e2e.test_text import EDITOR, TEXT_MAC, drag, wait_text

pdfium = pytest.importorskip("pypdfium2")
raw = pytest.importorskip("pypdfium2.raw")

FAMILY = "👨\u200d👩\u200d👧"  # 三个人用零宽连接符连成的一个表情
THUMB = "👍🏽"  # 带肤色

# 屏幕上照着画的分行，和每一行里哪些字是粗的（页面自己的排版函数，画布和编辑器都用它）
ROWS = """() => import('/inksync/text.js').then(({ textLines, runsOf }) => {
  const s = whiteboard.state.strokes.find((s) => s.tool === 'text');
  return textLines(s).map(({ start, end }) => ({ text: s.x.slice(start, end),
    bold: runsOf(s, start, end).filter((r) => r.bold).map((r) => s.x.slice(r.start, r.end)) }));
})"""


def bold_on(page):
    return [part for row in page.evaluate(ROWS) for part in row["bold"]]


def bolden(mac, after, count):
    """光标在末尾：往左跳过 ``after`` 个，再选中 ``count`` 个加粗。一个表情按一下方向键就过去了。"""
    for _ in range(after):
        mac.keyboard.press("ArrowLeft")
    for _ in range(count):
        mac.keyboard.press("Shift+ArrowLeft")
    mac.keyboard.press("Meta+b")


# 打的字，光标从末尾往左跳过几个，选中几个加粗，粗的应该是哪几个字
CASES = [
    ("好的😀", 0, 1, "😀"),
    ("😀好的", 0, 2, "好的"),
    ("好的😀", 0, 3, "好的😀"),
    ("😀😃😄结论", 0, 2, "结论"),
    ("答案" + THUMB + "对了", 0, 2, "对了"),
    (FAMILY + "合力" + FAMILY, 0, 2, "力" + FAMILY),
    ("一" + FAMILY + "二三", 1, 1, "二"),
]


@pytest.mark.webkit
@pytest.mark.parametrize(("text", "after", "count", "bold"), CASES)
def test_bold_next_to_emoji_is_still_there_after_reopening(browser, server, text, after, count, bold):
    mac, other = open_pages(browser, server.port)
    mac.click(TEXT_MAC)
    mac.mouse.click(400, 300)
    mac.wait_for_selector(EDITOR, state="visible")
    mac.keyboard.type(text)
    bolden(mac, after, count)
    mac.keyboard.press("Escape")
    mac.wait_for_selector(EDITOR, state="hidden")
    assert bold_on(mac) == [bold]
    wait_text(other, text)
    other.reload()  # 重新打开：字和粗体都从服务端来
    wait_online(other)
    wait_text(other, text)
    assert bold_on(other) == [bold]


def pdf_rows(body):
    """PDF 第一页上的字，按基线分行：每行的字和用粗体字体写的那几段。"""
    pdf = pdfium.PdfDocument(body)
    page = pdf[0]
    textpage = page.get_textpage()
    rows = {}
    name = ctypes.create_string_buffer(256)
    flags, x, y = ctypes.c_int(), ctypes.c_double(), ctypes.c_double()
    for i in range(raw.FPDFText_CountChars(textpage)):
        if raw.FPDFText_IsGenerated(textpage, i):
            continue  # pdfium 自己按位置补的空格和换行
        unit = raw.FPDFText_GetUnicode(textpage, i)
        raw.FPDFText_GetFontInfo(textpage, i, name, len(name), flags)
        assert raw.FPDFText_GetCharOrigin(textpage, i, x, y)
        rows.setdefault(round(y.value), []).append((unit, b"bold" in name.value.lower()))
    textpage.close()
    page.close()
    pdf.close()

    def joined(units):  # pdfium 有的版本把一个表情给成两个 UTF-16 单元，有的给成一个字
        return letters("".join(map(chr, units)).encode("utf-16-le", "surrogatepass").decode("utf-16-le"))

    out = []
    for _, chars in sorted(rows.items(), reverse=True):
        bold, last = [], False
        for unit, heavy in chars:
            if heavy and not last:
                bold.append([])
            if heavy:
                bold[-1].append(unit)
            last = heavy
        out.append({"text": joined([unit for unit, _ in chars]), "bold": [joined(part) for part in bold]})
    return out


def seen(text):
    """只留看得见的字：空格和零宽的连接符各家取字时处理得不一样。"""
    return "".join(text.split()).replace("\u200d", "").replace("\ufe0f", "")


def letters(text):
    """去掉表情：Mac 上的彩色表情没有轮廓，导出是一块空白，取出来不是原来的字。"""
    return "".join(ch for ch in seen(text) if "\0" < ch <= "\uffff")


def test_the_exported_pdf_breaks_lines_and_bolds_like_the_screen_around_emoji(browser, server, tmp_path):
    """定宽的框里表情出现在行首、行尾、连着几个，后面的字照样在同一处换行，粗体在同样的字上。"""
    mac, at = paper(browser, server, tmp_path)
    mac.keyboard.press("t")
    drag(mac, at(100, 100), at(230, 160))
    mac.wait_for_selector(EDITOR, state="visible")
    # 长的词和五个连着的表情各占一行，哪种字体的宽度都一样；短的跟在表情后面，同一行
    words = [
        "😀😃😄😁😆",
        "acceleration",
        THUMB,
        "Go",
        "displacement",
        "🎉🎉🎉🎉🎉",
        "temperature",
        FAMILY,
        "an",
        "experiments",
    ]
    for word in words:
        heavy = word in ("acceleration", "Go", "an", "experiments")
        if heavy:
            mac.keyboard.press("Meta+b")
        mac.keyboard.type(word)
        if heavy:
            mac.keyboard.press("Meta+b")
        if word != words[-1]:
            mac.keyboard.type(" ")
    mac.keyboard.press("Escape")
    mac.wait_for_selector(EDITOR, state="hidden")
    wait_text(mac, " ".join(words))
    screen = mac.evaluate(ROWS)
    assert [seen(row["text"]) for row in screen] == [
        "😀😃😄😁😆",
        "acceleration",
        THUMB + "Go",
        "displacement",
        "🎉🎉🎉🎉🎉",
        "temperature",
        seen(FAMILY) + "an",
        "experiments",
    ]
    assert [part for row in screen for part in row["bold"]] == ["acceleration", "Go", "an", "experiments"]
    mac.click(EXPORT)
    mac.wait_for_selector(".export-card")
    _name, body = download(mac, "导出 PDF")
    want = [{"text": letters(row["text"]), "bold": row["bold"]} for row in screen]
    assert pdf_rows(body) == want


def test_a_position_inside_an_emoji_does_not_tear_it_apart(browser, server):
    """旧数据或别的程序给的位置落在一个表情中间：当成在表情前面，屏幕上不出现半个表情。"""
    mac, other = open_pages(browser, server.port)
    text = "好的😀" + FAMILY + "对"
    mac.evaluate(
        "(x) => whiteboard.insertStrokes([{ id: 'inside', tool: 'text', color: '#1b1b1f', w: 1,"
        " p: [0, 0, 0, 400, 40, 0], x, fs: 18, b: [0, 3], br: [3, 9] }])",
        text,
    )
    wait_text(other, text)
    for page in (mac, other):
        assert [row["text"] for row in page.evaluate(ROWS)] == ["好的", "😀", FAMILY + "对"]
        assert bold_on(page) == ["好的"]
