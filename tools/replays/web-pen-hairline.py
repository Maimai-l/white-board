BUG = "同一支笔在 Safari 里写的比外壳里细得多（043）"
FILE = "packages/inksync/inksync/web/input.js"
OLD = "    return this.draw.small ? penForce(event.pressure) : event.pressure;"
NEW = "    return event.pressure;"
TESTS = ["tests/e2e/test_pen_look.py::test_the_web_and_the_shell_write_equally_thick"]
