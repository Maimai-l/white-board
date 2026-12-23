BUG = "拖文字框的左边，宽度不变（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = 'if (handle.includes("w")) x0 = Math.min(px, x1 - minWidth);'
NEW = ""
TESTS = ["tests/e2e/test_text_on_screen.py::test_dragging_a_side_changes_the_width_and_rewraps_the_text"]
