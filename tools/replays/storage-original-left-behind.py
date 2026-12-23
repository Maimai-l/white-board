BUG = "033 A5：文档板另存到一半磁盘满，复制好的原件没有删，占着空间，之后一直存不上"
FILE = "whiteboard/store.py"
OLD = "        except BaseException:\n            target.unlink(missing_ok=True)\n            raise\n"
NEW = "        except BaseException:\n            raise\n"
TESTS = ["tests/test_storage_safety.py::test_a_document_that_cannot_have_its_own_original_uses_the_first_one"]
