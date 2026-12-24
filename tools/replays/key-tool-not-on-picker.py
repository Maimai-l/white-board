BUG = "iPad 外接键盘按 E 换成橡皮，笔具盘仍亮着钢笔（033 的 C1）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = "      this._forgetState = state.onChange((changed) => {\n"
NEW = "      this._forgetState = state.onChange((changed) => {\n        return;\n"
TESTS = ["tests/e2e/test_tool_state.py::test_a_key_changes_the_tool_on_the_picker_too"]
