BUG = "断线时擦掉、撤销、再挪走，连上以后这台显示的是挪之前的（033 的 A20）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "        if (!mine) this.settle((op.ids || []).map((id) => [id, null]));\n"
NEW = "        this.state.remove(op.ids || []);\n"
TESTS = ["tests/e2e/test_offline_state.py::test_ink_erased_undone_and_moved_offline_stays_where_it_was_put"]
