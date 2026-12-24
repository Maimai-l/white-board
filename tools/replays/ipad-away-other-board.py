BUG = "离线换过白板，Mac 回来时页面先换到 Mac 当前那块，这时写的字留在了另一块上（041 第 1 步第二轮审查）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = """    if (other && this.staysHere(msg)) {"""
NEW = """    if (false) {"""
TESTS = ["tests/e2e/test_ipad_away.py::test_ink_written_while_the_mac_catches_up_stays_on_the_board_in_view"]
