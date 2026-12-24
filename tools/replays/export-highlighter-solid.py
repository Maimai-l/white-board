BUG = "导出的荧光笔盖住底下的字（审校 029 第 5 项）"
FILE = "whiteboard/inkpdf.py"
OLD = '    kind = ("l" if dark else "d") if tool == "highlighter" else "a"'
NEW = '    kind = "a"'
TESTS = ["tests/e2e/test_brushes.py::test_highlighting_never_fades_the_writing"]
