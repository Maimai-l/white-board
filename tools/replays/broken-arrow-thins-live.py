BUG = "箭头散开以后，另一台设备上正在写的头细了两成，抬笔才变回来（043 审查时发现）"
FILE = "packages/inksync/inksync/web/pad.js"
OLD = "          tip: stroke.tip, // 散开的箭头接着写，还是手写的线，粗细和收尖不能中途换\n"
NEW = ""
TESTS = [
    "tests/e2e/test_shape_pauses.py::test_the_other_screen_keeps_the_look_of_a_head_that_falls_apart",
]
