BUG = "035：应用忙不过来时上传的图片被说成用不了，页面扔掉了它那一份"
FILE = "whiteboard/routes/pictures.py"
OLD = '            if exc.why == "crash":\n'
NEW = "            if exc.why:\n"
TESTS = [
    "tests/test_pictures.py::test_only_a_picture_that_is_really_unusable_is_refused_for_good",
]
