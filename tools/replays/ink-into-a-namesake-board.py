BUG = "白板删掉后又用同一个编号新建，断线时写在旧的那块上的笔迹跑进新的一块"
FILE = "packages/inksync/inksync/hub.py"
# 页面自己也会拦（net.js 的 _keepFromNamesake），所以这里用不带页面的测试
OLD = "        return len(parts) == 3 and parts[2] != self._tag(runtime.meta)\n"
NEW = "        return False\n"
TESTS = ["packages/inksync/tests/test_remembered_ops.py::test_ink_for_a_deleted_board_does_not_land_in_its_namesake"]
