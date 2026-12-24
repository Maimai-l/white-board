BUG = "断线时写在最后一页，那页被删掉，字落到画布外面（测试审校 2026-12-24）"
FILE = "whiteboard/doc_pages.py"
OLD = 'return above(index), boxes[index - 1]["y"] - boxes[index]["y"]'
NEW = "return above(index), 0"
TESTS = ["tests/fault/test_pages_moved_offline.py::test_ink_on_a_last_page_that_was_deleted_goes_to_the_page_before"]
