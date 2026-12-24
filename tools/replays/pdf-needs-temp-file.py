BUG = "磁盘写满时重新打开应用，PDF 一页都画不出来（审查发现）"
FILE = "whiteboard/docproc.py"
OLD = "        self.errors = _scratch()  # 崩溃前打印的话，进日志\n"
NEW = "        self.errors = tempfile.TemporaryFile()\n"
TESTS = ["tests/test_pdf_process.py::test_pdfs_can_be_read_when_no_temporary_file_can_be_made"]
