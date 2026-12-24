BUG = "界面处理消息时出错之后，断线时写的一直不发，却显示在线（033 的 B4）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "      this._astray = true;\n"
NEW = "      throw err;\n"
TESTS = ["tests/e2e/test_offline_state.py::test_a_fault_while_showing_the_board_does_not_hold_back_what_was_written"]
