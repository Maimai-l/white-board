BUG = "带表情的文字，导出的 PDF 里粗体和换行错了位（做 034 同步内核原型时查出）"
FILE = "whiteboard/textpdf.py"
OLD = "    i = indexes[max(0, min(offset, len(indexes) - 1))]"
NEW = "    i = max(0, min(offset, len(text)))"
TESTS = ["tests/e2e/test_text_emoji.py::test_the_exported_pdf_breaks_lines_and_bolds_like_the_screen_around_emoji"]
