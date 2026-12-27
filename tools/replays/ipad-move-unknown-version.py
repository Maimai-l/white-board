BUG = "只看设置认旧地址的话，设置没存下的 iPad 升级后没送到的笔迹不会搬过来（041 第 1 步审查）"
FILE = "ipad/Whiteboard/move.js"
OLD = """legacy || settings || !!last"""
NEW = """legacy || settings"""
TESTS = ["tests/e2e/test_ipad_away.py::test_every_released_version_is_recognized_when_moving"]
