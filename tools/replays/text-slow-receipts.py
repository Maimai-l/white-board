BUG = "删了文字框、撤销、再改字，回执晚到之后这台上变回撤销出来的字"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    for (const item of this.pendingHere()) next = applyStep(next, item, id, this.net.merges);\n"
NEW = ""
TESTS = [
    "tests/e2e/test_offline_text.py"
    "::test_a_box_deleted_brought_back_and_edited_keeps_the_last_words_when_receipts_are_slow"
]
