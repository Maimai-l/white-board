BUG = "退出 Mac 应用时还有没存上的，照常退出，写的丢了（033 的 A8）"
FILE = "whiteboard/app.py"
OLD = "            if running and not unsaved.may_quit(api.server.unsaved):\n"
NEW = "            if False:\n"
TESTS = [
    "tests/test_startup.py::test_quitting_with_strokes_that_cannot_be_saved_asks_first",
    "tests/test_startup.py::test_quitting_asks_when_the_disk_does_not_answer",
]
