BUG = "横线上写满换行再撤销，下面的答案错一条线并存下来（024，第二轮审查 2026-12-24）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "  get ownsUndo() {\n    return !!(this.session && this.session.stroke.lh);"
NEW = "  get ownsUndo() {\n    return false;"
TESTS = [
    "tests/e2e/test_text_on_lines.py::test_one_undo_takes_back_one_return",
    "tests/e2e/test_text_on_lines.py::test_undo_after_a_line_filled_up",
]
