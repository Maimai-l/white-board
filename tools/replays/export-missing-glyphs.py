BUG = "导出的 PDF 和 PNG 里 ⇒ ⊂ ✓ 和韩文是空白（2026-12-22 测试 Mac 上测出来的）"
FILE = "whiteboard/textpdf.py"
OLD = "    face = _substitute(ch, bold)\n"
NEW = "    face = None\n"
TESTS = ["tests/test_textpdf.py"]
