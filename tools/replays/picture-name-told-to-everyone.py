BUG = "035 审查 B1：看着别的白板的设备也收到图片的名字，凭它取走图片"
FILE = "whiteboard/routes/pictures.py"
OLD = "            if shows[conn.board]:\n"
NEW = "            if shows is not None:\n"
TESTS = [
    "tests/test_pictures.py::test_the_name_of_a_picture_is_told_only_to_devices_looking_at_the_picture",
]
