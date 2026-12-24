BUG = "断线时擦掉、撤销、再挪走，连上以后这台显示的是挪之前的（033 的 A20）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    replaySteps(now, this.pendingHere().map((item) => item.op));\n"
NEW = ""
TESTS = ["tests/e2e/test_offline_state.py::test_ink_erased_undone_and_moved_offline_stays_where_it_was_put"]
