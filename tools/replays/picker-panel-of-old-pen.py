BUG = "开着钢笔的颜色面板按 E 换成橡皮，面板还开着"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = '        if (changed.tool && this._popKind && this._popKind !== "more") this._closePop();\n'
NEW = ""
TESTS = ["tests/e2e/test_tool_state.py::test_a_key_closes_the_panel_of_the_pen_put_down"]
