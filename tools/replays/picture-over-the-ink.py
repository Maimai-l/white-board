BUG = "035：图片盖住了先写的字"
FILE = "packages/inksync/inksync/web/underlay.js"
OLD = "  const under = strokes.filter((stroke) => kindOf(stroke).under);"
NEW = "  const under = [];"
TESTS = ["tests/e2e/test_pictures.py::test_pictures_stay_below_the_ink_however_the_screen_is_repainted"]
