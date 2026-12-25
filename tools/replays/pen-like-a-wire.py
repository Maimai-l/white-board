BUG = "「无数人都认为目前的笔迹算法奇丑无比」：外壳写的字粗细只差一成，像一根铁丝（043，用户 2026-12-25）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  if (tip) return half * Math.min(PEN_MOST, PEN_LEAST + PEN_GAIN * clamp(pressure, 0, 1));\n"
NEW = ""
TESTS = ["tests/e2e/test_pen_look.py::test_pressing_harder_shows"]
