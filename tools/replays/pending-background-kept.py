BUG = "这台换的背景还没送到，被先到的别人换的盖掉（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "this.showMeta(this.withPendingMeta(op.meta));"
NEW = "this.showMeta(op.meta);"
TESTS = ["tests/e2e/test_reconnect.py::test_a_background_not_delivered_yet_is_not_undone_by_someone_elses"]
