BUG = "035：把白板文件发给别人，或者换一台电脑，图片没有跟着走"
FILE = "whiteboard/picturefiles.py"
OLD = '            carried[src] = base64.b64encode(path.read_bytes()).decode("ascii")\n'
NEW = '            log.debug("picturefiles.pack：%s", path.name)\n'
TESTS = ["tests/test_picture_keep.py::test_a_board_file_sent_to_another_computer_brings_its_pictures"]
