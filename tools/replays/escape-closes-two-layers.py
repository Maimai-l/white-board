BUG = "面板开着时弹出只读提示，按一次 Esc 两个一起关了（034 的 9.3）"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = "    top.onEscape();\n"
NEW = "    for (const layer of [...layers]) if (!layer.foreign) layer.onEscape();\n"
TESTS = ["tests/e2e/test_overlays.py::test_escape_closes_one_layer_at_a_time"]
