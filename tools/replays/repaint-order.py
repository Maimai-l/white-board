BUG = "擦掉一笔、滚动白板之后，重叠的地方先写的盖住了后写的（局部重画没有按层叠次序）"
FILE = "packages/inksync/inksync/web/renderer.js"
OLD = "    inside.sort((a, b) => a.n - b.n);\n"
NEW = ""
TESTS = ["tests/e2e/test_repaint_order.py"]
