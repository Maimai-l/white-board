BUG = "附属模块构造时抛错，整个界面起不来，没有提示（033 的 B3）"
FILE = "whiteboard/web/static/js/parts.js"
OLD = "    console.error(`parts ${key} 建的时候出错，别的照常`, err);"
NEW = "    throw err;"
TESTS = ["tests/e2e/test_broken_parts.py::test_a_part_that_throws_while_being_built_leaves_the_rest_working"]
