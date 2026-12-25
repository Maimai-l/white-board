BUG = "刚启动就退出，要卡 8 秒，最后写的几笔没有存（做 033 的导出时，CI 上卡住一次查出的）"
FILE = "whiteboard/runner.py"
OLD = "loop.call_soon_threadsafe(self._quit.set)"
NEW = "loop.call_soon_threadsafe(loop.stop)"
TESTS = ["tests/test_runner.py::test_quitting_at_the_moment_the_server_is_ready_saves_and_is_quick"]
