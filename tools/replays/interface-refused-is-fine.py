BUG = "新界面的握手写错了，被服务端拒绝，却当成打开了（045）"
FILE = "whiteboard/web/static/js/app.js"
OLD = "    if (BOARD_GONE.has(reason)) seen();\n"
NEW = "    if (reason) seen();\n"
TESTS = ["tests/e2e/test_web_bundle.py::test_every_kind_of_broken_page_returns_to_the_original"]
