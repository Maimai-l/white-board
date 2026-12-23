BUG = "Mac 工具栏的图标没对齐（025，荧光笔往下偏）"
FILE = "whiteboard/web/static/js/mac-chrome.js"
OLD = '"M7.5 11.6h7v8.1l-7-2.5z"'
NEW = '"M7.5 11.6h7v12.1l-7-2.5z"'
TESTS = ["tests/e2e/test_chrome.py::test_toolbar_icons_sit_in_the_middle_of_their_buttons"]
