BUG = "3000 笔清空后撤销，服务端和 iPad 上只有 2000 笔（033 的 A3；服务端截断，旧页面不会分批）"
FILE = "packages/inksync/inksync/models.py"
OLD = """    strokes = []
    for item in raw:
"""
NEW = """    strokes = []
    for item in raw[:2000]:
"""
TESTS = ["packages/inksync/tests/test_protocol.py::test_an_operation_on_many_strokes_is_applied_whole"]
