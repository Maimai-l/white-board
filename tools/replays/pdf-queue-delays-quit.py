BUG = "有画不完的页、后面还排着别的时退出，要等一分钟（033 的 B1 的修法带来的，审查发现）"
FILE = "whiteboard/docproc.py"
OLD = "            self._ending.set()\n            idle, self._idle = self._idle, []\n"
NEW = "            self._ending.set()\n            self._ending = threading.Event()\n            idle, self._idle = self._idle, []\n"
TESTS = ["tests/test_pdf_process.py::test_quitting_does_not_wait_for_what_is_queued"]
