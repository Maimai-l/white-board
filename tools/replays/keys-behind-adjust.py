BUG = "调整页框时按 E、⌘Z，改的是后面的白板（034 的 9.4）"
FILE = "whiteboard/web/static/js/ui-export.js"
OLD = "    this.uncover = openOverlay({\n"
NEW = "    this.uncover = (() => () => {})({\n"
TESTS = [
    "tests/e2e/test_overlays.py::test_keys_stay_in_the_layer_on_top",
]
