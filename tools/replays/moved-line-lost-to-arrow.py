BUG = "补箭头的头还没抬笔，Mac 插了一页把线挪走：抬笔以后挪过的线没了，箭头留在旧位置（037 审查）"
FILE = "packages/inksync/inksync/web/input.js"
OLD = """    this.checkEaten(draw);
"""
NEW = """"""
TESTS = ["tests/e2e/test_shape_pauses.py::test_a_page_inserted_while_the_head_is_held_does_not_lose_the_line"]
