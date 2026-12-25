BUG = "太旧的浏览器打不开，所有设备的好补丁都被退回（045）"
FILE = "whiteboard/webwatch.py"
OLD = 'if not page.window and not said.get("before"):'
NEW = "if False:"
TESTS = ["tests/e2e/test_web_bundle.py::test_a_device_that_never_worked_does_not_decide"]
