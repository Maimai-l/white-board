BUG = "文件夹删除没成功，不告诉页面（测试审校 2026-12-24）"
FILE = "whiteboard/hub.py"
OLD = '        if await self.delete_folder(msg.get("name")):\n            await self.broadcast_boards()\n        elif conn.ext.get("follow"):\n            await self._send_boards(conn)\n'
NEW = '        if await self.delete_folder(msg.get("name")):\n            await self.broadcast_boards()\n'
TESTS = ["tests/test_server.py::test_a_folder_that_could_not_be_changed_shows_as_it_is"]
