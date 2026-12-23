BUG = "启动时 space.json 暂时读不出来，空文件夹、排序和当前白板丢失"
FILE = "packages/inksync/inksync/storage.py"
OLD = '            log.error("KeyValue._load：%s 读不出来，先不动它：%s", self.path, exc)\n            return False\n'
NEW = '            log.error("KeyValue._load：%s 读不出来，先不动它：%s", self.path, exc)\n            self._corrupt = True\n            return True\n'
TESTS = ["tests/test_storage_safety.py::test_folders_and_order_survive_a_start_without_space_json"]
