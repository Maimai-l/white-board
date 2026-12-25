BUG = "Mac 不收的笔迹从待发队列里悄悄删掉（033 的 A2）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    const held = !!item && !!msg.rejected && this._hold(item, msg.rejected);\n"
NEW = "    const held = false;\n"
TESTS = ["tests/e2e/test_lost_ink.py::test_ink_the_mac_refuses_is_kept_and_said_and_sent_later"]
