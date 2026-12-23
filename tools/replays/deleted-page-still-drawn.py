BUG = "删掉的空白页还画在屏幕上：页面层和画布没跟着变（审校 4）"
FILE = "whiteboard/doc_pages.py"
OLD = """    del sources[index]
    return _with_doc(meta, {**doc, "pages": pages, "src": sources}), kept"""
NEW = """    del sources[index]
    new = _with_doc(meta, {**doc, "pages": pages, "src": sources})
    return {**new, "layers": meta["layers"], "canvas": meta["canvas"]}, kept"""
TESTS = [
    "tests/e2e/test_pages_on_screen.py::test_a_deleted_blank_page_is_gone_from_the_screen_and_the_ink_stays_on_its_page"
]
