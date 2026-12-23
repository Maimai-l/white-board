BUG = "PDF 里有一页的 CropBox 在 MediaBox 外面，整份导不进来（033 的 B8）"
FILE = "whiteboard/docs.py"
OLD = "    if not inkpdf.usable_size(*page.get_size()):\n        page.set_cropbox("
NEW = "    if False:\n        page.set_cropbox("
TESTS = ["tests/test_export_odd_pages.py::test_one_page_without_a_visible_area_does_not_stop_the_import"]
