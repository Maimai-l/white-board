BUG = "长按文字框选「编辑文字」，笔具盘仍亮着钢笔（033 的 C1）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = '      return this._state ? TOOL_ART[this._state.current] : "pen";'
NEW = '      return this._state && this._state.current !== "text" ? TOOL_ART[this._state.current] : "pen";'
TESTS = ["tests/e2e/test_tool_state.py::test_editing_a_text_from_its_menu_lights_the_text_tool"]
