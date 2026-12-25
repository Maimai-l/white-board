BUG = "文字框边框额外卡了一行，无法伸缩（12-13）"
FILE = "whiteboard/web/static/js/text-editor.js"
OLD = 'const placeholder = last && last.nodeType === 1 && last.tagName === "BR" ? last : null;'
NEW = "const placeholder = null;"
TESTS = [
    "tests/e2e/test_text.py::test_a_line_break_at_the_end_adds_one_line_not_two",
    "tests/e2e/test_text.py::test_the_bottom_edge_cannot_go_above_the_last_line",
]
