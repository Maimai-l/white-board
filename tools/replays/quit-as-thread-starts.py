BUG = "换存储目录时按 Cmd+Q，正好在启动服务端线程的那一下：停下时抛错，后面的收尾都没做"
FILE = "whiteboard/runner.py"
OLD = "        with self._beginning:\n            thread, loop = self._thread, self._loop\n"
NEW = "        thread, loop = self._thread, self._loop\n"
TESTS = ["tests/test_runner.py::test_quitting_while_the_thread_is_being_started_stops_it"]
