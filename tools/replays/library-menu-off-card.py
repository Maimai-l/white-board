BUG = "iPad 白板库长按出来的菜单偏出卡片：位置是从正在落回去、还大一圈的卡片上量的（044 画两遍比出来的）"
FILE = "whiteboard/web/static/js/ui-boards.js"
OLD = "        onStill: (box) => {\n"
NEW = "        onStill: () => {\n          const box = handle.getBoundingClientRect();\n"
TESTS = ["tests/e2e/test_ui_hard.py::test_ipad_library_with_hard_content"]
