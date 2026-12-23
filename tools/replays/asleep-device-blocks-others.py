BUG = "一台设备睡着了，发给它的东西堆着，别的设备跟着断线（2026-12-22 审 027 时发现）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "timeout=SLOW_SEND)"
NEW = "timeout=None)"
TESTS = ["packages/inksync/tests/test_protocol.py::test_a_device_that_stopped_reading_does_not_hold_up_the_others"]
