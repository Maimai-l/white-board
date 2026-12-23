BUG = "提示说白板解除只读后将自动重试，在 Mac 上点了「仍然编辑」，断线时写的却不来（1.3.1 审查，033 的 A2）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "        if (!msg.locked && this.net.retryHeld) this.net.retryHeld(); // 只读期间没收下的再发一次\n"
NEW = ""
TESTS = ["tests/e2e/test_locked.py::test_ink_written_offline_arrives_once_the_board_is_unlocked"]
