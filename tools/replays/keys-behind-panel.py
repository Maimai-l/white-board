BUG = "iPad 接着键盘，菜单、面板、颜色面板开着时按 E、⌘Z，改的是后面的白板（034 的 9.3）"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = "  add(layer);\n  return () => remove(layer);\n"
NEW = '  if (layer.kind === "dialog") add(layer);\n  return () => remove(layer);\n'
TESTS = [
    "tests/e2e/test_overlays.py::test_keys_stay_in_the_layer_on_top",
    "tests/e2e/test_overlays.py::test_keys_stay_in_a_long_press_menu",
]
