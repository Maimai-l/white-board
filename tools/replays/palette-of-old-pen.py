BUG = "平板接着键盘，开着颜色面板按 E，面板里还是钢笔的颜色"
FILE = "whiteboard/web/static/js/ui.js"
OLD = "    this._popoverDismiss = openOverlay({\n"
NEW = "    this._popoverDismiss = ((layer) => () => layer)({\n"
TESTS = ["tests/e2e/test_tool_state.py::test_a_key_does_not_change_the_pen_behind_its_palette"]
