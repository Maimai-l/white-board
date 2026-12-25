BUG = "Mac 白板设置最下面「所有设置…」比旁边的「清空白板…」偏上（025 第三步）"
FILE = "whiteboard/web/static/css/mac.css"
OLD = ':root[data-chrome="bar"] :is(.panel, .lib-settings) .link { align-self: center;'
NEW = ':root[data-chrome="bar"] :is(.panel, .lib-settings) .link { align-self: flex-start;'
TESTS = ["tests/e2e/test_mac_panels.py::test_clear_board_and_all_settings_sit_on_one_line"]
