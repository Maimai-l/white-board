BUG = "长按弹出菜单，松手后 0.4 秒内点其中一项没有反应，要再点一次（033 的 C11）"
FILE = "whiteboard/web/static/js/ui-common.js"
OLD = '  setTimeout(() => addEventListener("pointerdown", stop, true), 0);\n'
NEW = ""
TESTS = [
    "tests/e2e/test_overlays.py::test_a_tap_right_after_a_long_press_picks_the_item",
    "tests/e2e/test_overlays.py::test_a_tap_right_after_a_long_press_on_a_folder_picks_the_item",
]
