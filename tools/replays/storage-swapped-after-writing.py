BUG = "刚写好的文件马上被别处换掉，当成自己写的，下次保存盖掉"
FILE = "packages/inksync/inksync/storage.py"
OLD = "                        stat = os.stat(tmp)\n                        os.replace(tmp, path)\n"
NEW = "                        os.replace(tmp, path)\n                        stat = path.stat()\n"
TESTS = ["packages/inksync/tests/test_two_computers.py::test_a_file_swapped_right_after_writing_is_noticed"]
