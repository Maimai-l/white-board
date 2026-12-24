BUG = "换存储目录时旧的服务端停得太慢，停完把新的服务端读 PDF 的子进程也关了，之后 PDF 都打不开（审查发现）"
FILE = "whiteboard/docproc.py"
OLD = "            if opened not in (None, self._ending):\n"
NEW = "            if False:\n"
TESTS = ["tests/test_pdf_process.py::test_a_server_that_stops_late_leaves_the_next_one_reading"]
