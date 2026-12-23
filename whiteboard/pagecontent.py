"""PDF 一页的内容流画完以后，还有什么没收拾干净。

导出把笔迹接在原件的内容流后面。原件少写了 ``Q``、``ET``、``EMC``，笔迹就落在它的坐标系、文字对象或者
图层里：缩小、错位、跟着图层隐藏。:func:`ending` 数一遍，说出前后各补什么；说不准的由 ``docs.export_pdf``
把原内容整个包成一个表单。能补就不包：带无障碍标签的页，标签指的是页面自己的内容流，包起来就断了。
"""

from __future__ import annotations

import re
import zlib
from array import array
from typing import Dict, List, NamedTuple, Optional

# 词的边界照 pdfium 的字符表：0x80 和 0xFF 也算空白
_SPACE = rb"\x00\t\n\x0c\r \x80\xff"
_BREAK = _SPACE + rb"()<>\[\]{}%"
_AFTER = rb"(?![^/" + _BREAK + rb"])"  # 操作符后面要断开


def _word(first: bytes, rest: bytes = b"") -> bytes:
    """一个操作符：第一个字母已经读过了，往回看它前面是不是断开的（/ 后面的是名字，不算）。"""
    return rb"(?:(?<=[" + _BREAK + rb"]" + first + rb")|(?<=\A" + first + rb"))" + rest + _AFTER


# 要停下来看的记号。开头写成一个字符集：正则引擎会成片跳过别的字节，图纸里几百万个画线的操作符才不用
# 一个个拿出来（写成「前面是边界」开头的要慢十倍）
_MARK = re.compile(
    rb"[(%<>\[\]qQBE](?:(?<=[(%<>\[\]])|"
    + rb"|".join([_word(rb"[qQ]"), _word(rb"B", rb"(?:I|T|DC|MC)"), _word(rb"E", rb"(?:T|MC)")])
    + rb")"
)
# 一整个字符串，或者只有数字和字符串的数组（TJ 用的），后面隔着数字、名字和 T 开头的文字操作符还可以再接：
# 文字多的页几乎都是这些，一次跳过一长串。里面还套着括号的走慢的那条路
_STRING = rb"\([^()\\]*(?:\\.[^()\\]*)*\)"
_NUMBERS = rb"[-+.\d" + _SPACE + rb"]*"
_SHOWN = rb"(?:%s|\[%s(?:(?:%s|<[\da-fA-F]*>)%s)*\])" % (_STRING, _NUMBERS, _STRING, _NUMBERS)
# 名字后面也要断开：不然 /F12 的 12 又能算名字又能算数字，遇到故意写坏的内容会试无数遍
_TEXT_WORDS = _NUMBERS + rb"(?:(?:/[^/" + _BREAK + rb"]*|T[a-zA-Z*])" + _AFTER + _NUMBERS + rb")*"
_TEXT_RUN = re.compile(_SHOWN + rb"(?:" + _TEXT_WORDS + _SHOWN + rb"){0,500}", re.S)
_LINE_END = re.compile(rb"[\r\n]")
_STRING_MARK = re.compile(rb"\\.|[()]", re.S)
_SOLID = re.compile(rb"[^" + _SPACE + rb"]")
# 一段里最后一个画路径、收路径的操作符：路径没收尾的话，后面接着画的东西会和它连成一条
_LAST_PATH = re.compile(
    rb"(?s:.*)(?:\A|(?<=[" + _BREAK + rb"]))(?:(re|[mlcvyh]|W\*?)|[fbB]\*?|[FSsn])" + _AFTER,
)


class Ending(NamedTuple):
    """原内容前后各补什么，补完以后绘图状态和一开始一样。"""

    before: bytes
    after: bytes

    @property
    def tidy(self) -> bool:
        """原内容自己就收拾干净了，补的只是我们隔开用的一对 ``q``、``Q``。"""
        return self.before == b"q\n" and self.after == b"Q\n"


def ending(content: bytes) -> Optional[Ending]:
    """这段内容流前后各补什么。说不准时返回 None，宁可多返回：那时整个包起来，一定是对的，只是多一层。

    返回 None 的：没写完的字符串、数组和字典；后面还画了东西的多余的 ``Q``；找不到结尾的内嵌图片。
    """
    pos = extra = 0
    # 还没收的 q、BT、BMC / BDC 在哪里，按收它的操作符分开放：收的时候只收同一种里最近的一个，不用往回找
    opened: Dict[bytes, List[int]] = {b"Q": [], b"ET": [], b"EMC": []}
    brackets: List[bytes] = []
    gaps = array("Q")  # 记号之间的每一段，开头、结尾
    changed = False  # 最外层（不在 q 里）写过东西，绘图状态可能变了
    final = False  # 遇到了多余的 Q，而且最外层变过：后面再画什么就不对了
    comment = False
    while True:
        mark = _MARK.search(content, pos)
        start = mark.start() if mark else len(content)
        gaps.extend((pos, start))
        token = mark.group() if mark else b""
        if final or not (changed or opened[b"Q"]):
            if token not in (b"", b"q", b"Q", b"%") or _SOLID.search(content, pos, start):
                if final:
                    return None
                changed = True
        if mark is None:
            break
        pos = mark.end()
        if token in (b"(", b"[") and not brackets:
            run = _TEXT_RUN.match(content, start)
            if run:
                pos = run.end()
                continue
        if token == b"(":
            level = 1
            while level:
                paren = _STRING_MARK.search(content, pos)
                if paren is None:
                    return None
                pos = paren.end()
                level += {b"(": 1, b")": -1}.get(paren.group(), 0)
        elif token == b"%":
            end = _LINE_END.search(content, pos)
            if end is None:
                comment = True  # 一直到最后：接着写之前要换行
                break
            pos = end.end()
        elif token == b"<":
            if content.startswith(b"<", pos):
                pos += 1
                brackets.append(b">")
                continue
            pos = content.find(b">", pos) + 1
            if not pos:
                return None
        elif token == b"[":
            brackets.append(b"]")
        elif token == b"]" or (token == b">" and content.startswith(b">", pos)):
            pos += token == b">"
            if not brackets or brackets.pop() != token:
                return None
        elif token == b">":
            continue
        elif brackets:
            return None
        elif token == b"q":
            opened[b"Q"].append(start)
        elif token == b"Q":
            if opened[b"Q"]:
                opened[b"Q"].pop()
            else:
                # 多余的 Q：阅读器不理它，可是会把我们加的 q 弹掉。前面多垫一个 q 给它弹；
                # 弹回去的是一开始的状态，所以只有最外层没变过，或者后面不再画东西时才行
                extra += 1
                final = changed
        elif token == b"BT":
            if not opened[b"ET"]:  # BT 不能套 BT，再来一个只是重新开始
                opened[b"ET"].append(start)
        elif token in (b"BDC", b"BMC"):
            opened[b"EMC"].append(start)
        elif token in (b"ET", b"EMC"):
            if opened[token]:  # 没有可收的就不理，和阅读器一样
                opened[token].pop()
        else:
            end = _image_end(content, pos)
            if end is None:
                return None
            pos = end
    if brackets:
        return None
    after = [b"n"] if _path_open(content, gaps) else []  # 画了一半的路径本来就不显示，丢掉
    left = [(start, closer) for closer, starts in opened.items() for start in starts]
    after += [closer for _start, closer in sorted(left, reverse=True)]  # 后开的先收
    after.append(b"Q")
    return Ending(b"q\n" * (1 + extra), b"\n" * comment + b"\n".join(after) + b"\n")


def _path_open(content: bytes, gaps) -> bool:
    view = memoryview(content)
    for index in range(len(gaps) - 2, -1, -2):
        last = _LAST_PATH.match(view[gaps[index] : gaps[index + 1]])
        if last:
            return last.group(1) is not None
    return False


# ------------------------------------------------------------------ 内嵌图片

# 名字、数字后面都要断开，理由和 _TEXT_WORDS 一样
_KEY = rb"/([^/" + _BREAK + rb"]+)" + _AFTER + rb"[" + _SPACE + rb"]*"
_VALUE = rb"((?:/[^/%s]*|[-+.\d]+|true|false|null)%s|\[[^\[\]()%%]*\]|<<[^<>()%%]*>>)" % (_BREAK, _AFTER)
_IMAGE_ENTRY = re.compile(rb"[" + _SPACE + rb"]*" + _KEY + _VALUE)
_IMAGE_DATA = re.compile(rb"[" + _SPACE + rb"]*ID" + _AFTER)
_IMAGE_END = re.compile(rb"[" + _SPACE + rb"]*EI" + _AFTER)
_LOOSE_END = re.compile(rb"(?<=[" + _SPACE + rb"])EI(?=[" + _SPACE + rb"]|\Z)")
_NAME = re.compile(rb"/([^/%s]+)" % _BREAK)
_TEXT = re.compile(rb"[\t\n\x0c\r -~]*\Z")
_SHORT = {
    b"Width": b"W",
    b"Height": b"H",
    b"BitsPerComponent": b"BPC",
    b"ColorSpace": b"CS",
    b"Filter": b"F",
    b"ImageMask": b"IM",
}
_CHANNELS = {
    b"G": 1,
    b"DeviceGray": 1,
    b"CalGray": 1,
    b"I": 1,
    b"Indexed": 1,
    b"RGB": 3,
    b"DeviceRGB": 3,
    b"CalRGB": 3,
    b"Lab": 3,
    b"CMYK": 4,
    b"DeviceCMYK": 4,
}


def _image_end(content: bytes, pos: int) -> Optional[int]:
    """内嵌图片在哪里结束（``EI`` 后面）。``pos`` 在 ``BI`` 后面。说不准的返回 None。

    数据是二进制，里面可以恰好有 ``EI``：先按宽高、位深、压缩方式算出数据有多长，后面紧跟着 ``EI`` 才算数。
    算不出长度的（CCF、LZW、DCT、颜色空间是页面资源里的名字）看第一个单独成词的 ``EI``：后面跟着的都是文字才算。
    不像文字的说不准：可能是数据里恰好有 ``EI``，也可能紧跟着又是一张图片，往后找会把中间的 ``q``、``BT`` 当成数据跳过。
    """
    entries: Dict[bytes, bytes] = {}
    while entry := _IMAGE_ENTRY.match(content, pos):
        entries[_SHORT.get(entry.group(1), entry.group(1))] = entry.group(2)
        pos = entry.end()
    head = _IMAGE_DATA.match(content, pos)
    if head is None:
        return None
    start = head.end()
    if _SOLID.match(content, start) is None:
        start += 1  # ID 后面隔一个空白
    try:
        end = _data_end(content, start, entries)
    except (ValueError, zlib.error):  # 忽略：图片写坏了，说不准结尾，整个包起来
        return None
    if end is not None:
        found = _IMAGE_END.match(content, end)
        return found.end() if found else None
    found = _LOOSE_END.search(content, start)
    if found and _TEXT.match(content[found.end() : found.end() + 64]):
        return found.end()
    return None


def _data_end(content: bytes, start: int, entries: Dict[bytes, bytes]) -> Optional[int]:
    """图片数据到哪里为止；这种写法算不出来的是 None，数据坏了抛 ``ValueError``、``zlib.error``。"""
    filters = _NAME.findall(entries.get(b"F", b""))
    if filters:
        # 有好几层时，最外面的一层决定文件里有多长
        if filters[0] in (b"Fl", b"FlateDecode"):
            return _flate_end(content, start)
        closing = {b"AHx": b">", b"ASCIIHexDecode": b">", b"A85": b"~>", b"ASCII85Decode": b"~>"}.get(filters[0])
        return content.index(closing, start) + len(closing) if closing else None
    width, height = int(entries.get(b"W", b"")), int(entries.get(b"H", b""))
    if entries.get(b"IM") == b"true":
        bits = 1
    else:
        names = _NAME.findall(entries.get(b"CS", b""))
        if not names or names[0] not in _CHANNELS:
            return None
        bits = _CHANNELS[names[0]] * int(entries.get(b"BPC", b""))
    if width <= 0 or height <= 0 or bits <= 0:
        raise ValueError("图片没有大小")
    return start + (width * bits + 7) // 8 * height


def _flate_end(content: bytes, start: int) -> int:
    engine = zlib.decompressobj()
    data, pos = b"", start
    while not engine.eof:
        if not data:
            if pos >= len(content):
                raise ValueError("压缩的数据没有结尾")
            data = content[pos : pos + 65536]
            pos += len(data)
        engine.decompress(data, 1 << 20)  # 只要知道到哪里为止，解出来的不留
        data = engine.unconsumed_tail
    return pos - len(engine.unused_data)
