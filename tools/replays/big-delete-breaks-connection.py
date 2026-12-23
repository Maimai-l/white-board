BUG = "一次删掉很多很长的文字框，消息超过 8 MB，连接一直断"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "splitOp(whole, texts)"
NEW = "splitOp(whole)"
TESTS = ["tests/e2e/test_ink_kept.py::test_two_hundred_long_boxes_are_deleted_without_losing_the_connection"]
