BUG = "035：同一张图贴在几页上，导出的 PDF 里每页各存一份"
FILE = "whiteboard/export.py"
OLD = "ink._replace(objects=())"
NEW = "ink"
TESTS = ["tests/test_picture_export.py::test_a_picture_on_every_kind_of_page_of_a_document_is_in_the_pdf_once"]
