BUG = "同步盘换掉 .lock 之后锁失效，第二个进程照样能打开"
FILE = "packages/inksync/inksync/dirlock.py"
OLD = "for path, flags in ((root, os.O_RDONLY), (note, os.O_RDWR | os.O_CREAT)):"
NEW = "for path, flags in ((note, os.O_RDWR | os.O_CREAT),):"
TESTS = ["packages/inksync/tests/test_dirlock.py::test_the_lock_does_not_depend_on_a_file_that_can_be_replaced"]
