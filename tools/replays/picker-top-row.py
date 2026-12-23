BUG = "iPad 笔具盘停在顶上时被推到按钮那一行下面，上面空一截（用户 2026-12-23：太不优雅，不要互相让位）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = """      const y = { top: EDGE, bottom:"""
NEW = """      const y = { top: 76, bottom:"""
TESTS = ["tests/e2e/test_picker.py::test_the_picker_floats_over_the_corner_without_moving_it"]
