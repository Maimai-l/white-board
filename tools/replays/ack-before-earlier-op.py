BUG = "两台设备的改动挨得很近，有的设备收到的先后和 Mac 上的不一样（027 的多设备测试）"
FILE = "packages/inksync/inksync/hub.py"
OLD = "        await self._after_ops(board_id, runtime, ops, source=conn, ack=ack)\n"
NEW = "        await conn.send(ack)\n        await self._after_ops(board_id, runtime, ops, source=conn)\n"
TESTS = [
    "packages/inksync/tests/test_protocol.py::test_every_connection_gets_acks_and_ops_in_the_order_they_were_applied"
]
