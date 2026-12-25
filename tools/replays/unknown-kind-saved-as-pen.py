BUG = "更新的版本写的内容读进来就变成钢笔，自己的字段全丢了，选「仍然编辑」存回去就没了（034 第 12 条）"
FILE = "packages/inksync/inksync/models.py"
OLD = "    if stroke is None or not own or not isinstance(tool, str) or not _ID_RE.match(tool):"
NEW = "    if True:"
TESTS = [
    "packages/inksync/tests/test_unknown_kinds.py::test_a_kind_this_version_does_not_know_is_kept_with_every_field"
]
