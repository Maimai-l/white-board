BUG = "导出的荧光笔不透明，盖住底下的字（审校 029 第 5 项）"
FILE = "whiteboard/inkpdf.py"
OLD = '"highlighter": 0.3}'
NEW = '"highlighter": 1.0}'
TESTS = ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"]
