BUG = "iPadOS 15 上改存下来的字，点得开、打不进去；写答题横线时光标跳到最后一条线（2026-12-25 模拟器里发现）"
FILE = "whiteboard/web/static/css/tools.css"
OLD = ".text-editor * { user-select: text; -webkit-user-select: text; }"
NEW = ""
TESTS = ["tests/e2e/test_text.py::test_the_caret_can_go_into_text_opened_again"]
