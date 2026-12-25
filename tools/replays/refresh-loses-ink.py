BUG = "断线时写完，页面几秒内没了（刷新、崩溃），字全丢（033 的 A24）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "      if (added && !added.transient) this.journal.add(added);\n"
NEW = ""
TESTS = ["tests/e2e/test_refresh.py::test_ink_written_offline_is_there_after_the_page_is_gone"]
