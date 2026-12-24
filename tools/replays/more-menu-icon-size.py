BUG = "iPadOS 15 上「更多」菜单的图标撑满整个菜单，盖住了文字（用户截图，1.3.1）"
FILE = "whiteboard/web/static/css/frame.css"
OLD = "#ui .more-icon svg { width: 20px; height: 20px; }"
NEW = ""
TESTS = ["tests/e2e/test_ui_states.py::test_ipad_states"]
