BUG = "页和页之间链接很多的长文档导不出 PDF，还说文件有损坏（033 的 B21）"
FILE = "whiteboard/docs.py"
OLD = "return pdfcopy.whole(reader), fields"
NEW = "return _pypdf().PdfWriter(clone_from=reader), fields"
TESTS = ["tests/test_export_many_links.py::test_a_document_that_is_linked_in_long_chains_is_exported"]
