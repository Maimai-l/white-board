BUG = "断线时换了背景，连上以后再也收不到别人写的（033 的 A21）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "        this.showMeta(patchMeta(this.state.meta, op.meta));\n"
NEW = "        this.showMeta(op.meta);\n"
TESTS = ["tests/e2e/test_offline_state.py::test_the_background_changed_offline_does_not_stop_the_board_from_syncing"]
