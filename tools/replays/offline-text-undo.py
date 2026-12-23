BUG = "断线时改的字和别人的合并之后撤销，原来的字又冒出来"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "    if (acked || !this.net.merges || sameBox(from, box)) return;\n"
NEW = "    return;\n"
TESTS = ["tests/e2e/test_offline_text.py::test_undoing_a_merged_rewrite_shows_only_what_the_other_side_wrote"]
