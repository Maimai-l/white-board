BUG = "应用被强制结束后，正在画页面的子进程一直留着、占着处理器（033 的 B1 的修法带来的）"
FILE = "whiteboard/docworker.py"
OLD = "        while os.read(0, 1):\n            pass\n        os._exit(0)\n"
NEW = "        while os.read(0, 1):\n            pass\n"
TESTS = ["tests/test_pdf_process.py::test_no_process_is_left_behind[busy-SIGKILL]"]
