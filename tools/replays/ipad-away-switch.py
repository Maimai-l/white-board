BUG = "Mac 不在时，iPad 上看过的别的白板换不过去、写不了（041 第 1 步）"
FILE = "whiteboard/web/static/js/away.js"
OLD = """    if (!(await this.app.openCached(id))) return false;"""
NEW = """    return false;"""
TESTS = ["tests/e2e/test_ipad_away.py::test_ink_on_two_boards_reaches_both"]
