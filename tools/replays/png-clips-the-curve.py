BUG = "飞快写的圈导出成 PNG，弧顶被裁平：外框照采样点算，曲线鼓到了外面（043 审查时发现）"
FILE = "whiteboard/inkpdf.py"
OLD = '    if tool in ("pen", "marker"):\n        return pen_path('
NEW = '    if tool == "":\n        return pen_path('
TESTS = ["tests/e2e/test_export_pens_on_screen.py::test_a_circle_drawn_fast_keeps_its_outermost_ink"]
