BUG = "没有笔具盘的平板在「更多」里改名，按 Esc 想放弃，打了一半的名字却存下了（034 的 9.3）"
FILE = "whiteboard/web/static/js/overlays.js"
OLD = "  if (top.ownFields && inside && isTextField(event.target)) return;\n"
NEW = ""
TESTS = ["tests/e2e/test_overlays.py::test_escape_while_renaming_keeps_the_old_name_and_the_panel"]
