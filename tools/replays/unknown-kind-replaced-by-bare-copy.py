BUG = "旧版本的页面挪动、撤销清空时发来的内容缺字段，服务端照单收下，更新的版本写的内容变成钢笔（034 第 12 条）"
FILE = "packages/inksync/inksync/models.py"
OLD = "    if known is None or not is_unknown(known) or is_unknown(stroke):"
NEW = "    if True:"
TESTS = [
    "packages/inksync/tests/test_unknown_kinds.py::test_a_page_that_lost_the_fields_cannot_erase_them",
    "packages/inksync/tests/test_unknown_kinds.py::test_undoing_a_clear_on_such_a_page_brings_the_fields_back",
]
