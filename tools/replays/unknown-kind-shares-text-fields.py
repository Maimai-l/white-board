BUG = (
    "更新的版本写的内容用了文字框也有的字段名（x、fs），1.3.3 的页面一挪、一撤销清空，其余的字段就没了（034 第 12 条）"
)
FILE = "packages/inksync/inksync/models.py"
OLD = """        return {**known, **stroke} if stroke["tool"] == known["tool"] else stroke"""
NEW = """        return stroke"""
TESTS = ["packages/inksync/tests/test_unknown_kinds.py::test_a_kind_that_shares_names_with_text_keeps_its_other_fields"]
