BUG = "PDF 的书签或者别的页上有一个对象写坏了，只选几页、插入空白页的白板整份导不出来（033 的 B31，审查时发现）"
FILE = "whiteboard/pdfcopy.py"
OLD = "        return None\n    try:\n        return item.get_object()\n    except Exception as exc:"
NEW = "        return None\n    try:\n        return item.get_object()\n    except ZeroDivisionError as exc:"
TESTS = ["tests/test_export_unreadable.py::test_a_good_page_is_exported_whatever_is_broken_elsewhere"]
