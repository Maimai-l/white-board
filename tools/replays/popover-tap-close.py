BUG = "笔粗细面板点空白处关不掉（026）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = '          this._closePop();\n          if (event.pointerType === "pen") return;'
NEW = '          if (event.pointerType === "pen") return;'
TESTS = ["tests/e2e/test_picker.py::test_a_tap_on_the_board_closes_the_size_popover_without_drawing"]
