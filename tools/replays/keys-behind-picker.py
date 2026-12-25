BUG = "笔具盘的粗细、颜色、「更多」开着时按 E、⌘Z，改的是后面的白板（034 的 9.4）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = "      if (!this._popKind || this._uncover) return;\n"
NEW = "      return;\n"
TESTS = [
    "tests/e2e/test_overlays.py::test_keys_stay_in_the_layer_on_top",
    "tests/e2e/test_tool_state.py::test_a_key_does_not_change_the_pen_behind_its_panel",
]
