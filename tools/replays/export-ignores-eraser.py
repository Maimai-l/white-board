BUG = "像素橡皮擦掉的地方导出后又出来了（审校 029 第 5 项）"
FILE = "whiteboard/inkpdf.py"
OLD = 'chains = stroke.get("m") or []'
NEW = "chains = []"
TESTS = ["tests/e2e/test_export_pens_on_screen.py::test_the_export_draws_pens_like_the_screen_does"]
