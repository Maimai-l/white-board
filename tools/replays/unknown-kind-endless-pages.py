BUG = "更新的版本写的内容 w 不是笔宽：按它外扩，页框变形，大到一定程度分页没完没了、内存一直涨（034 第 12 条）"
FILE = "whiteboard/pagination.py"
OLD = "    if is_unknown(stroke):"
NEW = "    if False:"
TESTS = ["tests/test_pagination.py::test_a_kind_this_version_does_not_know_is_as_large_as_the_page_shows_it"]
