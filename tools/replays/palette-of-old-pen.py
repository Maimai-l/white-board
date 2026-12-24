BUG = "平板接着键盘，开着颜色面板按 E，面板里还是钢笔的颜色"
FILE = "whiteboard/web/static/js/ui.js"
OLD = "    if (changed.tool && this.palette && this.palette === this.popover) this.closePopover();\n"
NEW = ""
TESTS = ["tests/e2e/test_tool_state.py::test_a_key_closes_the_palette_of_the_pen_put_down"]
