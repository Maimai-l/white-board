BUG = "点开白板库或设置时出错，没有反应也没有提示（033 的 B36）"
FILE = "whiteboard/web/static/js/ui.js"
OLD = '  guard("settings", UI.prototype, "togglePanel", "librarySettings");\n'
NEW = ""
TESTS = ["tests/e2e/test_broken_parts.py::test_an_entry_that_fails_when_clicked_says_so[settings]"]
