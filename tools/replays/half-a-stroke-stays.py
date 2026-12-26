BUG = "设备写到一半断开，别的设备上一直留着半截笔迹（033 的 C4）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "      stroke.hidden = true;\n      this.renderer.setLive(`r:${stroke.id}`, null);\n"
NEW = ""
TESTS = ["tests/e2e/test_small_lost_things.py::test_half_a_stroke_goes_away_when_its_device_is_gone"]
