BUG = "Mac 右键菜单还在展开就指到「移到文件夹」，子菜单偏几个点、压住上一级（044 画两遍比出来的）"
FILE = "whiteboard/web/static/js/ui-menu.js"
OLD = "const box = restingBox(row, panel);"
NEW = "const box = row.getBoundingClientRect();"
TESTS = ["tests/e2e/test_mac_library.py::test_a_submenu_opened_at_once_sits_beside_its_row"]
