BUG = "原件少写或者多写了 Q，导出后笔迹缩小、错位，不报错（033 的 B7）"
FILE = "whiteboard/docs.py"
OLD = "        ending = pagecontent.ending(b\" \".join(parts)) if parts is not None and sound else None\n"
NEW = "        ending = pagecontent.Ending(b\"q\\n\", b\"Q\\n\")\n"
TESTS = ["tests/test_export_content_state.py::test_ink_is_not_moved_by_what_the_page_left_behind"]
