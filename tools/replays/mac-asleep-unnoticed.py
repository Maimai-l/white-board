BUG = "如果电脑没开 ipad 上就卡死：Mac 睡着之后开着的白板发现不了（用户 2026-12-17，027）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "const SILENCE_LIMIT = 10000;"
NEW = "const SILENCE_LIMIT = 600000;"
TESTS = ["tests/e2e/test_mac_offline.py::test_a_mac_that_goes_silent_is_noticed_and_the_ink_is_sent_when_it_is_back"]
