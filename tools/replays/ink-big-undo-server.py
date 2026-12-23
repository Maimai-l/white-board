BUG = "3000 笔清空后撤销，服务端和 iPad 上只有 2000 笔（033 的 A3；服务端截断，旧页面不会分批）"
FILE = "packages/inksync/inksync/hub.py"
OLD = """            valid = 0
            for item in raw["strokes"]:
                stroke = models.sanitize_stroke(item)
                if stroke is None:
                    continue
                valid += 1
                if stroke["id"] in self.strokes:"""
NEW = """            valid = 0
            for item in raw["strokes"][:2000]:
                stroke = models.sanitize_stroke(item)
                if stroke is None:
                    continue
                valid += 1
                if stroke["id"] in self.strokes:"""
TESTS = ["packages/inksync/tests/test_protocol.py::test_an_operation_on_many_strokes_is_applied_whole"]
