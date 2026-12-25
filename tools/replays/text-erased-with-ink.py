BUG = "像素橡皮擦掉写在字上的笔迹，屏幕上的字也没了（审校 029 补测试时发现）"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = """    if (!kindOf(stroke).erase) kept.push(stroke);
    if (!masked) continue;"""
NEW = "    if (!masked) continue;"
TESTS = ["tests/e2e/test_text_on_screen.py::test_the_eraser_takes_the_ink_and_leaves_the_text"]
