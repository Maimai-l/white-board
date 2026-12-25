BUG = "写得快的弯，墨在采样点连成的折线里面几个像素，橡皮点在墨上擦不掉（1.3.5 发布前审查查出来的，1.3.2 就有）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  const flat = strokeOutline(stroke).mid || [];\n  const reach"
NEW = "  const flat = stroke.p;\n  const reach"
TESTS = ["tests/e2e/test_sparse_ink.py::test_the_eraser_works_on_the_ink_itself"]
