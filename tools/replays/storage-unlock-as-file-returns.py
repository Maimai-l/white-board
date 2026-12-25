BUG = "文件刚下载完就点「仍然编辑」，得到一块空白板"
FILE = "packages/inksync/inksync/storage.py"
OLD = "            if _digest(target.read_bytes()) != doubt.stamp.digest:\n"
NEW = "            if False:\n"
TESTS = ["packages/inksync/tests/test_two_computers.py::test_unlocking_just_as_the_file_is_back_shows_its_content"]
