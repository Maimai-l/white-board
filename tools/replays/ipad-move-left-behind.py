BUG = "升级到自己带页面的 App 时，关页面时记在 localStorage 里的几笔没有搬过来（041 第 1 步）"
FILE = "ipad/Whiteboard/move.js"
OLD = """          take(JSON.parse(value));"""
NEW = ""
TESTS = ["tests/e2e/test_ipad_away.py::test_ink_from_before_the_update_moves_over_once"]
