BUG = "开头有空行的文字框，合进别人的改动后光标跑偏，接着打的字插错地方（024，第二轮审查 2026-12-24）"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "    if (plain) {"
NEW = "    if (false) {"
TESTS = ["tests/e2e/test_offline_text.py::test_the_caret_stays_put_when_a_box_starting_with_empty_lines_is_merged"]
