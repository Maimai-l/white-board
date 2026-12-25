BUG = "清空后撤销，更新的版本写的内容太大，一条消息超过上限，断开重连又是同一条，永远送不到（034 第 12 条）"
FILE = "packages/inksync/inksync/web/ops.js"
OLD = """!BASIC.has(key) && !key.startsWith("_")"""
NEW = """(key === "m" || key === "x")"""
TESTS = ["tests/e2e/test_content_kinds.py::test_undoing_a_clear_brings_back_large_content_from_a_newer_version"]
