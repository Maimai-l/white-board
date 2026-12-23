BUG = "iPad 笔具盘停在顶上时盖住左上角、右上角的按钮，右上角那组被挤到下面对不齐（用户 2026-12-21）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = """      if (this.dock === "top") return { x: (this.W - w) / 2, y: top, w, h, r };"""
NEW = """      if (this.dock === "top") return { x: (this.W - w) / 2, y: 20, w, h, r };"""
TESTS = ["tests/e2e/test_picker.py::test_the_picker_stays_below_the_top_row_and_the_corner_buttons_never_move"]
