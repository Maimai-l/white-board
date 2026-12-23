BUG = "Mac 没收下的改动，把后来删掉的文字框又带回来"
FILE = "packages/inksync/inksync/web/net.js"
OLD = "    if (item && !msg.rejected) this._forgetHeld(item);\n"
NEW = ""
TESTS = ["tests/e2e/test_ink_kept.py::test_a_refused_edit_does_not_bring_back_a_box_deleted_later"]
