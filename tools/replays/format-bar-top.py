BUG = "文字框靠近屏幕顶边时，格式条盖住 iPad 左上角的返回按钮（审校 029 补测试时发现）"
FILE = "whiteboard/web/static/js/text-format.js"
OLD = "if (fits(above)) return above;"
NEW = "if (above >= 8) return above;"
TESTS = ["tests/e2e/test_text.py::test_the_format_bar_never_covers_the_buttons_at_the_top_of_the_ipad"]
