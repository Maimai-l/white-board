BUG = "文件夹改名没成功，页面上一直是没改成的名字（测试审校 2026-12-24）"
FILE = "whiteboard/hub.py"
OLD = '        if await self.rename_folder(msg.get("name"), msg.get("to")):\n            await self.broadcast_boards()\n        elif conn.ext.get("follow"):\n            await self._send_boards(conn)\n'
NEW = (
    '        if await self.rename_folder(msg.get("name"), msg.get("to")):\n            await self.broadcast_boards()\n'
)
TESTS = ["tests/test_server.py::test_a_folder_that_could_not_be_changed_shows_as_it_is"]
