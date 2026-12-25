BUG = "点一下取消跨几条线的选中，接着打字删掉了几条线（024）"
FILE = "whiteboard/web/static/js/text-lines.js"
OLD = 'if (inside && this.wide && !event.button && (pointerType === "mouse" || getSelection().isCollapsed)) this.narrow();'
NEW = ""
TESTS = ["tests/e2e/test_text_on_lines_tablet.py::test_a_selection_across_lines_let_go"]
