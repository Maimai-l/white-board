BUG = "「没有测试网页输入会不会出现毛刺？」：Safari 读数突跳一下，线粗出一小截（043，用户 2026-12-25）"
FILE = "packages/inksync/inksync/web/stroke.js"
OLD = "  return [x + dx * k, y + dy * k, blend(raw, i, 2, WEIGHT)];"
NEW = "  return [x + dx * k, y + dy * k, raw[i][2]];"
TESTS = ["tests/e2e/test_pen_look.py::test_wrong_force_readings_leave_no_burr"]
