BUG = "iPad 上找不到任何手动更新外壳的地方（用户 2026-12-21）"
FILE = "whiteboard/web/static/js/ui-settings.js"
OLD = """    if (inShell() && online) children.push(this.shellAppGroup());"""
NEW = """    if (false) children.push(this.shellAppGroup());"""
TESTS = ["tests/e2e/test_chrome.py::test_the_ipad_app_can_be_updated_by_hand_from_the_connection_panel"]
