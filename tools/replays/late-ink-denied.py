BUG = "iPad 断线时写的字，Mac 换了白板之后被拒收（033 的 A2）"
FILE = "whiteboard/hub.py"
OLD = "        # 还在路上的照样收，不然就悄悄没了（docs/backlog/033 的 A2）\n        return True\n"
NEW = "        return False\n"
TESTS = ["tests/e2e/test_lost_ink.py::test_ink_written_offline_reaches_its_board_after_the_mac_moved_on"]
