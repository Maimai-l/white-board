BUG = "选过「仍然编辑」的白板两分钟没人开着又变只读，每选一次多一份备份（034 第 12 条）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "if before and before.unlocked and problem and"
NEW = "if False and"
TESTS = ["packages/inksync/tests/test_unknown_kinds.py::test_a_board_stays_editable_after_nobody_had_it_open"]
