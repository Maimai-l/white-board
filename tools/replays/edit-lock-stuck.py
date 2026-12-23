BUG = "编辑文字的设备没声没响地掉线，别的设备要等半分钟才能改（审校 029 补测试时发现）"
FILE = "whiteboard/hub.py"
OLD = "EDITING_TTL = 10.0"
NEW = "EDITING_TTL = 300.0"
TESTS = ["tests/e2e/test_edit_lock.py::test_a_device_that_silently_drops_off_gives_up_the_lock_within_ten_seconds"]
