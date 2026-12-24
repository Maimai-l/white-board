BUG = "iPad 外壳里写字，每一笔快写完的地方突然粗出一截（毛刺）"
FILE = "packages/inksync/inksync/web/input.js"
OLD = "for (let i = entry.index; i < forces.length; i++) {"
NEW = "for (let i = entry.index; i === entry.index; i++) {"
TESTS = ["tests/e2e/test_shell_input.py::test_a_line_eases_off_without_a_bump_where_the_corrected_force_ends"]
