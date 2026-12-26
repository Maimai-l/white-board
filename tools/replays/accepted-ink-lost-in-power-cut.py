BUG = "iPad 写的 Mac 已经收下、还没存盘就断电：Mac 再开时那几秒写的没了（033 的 A13）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "      if (!msg.rejected) this._keepRecent(item);\n"
NEW = ""
TESTS = [
    "tests/e2e/test_lost_ink.py::test_ink_the_mac_took_but_had_not_saved_survives_a_power_cut",
    "tests/fault/test_power_cut.py::test_what_was_acknowledged_survives_a_power_cut",
]
