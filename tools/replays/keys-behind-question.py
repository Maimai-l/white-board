BUG = "确认框开着按回车，打开了后面白板库里选中的白板（2026-12-22 审校）"
FILE = "whiteboard/web/static/js/ui-dialogs.js"
OLD = 'openOverlay({ kind: "dialog", '
NEW = '(() => () => {})({ kind: "dialog", '
TESTS = ["tests/e2e/test_keys_behind.py::test_a_question_keeps_the_keys_from_the_library_behind_it"]
