BUG = "系统清掉网页存的东西之后，iPad 上没送到的笔迹就没了（041 第 1 步）"
FILE = "packages/inksync/inksync/web/cache.js"
OLD = """    if (this.keeper) this.keeper.write([copyOf(item)], []);"""
NEW = ""
TESTS = ["tests/e2e/test_ipad_away.py::test_unsent_ink_survives_losing_the_web_storage"]
