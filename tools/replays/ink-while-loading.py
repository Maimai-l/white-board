BUG = "连上了、白板内容还没到时写的先发了一遍，到了又发一遍，先后乱了（033 的 A22）"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    if (this._ready()) this._sendItem(item);\n"
NEW = "    this._sendItem(item);\n"
TESTS = ["tests/fault/test_page_sessions.py::test_an_undo_while_the_board_is_loading_comes_after_what_was_waiting"]
