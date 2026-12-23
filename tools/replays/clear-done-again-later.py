BUG = "浏览器存不下东西时，送到的清空一直留着，很久以后又做一遍，清掉别人写的"
FILE = "packages/inksync/inksync/web/cache.js"
OLD = "  _dropAside(match) {\n"
NEW = "  _dropAside(match) {\n    if (!this.cache.db) return;\n"
TESTS = ["tests/e2e/test_refresh.py::test_a_clear_that_arrived_is_not_done_again_much_later"]
