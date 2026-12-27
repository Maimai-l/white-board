BUG = "刚升级还没连上过 Mac 时，看过的白板在，却没有地方打开（041 第 1 步审查）"
FILE = "whiteboard/web/static/js/away.js"
OLD = 'localStorage.getItem(PERMS) ?? "manage"'
NEW = 'localStorage.getItem(PERMS) ?? ""'
TESTS = ["tests/e2e/test_ipad_away.py::test_the_library_opens_right_after_the_update_without_the_mac"]
