BUG = "Mac 工具栏的图标没对齐：整个图标在按钮里挪了位（独立审校 2026-12-18 发现旧测试放过）"
FILE = "whiteboard/web/static/css/app.css"
OLD = ".mic { display: block;"
NEW = "#toolbar .tool svg { translate: 5px 3px; }\n.mic { display: block;"
TESTS = ["tests/e2e/test_chrome.py::test_toolbar_icons_sit_in_the_middle_of_their_buttons"]
