BUG = "离线清空没有做成，再打开那块白板却是空白的，Mac 上内容还在（1.3.1 审查，033 的 A2）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = '(item.base || item.op.op === "clear");'
NEW = "item.base;"
TESTS = ["tests/e2e/test_offline_text.py::test_a_board_whose_clear_was_refused_is_there_when_the_page_opens_it_again"]
