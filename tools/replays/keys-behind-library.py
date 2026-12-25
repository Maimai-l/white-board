BUG = "白板库开着时按 ⌘Z、⌫，改的是后面看不见的笔迹（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "    this._libraryUncover = openOverlay({\n"
NEW = "    this._libraryUncover = (() => () => {})({\n"
TESTS = [
    "tests/e2e/test_keys_behind.py::test_undo_in_the_library_leaves_the_ink_behind_it_alone",
]
