BUG = "离线换过白板、App 又重新打开过，Mac 回来后停在 Mac 那块上（041 第 1 步第二轮审查）"
FILE = "whiteboard/web/static/js/away.js"
OLD = """    this.staying = rememberedPick();"""
NEW = """    this.staying = false;"""
TESTS = ["tests/e2e/test_ipad_away.py::test_reopening_the_app_keeps_the_board_picked_away_from_the_mac"]
