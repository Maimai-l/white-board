"""文档板：一台设备断线时写在第 2 页，另一台在前面插了一页空白，连上以后这一笔该还在原来那一页上。"""

from __future__ import annotations

import asyncio

import ink
import pytest

from inksync.hub import Conn
from inksync.policy import Principal
from whiteboard import docs, models
from whiteboard.hub import Hub
from whiteboard.store import BoardStore

PAGE = [600.0, 800.0]


class _Deaf:
    async def send_json(self, _message):
        return None


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="033 的 A23：断线时写的按旧的版面落下，中间插过、删过页就写到了别的页上（034 第 11 条）",
)
def test_ink_written_offline_stays_on_its_page_when_a_page_is_inserted(tmp_path):
    async def scenario():
        store = BoardStore(tmp_path)
        hub = Hub(store)
        doc = models.sanitize_doc({"type": "pdf", "name": "讲义.pdf", "ext": ".pdf", "pages": [PAGE, PAGE]})
        spec = {"canvas": models.doc_canvas(doc), "data": {"doc": doc}}
        board = (await hub.core.create_board(None, spec))["id"]
        # 断线的那台在第 2 页中间写了一笔；这时另一台在最前面插了一页
        second = docs.layout(doc["pages"])[1]
        written = ink.stroke("offline", 100)
        for i in range(1, len(written["p"]), 3):
            written["p"][i] = second["y"] + 400.0
        await hub.change_doc_pages(board, "insert-before", 0)
        ipad = Conn(hub.core, "ipad", _Deaf(), Principal(id=None, local=True))
        ipad.board = board
        await hub.core.handle_op(ipad, board, ink.add(written), "c1")
        runtime = hub.core.board(board)
        pages = docs.layout(models.doc_of(runtime.meta)["pages"])
        on = [bool(group) for group in docs.group_by_page(runtime.stroke_list(), pages)]
        await hub.core.stop()
        # 原来的第 2 页现在是第 3 页
        assert on == [False, False, True]

    asyncio.run(scenario())
