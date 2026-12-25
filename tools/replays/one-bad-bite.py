BUG = "一批擦痕里有一条服务端不收，其余的跟着丢了（测试审校 2026-12-24）"
FILE = "packages/inksync/inksync/web/ops.js"
OLD = '  return key && key !== "ids" && Array.isArray(op[key]) ?'
NEW = '  return key === "strokes" && Array.isArray(op[key]) ?'
TESTS = ["tests/e2e/test_reconnect.py::test_one_bite_the_mac_refuses_does_not_take_the_others_with_it"]
