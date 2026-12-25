BUG = "Mac 给线换了颜色，再在一端补箭头的头：线变回了原来的颜色（037 审查）"
FILE = "packages/inksync/inksync/web/input-shape.js"
OLD = """    if (now.tool !== stroke.tool || now.color !== stroke.color || now.w !== stroke.w) return false;
"""
NEW = """"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_line_given_another_colour_elsewhere_keeps_it"]
