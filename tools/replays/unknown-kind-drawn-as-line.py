BUG = "更新的版本写的内容在页面上画成一条斜线，能擦能选，撤销一次字段就丢了（034 第 12 条）"
FILE = "packages/inksync/inksync/web/kinds.js"
OLD = """(fieldsBeyond(INK_FIELDS, stroke).length ? UNKNOWN : byTool.get("pen"))"""
NEW = """byTool.get("pen")"""
TESTS = ["tests/e2e/test_content_kinds.py::test_content_from_a_newer_version_survives_editing_the_board"]
