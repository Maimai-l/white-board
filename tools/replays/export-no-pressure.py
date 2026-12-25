BUG = "导出时钢笔不看压感，整笔一样粗（审校 3）"
FILE = "whiteboard/inkpdf.py"
OLD = "return half * min(PEN_MOST, PEN_LEAST + PEN_GAIN * p)"
NEW = "return half"
TESTS = ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"]
