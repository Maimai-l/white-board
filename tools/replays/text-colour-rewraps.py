BUG = "审校 2026-12-24 第 10 条：以前写出页面的字只换个颜色，也重新换行了"
FILE = "whiteboard/web/static/js/text-tool.js"
OLD = "!!patch.fs && this.isAuto(stroke)"
NEW = "this.isAuto(stroke)"
TESTS = ["tests/e2e/test_text_wrap.py::test_a_new_colour_does_not_wrap_text_stored_past_the_edge"]
