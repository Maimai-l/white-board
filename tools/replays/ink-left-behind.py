BUG = "删掉空白页后，后面几页的笔迹没有跟着往上挪（审校 5，当时只有单元测试抓住）"
FILE = "whiteboard/doc_pages.py"
OLD = "kept.append(_shift(stroke, -dy) if owner > index else stroke)"
NEW = "kept.append(stroke)"
TESTS = [
    "tests/e2e/test_pages_on_screen.py::test_a_deleted_blank_page_is_gone_from_the_screen_and_the_ink_stays_on_its_page"
]
