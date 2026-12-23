BUG = "033 A5：文档板另存的那份没有原件，导不出 PDF，原来那块彻底删除后页面也没了"
FILE = "whiteboard/store.py"
OLD = "convert_copy=self._own_original"
NEW = "convert_copy=None"
TESTS = ["tests/test_storage_safety.py::test_the_other_version_of_a_document_has_its_own_original"]
