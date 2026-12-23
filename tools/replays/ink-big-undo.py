BUG = "3000 笔清空后撤销，服务端和 iPad 上只有 2000 笔（033 的 A3；前端分批）"
FILE = "packages/inksync/inksync/web/ops.js"
OLD = "const MAX_STROKES = 1000;"
NEW = "const MAX_STROKES = 1e9;"
TESTS = ["tests/e2e/test_lost_ink.py::test_undoing_a_big_clear_also_works_with_an_older_mac_app"]
