BUG = "iPad 上刷新之后，除了手里那支，别的笔的颜色和粗细变回默认"
FILE = "whiteboard/web/static/js/tools-state.js"
OLD = "picker && PICKER_INK[key] && same(entry, DEFAULT_INK[key])"
NEW = "picker && PICKER_INK[key]"
TESTS = ["tests/e2e/test_tool_state.py::test_every_pen_keeps_its_colour_and_width_after_a_reload"]
