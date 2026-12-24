BUG = "起伏小的波浪线画完停一下会被拉直（037）"
FILE = "packages/inksync/inksync/web/shape.js"
OLD = """  return !WAVES.some("""
NEW = """  return true || !WAVES.some("""
TESTS = ["tests/e2e/test_shapes.py::test_a_wavy_line_stays_as_drawn_when_the_pen_pauses"]
