BUG = "套索没载入时，点套索没有反应，也没有提示（033 的 B3）"
FILE = "whiteboard/web/static/js/tools-state.js"
OLD = "      if (this.onRefused) this.onRefused(this.broken.get(tool));\n"
NEW = ""
TESTS = ["tests/e2e/test_broken_parts.py::test_mac_entries_whose_part_is_missing_say_so"]
