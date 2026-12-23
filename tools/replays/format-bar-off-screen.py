BUG = "文字框贴着屏幕顶边时，格式条跑出屏幕（审校 029 第 7 项）"
FILE = "whiteboard/web/static/js/text-format.js"
OLD = "if (fits(above)) return above;"
NEW = "return above;"
TESTS = ["tests/e2e/test_text_on_screen.py::test_the_format_bar_goes_below_a_box_at_the_top_of_the_screen"]
