BUG = "删框时别人刚改过、框留下了，回执丢了的那台重连后一直没有这个框"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    if (this.outbox.some((item) => item.run && item.base && item.board === msg.board)) {\n"
NEW = "    if (false) {\n"
TESTS = ["tests/fault/test_page_sessions.py::test_a_box_kept_against_a_delete_stays_after_an_undo_offline"]
