BUG = "扫描件导出 PNG 选「最高」失败以后，低一些的清晰度也导不出（033 的 B1 的修法带来的，审查发现）"
FILE = "whiteboard/docproc.py"
OLD = "        if scale < self.scale:\n"
NEW = "        if False:\n"
TESTS = ["tests/test_pdf_process.py::test_a_sharp_picture_that_needs_too_much_memory_leaves_the_others"]
