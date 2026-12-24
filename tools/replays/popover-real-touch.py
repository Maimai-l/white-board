BUG = "笔粗细面板点空白处关不掉：真手指点下去落在 #base 上（独立审校 2026-12-18 发现旧测试放过）"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = "if (layer.onOutside && !layer.contains(target))"
NEW = 'if (layer.onOutside && target && target.id === "stage")'
TESTS = [
    "tests/e2e/test_picker.py::test_a_tap_on_the_board_closes_the_size_popover_without_drawing",
]
