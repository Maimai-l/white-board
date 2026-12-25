BUG = "补箭头的头还按着笔就撤销了那条线：抬笔以后手写的线和一支完整的箭头叠在一起（037 审查）"
FILE = "packages/inksync/inksync/web/input-shape.js"
OLD = """if (draw && draw.eaten.some(({ stroke }) => !this.getStroke(stroke.id))) this.unjoin(draw);"""
NEW = """"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_undoing_the_line_while_the_head_is_held_leaves_the_head"]
