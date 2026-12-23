BUG = "一长串回复的批注，插了空白页以后导不出 PDF（033 的 B21）"
FILE = "whiteboard/pdfpages.py"
OLD = "                pdfcopy.copied(writer, value, _NOT_FOLLOWED)\n"
NEW = "                pass\n"
TESTS = ["tests/test_export_many_links.py::test_a_document_that_is_linked_in_long_chains_is_exported"]
