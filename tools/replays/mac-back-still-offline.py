BUG = "如果电脑没开 ipad 上就卡死：Mac 回来了，卡在一次没有回音的重连上（027）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "const CONNECT_TIMEOUT = 5000;"
NEW = "const CONNECT_TIMEOUT = 600000;"
TESTS = ["tests/e2e/test_mac_offline.py::test_it_connects_soon_after_the_mac_is_back_even_in_the_middle_of_an_attempt"]
