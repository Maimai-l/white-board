BUG = "升级 iPad App 时，别的手写服务里没送到的笔迹被发给白板的 Mac，那边的也删了（041 第 1 步审查）"
FILE = "ipad/Whiteboard/move.js"
OLD = """whiteboard: legacy || settings || !!last, legacy"""
NEW = """whiteboard: true, legacy"""
TESTS = ["tests/e2e/test_ipad_away.py::test_the_move_leaves_another_service_alone"]
