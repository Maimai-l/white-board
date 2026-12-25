BUG = "按 End 取消跨几条线的选中，接着打字删掉了几条线（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = '(key === "Home" || key === "End") && this.wide'
NEW = "false"
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_a_selection_across_lines_let_go"]
