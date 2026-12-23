BUG = "Mac 面板开着时拖一个文件进来，面板浮在导入对话框上面（025 第三步）"
FILE = "whiteboard/web/static/css/app.css"
OLD = "  z-index: 1; /* 和选项条一样，在白板库（2）和对话框（3）下面；它在页面里排在选项条后面，压得住选项条 */"
NEW = "  z-index: 6;"
TESTS = ["tests/e2e/test_mac_panels.py::test_a_dialog_covers_an_open_panel"]
