BUG = "笔具盘的面板开着时弹出只读提示，第一下点在提示的按钮上没反应（034 的 9.4）"
FILE = "whiteboard/web/static/js/pkpicker.js"
OLD = 'event.pointerType === "pen" || !top'
NEW = 'event.pointerType === "pen"'
TESTS = [
    "tests/e2e/test_overlays.py::test_a_tap_on_a_prompt_over_an_open_panel_counts",
]
