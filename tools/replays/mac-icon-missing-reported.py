BUG = "每次打开 Mac 页面，控制台都报没有图标：粗体按钮本来就没有图标（2026-12-26 随机操作查出）"
FILE = "whiteboard/web/static/js/mac-chrome.js"
OLD = 'name ? macIcon(name, size) : ""'
NEW = "macIcon(name, size)"
TESTS = ["tests/e2e/test_chrome.py::test_the_title_bar_shows_the_board_name_and_folder"]
