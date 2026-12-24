"""界面文字按 docs/ui-text.md 写：不用全角括号和引号，短语里不加标点，不用口语。

扫描页面脚本里的字符串字面量、HTML 页面里的文字和 iPad 外壳（Swift）里的字符串，找出 docs/ui-text.md 不允许的全角符号和明确的口语。
注释、以及 reportError(…) / reportNote(…) / console.*(…) / NSLog(…) 的参数是给开发者看的日志，不算界面文字。
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "whiteboard" / "web"
SCRIPTS = sorted((WEB / "static" / "js").glob("*.js")) + sorted(
    (ROOT / "packages" / "inksync" / "inksync" / "web").glob("*.js")
)
PAGES = sorted(WEB.glob("*.html"))
SHELL = sorted((ROOT / "ipad" / "Whiteboard").glob("*.swift"))

# 括号和引号在界面上一律不用；冒号、逗号、句号说明文字写成了一句话，也不用
FORBIDDEN = re.compile("[「」『』《》（）：，。]")

# 参数是日志、不显示在界面上的调用
LOG_CALLS = re.compile(r"^(reportError|reportNote|console\.\w+)$")

# 明确是口语的词，和该用的标准说法（docs/ui-text.md 第 8 条）。只收不会误伤的：拿不准的不放进来
COLLOQUIAL = {
    "打不开": "无法打开",
    "连不上": "无法连接",
    "连接不到": "无法连接",
    "连上": "连接",
    "读不出": "无法读取",
    "没能": "无法",
    "还没有": "暂无",
    "已经有": "已存在",
    "不对": "不正确",
    "一起换": "同步切换",
    "彻底删除": "永久删除",
    "是空的": "为空",
    "里面的": "其中的",
    "页里选": "选择前几页",
    "拆成几份": "拆分",
    "装上": "安装",
    "以后再说": "稍后",
}

# 暂时放过的口语：(文件, 那一处完整的文字) → 为什么。改掉之后测试会提醒把那一行从这里删掉
WAIVED: dict[tuple[str, str], str] = {
    ("whiteboard/web/static/js/ui-feedback.js", "连上 Mac 后自动提交"): "用户 2026-12-23 定稿的设计稿里的原话（030）",
}

# 正则字面量不扫（page-range.js 的分隔符要认用户敲的全角逗号和顿号），所以不需要例外名单。


def _callee(code: str, end: int) -> str:
    """``(`` 前面紧挨着的名字，例如 ``console.warn``。"""
    m = re.search(r"([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)\s*$", code[max(0, end - 200) : end])
    return re.sub(r"\s+", "", m.group(1)) if m else ""


_REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_KEYWORDS = {"return", "typeof", "case", "in", "of", "new", "delete", "void", "throw"}


def js_strings(source: str) -> list[tuple[int, str, bool]]:
    """JS 源码里的字符串字面量：(行号, 文字, 是否在日志调用的参数里)。

    模板字符串只取文字部分，``${…}`` 里的表达式照常扫描。正则字面量跳过。
    """
    out: list[tuple[int, str, bool]] = []
    stack: list[str] = []  # 每层括号：调用名（"(" 才有）或 "{" / "[" / "${"
    i, n = 0, len(source)

    def in_log() -> bool:
        return any(LOG_CALLS.match(s) for s in stack)

    def prev_significant(pos: int) -> str:
        j = pos - 1
        while j >= 0 and source[j] in " \t\r\n":
            j -= 1
        if j < 0:
            return "("
        if source[j].isalnum() or source[j] in "_$":
            m = re.search(r"[A-Za-z_$][\w$]*$", source[max(0, j - 63) : j + 1])
            return m.group(0) if m else "x"
        return source[j]

    def read_template(pos: int) -> int:
        """从 ` 后面开始读，读到 ` 或 ${ 为止，返回停下的位置。"""
        start = pos
        buf = []
        while pos < n:
            c = source[pos]
            if c == "\\":
                buf.append(source[pos : pos + 2])
                pos += 2
                continue
            if c == "`":
                out.append((source.count("\n", 0, start) + 1, "".join(buf), in_log()))
                return pos + 1
            if c == "$" and source[pos + 1 : pos + 2] == "{":
                out.append((source.count("\n", 0, start) + 1, "".join(buf), in_log()))
                stack.append("${")
                return pos + 2
            buf.append(c)
            pos += 1
        return pos

    while i < n:
        c = source[i]
        nxt = source[i + 1 : i + 2]
        if c == "/" and nxt == "/":
            i = source.find("\n", i)
            i = n if i < 0 else i
        elif c == "/" and nxt == "*":
            i = source.find("*/", i + 2)
            i = n if i < 0 else i + 2
        elif c == "/" and (prev_significant(i) in _REGEX_BEFORE or prev_significant(i) in _REGEX_KEYWORDS):
            j, in_class = i + 1, False
            while j < n:
                if source[j] == "\\":
                    j += 2
                    continue
                if source[j] == "[":
                    in_class = True
                elif source[j] == "]":
                    in_class = False
                elif source[j] == "/" and not in_class:
                    break
                elif source[j] == "\n":
                    break
                j += 1
            i = j + 1
        elif c in "\"'":
            j = i + 1
            while j < n and source[j] != c:
                j += 2 if source[j] == "\\" else 1
            out.append((source.count("\n", 0, i) + 1, source[i + 1 : j], in_log()))
            i = j + 1
        elif c == "`":
            i = read_template(i + 1)
        elif c == "(":
            stack.append(_callee(source, i) or "(")
            i += 1
        elif c in "[{":
            stack.append(c)
            i += 1
        elif c in ")]}":
            top = stack.pop() if stack else ""
            i += 1
            if c == "}" and top == "${":
                i = read_template(i)
        else:
            i += 1
    return out


class _Text(HTMLParser):
    """HTML 里显示出来的文字和会读出来或显示的属性。脚本和样式另算。"""

    ATTRS = {"title", "aria-label", "placeholder", "alt", "value", "content"}

    def __init__(self) -> None:
        super().__init__()
        self.items: list[tuple[int, str]] = []
        self.skip = 0
        self.scripts: list[tuple[int, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        for name, value in attrs:
            if name in self.ATTRS and value:
                self.items.append((self.getpos()[0], value))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_data(self, data):
        if self.skip:
            if data.strip():
                self.scripts.append((self.getpos()[0], data))
        elif data.strip():
            self.items.append((self.getpos()[0], data))


def interface_texts() -> list[tuple[str, int, str]]:
    """界面上的每一处文字：(文件, 行号, 文字)。"""
    found = []
    for path in SCRIPTS:
        name = str(path.relative_to(ROOT))
        found += [(name, line, text.strip()) for line, text in script_texts(path.read_text(encoding="utf-8"))]
    for path in PAGES:
        parser = _Text()
        parser.feed(path.read_text(encoding="utf-8"))
        texts = list(parser.items)
        for line, script in parser.scripts:
            texts += [(line + ln - 1, t) for ln, t in script_texts(script)]
        found += [(str(path.relative_to(ROOT)), line, text.strip()) for line, text in texts]
    for path in SHELL:
        name = str(path.relative_to(ROOT))
        found += [(name, line, text.strip()) for line, text in swift_texts(path.read_text(encoding="utf-8"))]
    return found


def swift_texts(source: str) -> list[tuple[int, str]]:
    """外壳里不是日志的字符串：(行号, 文字)。注释和 NSLog 那几行不算；外壳的代码里一条 NSLog 都写在一行。"""
    found = []
    for number, line in enumerate(source.splitlines(), 1):
        if line.lstrip().startswith("//") or "NSLog(" in line:
            continue
        found += [(number, text) for text in re.findall(r'"((?:[^"\\]|\\.)*)"', line)]
    return found


def script_texts(source: str) -> list[tuple[int, str]]:
    """脚本里不是日志的字符串：(行号, 文字)。"""
    return [(line, text) for line, text, logged in js_strings(source) if not logged]


def colloquial(texts, waived) -> tuple[list[str], list[tuple[str, str]]]:
    """``texts`` 里的口语（``waived`` 里的不算），和 ``waived`` 里已经用不着的那几条。"""
    found, used = [], set()
    for name, line, text in texts:
        words = [word for word in COLLOQUIAL if word in text]
        if words and (name, text) in waived:
            used.add((name, text))
        elif words:
            found.append(f"{name}:{line}: {text!r}（{'，'.join(f'{w} 改成 {COLLOQUIAL[w]}' for w in words)}）")
    return found, [key for key in waived if key not in used]


def test_interface_text_has_no_full_width_brackets_or_sentence_punctuation():
    found = [f"{name}:{line}: {text!r}" for name, line, text in interface_texts() if FORBIDDEN.search(text)]
    assert not found, "界面文字不合 docs/ui-text.md：\n" + "\n".join(found)


def test_interface_text_uses_standard_wording():
    found, unused = colloquial(interface_texts(), WAIVED)
    assert not found, "界面文字里有口语，见 docs/ui-text.md 第 8 条：\n" + "\n".join(found)
    assert not unused, f"这些口语已经改掉了，从 WAIVED 里删掉：{unused}"


@pytest.mark.parametrize("word", COLLOQUIAL)
def test_each_colloquial_word_is_caught_and_its_replacement_is_not(word):
    source = f'message("{word}了");\nmessage(`{word} ${{name}}`);\nmessage("{COLLOQUIAL[word]}");'
    texts = [("a.js", line, text) for line, text in script_texts(source)]
    found, _ = colloquial(texts, {})
    assert [entry.split(":")[1] for entry in found] == ["1", "2"]


def test_logs_and_comments_may_be_colloquial():
    source = """// 打不开就算了
    /* 连不上 */ reportError("app 打不开", { m: "没能" }); reportNote("还没有", {}); console.warn(`连不上 ${x}`);
    message("无法打开");"""
    texts = [("a.js", line, text) for line, text in script_texts(source)]
    assert "无法打开" in [text for _, _, text in texts]
    assert colloquial(texts, {}) == ([], [])


def test_the_ipad_shell_is_checked_too_but_not_its_log():
    source = """// 打不开就算了
        NSLog("打不开 %@，再试", name)
        alert(title: "打不开 \\(name)", message: "点「更新」")"""
    texts = [("Shell.swift", line, text) for line, text in swift_texts(source)]
    assert [(line, text) for _, line, text in texts] == [(3, "打不开 \\(name)"), (3, "点「更新」")]
    assert len(colloquial(texts, {})[0]) == 1 and FORBIDDEN.search(texts[1][2])
    assert any(name.endswith("ShellViewController.swift") for name, _, _ in interface_texts())


def test_a_waiver_covers_one_text_in_one_file_and_is_reported_once_it_is_unused():
    waived = {("a.js", "打不开"): "原因"}
    assert colloquial([("a.js", 1, "打不开"), ("a.js", 9, "打不开")], waived) == ([], [])
    # 别的文件、别的文字不放过；放过的那处已经改掉，名单里就该删
    found, unused = colloquial([("b.js", 1, "打不开"), ("a.js", 2, "打不开白板"), ("a.js", 3, "无法打开")], waived)
    assert [entry.split(": ")[0] for entry in found] == ["b.js:1", "a.js:2"]
    assert unused == [("a.js", "打不开")]


def test_the_waivers_say_why():
    assert all(reason.strip() for reason in WAIVED.values())


@pytest.mark.parametrize(
    "source, expected",
    [
        ('a("导出失败");', [("导出失败", False)]),
        ('reportError("导出失败：x", { m: "y" });', [("导出失败：x", True), ("y", True)]),
        ("console.warn(`读不到 ${f('k')}：x`);", [("读不到 ", True), ("k", True), ("：x", True)]),
        ("x = /[，、]/; y = '已选';", [("已选", False)]),
        ("// 注释：'a'\nz = 'b';", [("b", False)]),
        ("t = `${n} 页`;", [("", False), (" 页", False)]),
    ],
)
def test_js_strings_finds_literals_and_log_arguments(source, expected):
    assert [(text, logged) for _, text, logged in js_strings(source)] == expected
