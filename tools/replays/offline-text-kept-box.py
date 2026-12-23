BUG = "删框时别人刚改过、框留下了，回执丢了的那台重连后一直没有这个框"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    if (this.outbox.some((item) => item.run && item.base && item.board === msg.board)) {\n"
NEW = "    if (false) {\n"
TESTS = ["tests/e2e/test_offline_text.py::test_a_box_kept_against_a_delete_comes_back_on_the_device_that_deleted_it"]
