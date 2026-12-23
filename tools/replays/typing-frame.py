BUG = "文字框编辑的时候有框，不优雅（025，用户 2026-12-21）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "if (this.desk || session.stroke.aw) {"
NEW = "if (session.stroke.aw) {"
TESTS = ["tests/e2e/test_mac_select.py::test_typing_in_a_dragged_box_shows_only_the_caret"]
