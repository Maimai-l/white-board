BUG = "和外面换进来的文件只差几页，笔画一样，这边改的页没有留下（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/storage.py"
OLD = 'if all(now.get(key) == meta.get(key) for key in ("canvas", "layers")) and _has_all(theirs, draft.payload):'
NEW = "if _has_all(theirs, draft.payload):"
TESTS = [
    "packages/inksync/tests/test_outside_while_open.py::test_a_change_of_pages_alone_is_not_lost_to_a_file_with_every_stroke"
]
