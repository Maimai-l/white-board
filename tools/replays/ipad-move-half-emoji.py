BUG = "旧地址下的文字里有半个表情，搬家每次都失败，同一地址下别的笔迹也搬不过来（041 第 1 步第二轮审查）"
FILE = "ipad/Whiteboard/move.js"
OLD = """return whole(JSON.stringify(await steps[step](JSON.parse(input))));"""
NEW = """return JSON.stringify(await steps[step](JSON.parse(input)));"""
TESTS = ["tests/e2e/test_ipad_away.py::test_half_an_emoji_does_not_stop_the_move"]
