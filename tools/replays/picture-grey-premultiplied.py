BUG = "035 审查 A2：灰度加预乘透明的 TIFF 收下了却画不出来，整块白板导不出"
FILE = "whiteboard/pictureworker.py"
OLD = 'if image.mode == "La":'
NEW = 'if image.mode == "没有这种":'
TESTS = [
    "tests/test_pictures.py::test_every_picture_that_is_accepted_can_be_shown",
    "tests/test_picture_export.py::test_a_grey_picture_with_premultiplied_transparency_is_exported",
]
