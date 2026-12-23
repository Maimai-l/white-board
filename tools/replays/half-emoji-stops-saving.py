BUG = "数据里有半个表情，整块白板从此存不下，重启后全丢"
FILE = "packages/inksync/inksync/storage.py"
OLD = '        return models.well_formed(text).encode("utf-8")\n'
NEW = "        raise\n"
TESTS = [
    "packages/inksync/tests/test_remembered_ops.py::test_what_cannot_be_encoded_is_replaced_when_saving_and_logged"
]
