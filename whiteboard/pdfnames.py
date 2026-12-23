"""PDF 里的名字（``/Im1`` 这样的）怎么读、怎么写。

名字是一串字节，用什么编码由写文件的软件定，早年的中文软件用 GBK。同一个名字写在两个地方：资源表里登记，内容流里用。
导出时资源表由 pypdf 重写，内容流原样搬。pypdf 把字节猜成 UTF-8、GBK 或 Latin-1 的字，写的时候一律写成 UTF-8，
两边就对不上了，图不见、字体换掉；两个名字猜成同一个字的，后一个还会丢。

所以这里换掉它读写名字的两个函数：读的时候一个字节都不丢，写的时候照原来的写法写。
"""

from __future__ import annotations

import functools
import re

# 名字到这些字节为止（ISO 32000-1 的 7.2.2）。pypdf 多算了 0x0B，少算了 0
_END = re.compile(rb"[\x00\t\n\x0c\r ()<>\[\]{}/%]")
_ESCAPED = re.compile(rb"#([0-9A-Fa-f]{2})")
# 写出来和读到的一定相同的，占绝大多数
_ORDINARY = re.compile(rb"[!-~]*")
_SPECIAL = re.compile(rb"[^!-~]|[()<>\[\]{}/%#]")


def plain(raw: bytes) -> bytes:
    """文件里写的名字（不带斜杠）是哪些字节：``A#20B`` 是 ``A B``。``#`` 后面不是两位十六进制的，照原样算。"""
    return _ESCAPED.sub(lambda match: bytes([int(match.group(1), 16)]), raw) if b"#" in raw else raw


@functools.lru_cache(maxsize=None)
def keep_names() -> None:
    """让 pypdf 照原样读写名字。打开别人的 PDF 之前调用，重复调用没有关系。

    读出来的仍然是 ``NameObject``：是 UTF-8 的和以前一样，不是的字节放成代理项（``surrogateescape``），所以不同的名字
    总是不同的字符串。特别的写法另外记在 ``spelled`` 里。
    """
    from pypdf._utils import read_until_regex  # noqa: WPS433
    from pypdf.errors import PdfReadError  # noqa: WPS433
    from pypdf.generic import NameObject  # noqa: WPS433

    usual = NameObject.renumber

    def read_from_stream(stream, _pdf):
        if stream.read(1) != b"/":
            raise PdfReadError("Name read error")
        raw = read_until_regex(stream=stream, regex=_END, length=NameObject._LENGTH_LIMIT)
        name = NameObject("/" + plain(raw).decode("utf-8", "surrogateescape"))
        if b"#" in raw or not _ORDINARY.fullmatch(raw):
            name.spelled = b"/" + raw
        return name

    def renumber(self) -> bytes:
        spelled = getattr(self, "spelled", None)
        if spelled is not None:
            return spelled
        if not any("\ud800" <= ch <= "\udfff" for ch in self):
            return usual(self)
        # 从别的名字新建出来的，没有带着原来的写法
        data = self[1:].encode("utf-8", "surrogateescape")
        return b"/" + _SPECIAL.sub(lambda match: b"#%02X" % match.group()[0], data)

    NameObject.read_from_stream = staticmethod(read_from_stream)
    NameObject.renumber = renumber
