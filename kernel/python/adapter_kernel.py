"""把 tests/contract 的同步内核契约接到 Rust 内核。只翻译，不补救，见 tests/contract/seams.py。

    WB_CONTRACT_ADAPTER=adapter_kernel PYTHONPATH=kernel/python \\
        python -m pytest tests/contract/test_kernel_contract.py tests/contract/test_text_contract.py --runxfail

``--runxfail``：那里标着「现在的实现还没做到」的，这个内核都要做到。存储那条接缝原型没有做。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

import whiteboard_kernel
from seams import Kernel, Receipt, Snapshot, Storage


def _snapshot(found: Any) -> Optional[Snapshot]:
    if found is None:
        return None
    # 版面的名字由服务端放进发给网页的 epoch，契约里没有这一项（docs/backlog/034-decoupling.md）
    return Snapshot(**{name: value for name, value in found.items() if name != "layout"})


class RustKernel(Kernel):
    def __init__(self, root: Path, autosave: Optional[float]):
        self.kernel = whiteboard_kernel.Kernel(root, autosave)

    async def open(self, board, create=None):
        return _snapshot(await self.kernel.open(board, create))

    async def apply(self, board, cid, op, before=None):
        return Receipt(**await self.kernel.apply(board, cid, op, before))

    async def ops_since(self, board, epoch, seq):
        return await self.kernel.ops_since(board, epoch, seq)

    async def snapshot(self, board):
        return _snapshot(await self.kernel.snapshot(board))

    async def boards(self):
        return await self.kernel.boards()

    async def edit_meta(self, board, patch, quiet=False):
        return await self.kernel.edit_meta(board, patch, quiet)

    async def replace(self, board, meta, strokes):
        return await self.kernel.replace(board, meta, strokes)

    async def flush(self):
        return await self.kernel.flush()

    def on(self, event, callback):
        self.kernel.on(event, callback)

    async def close(self):
        await self.kernel.close()

    async def crash(self):
        await self.kernel.close(save=False)


def open_kernel(root: Path, autosave: Optional[float] = None) -> Kernel:
    return RustKernel(root, autosave)


def open_storage(root: Path) -> Storage:
    raise NotImplementedError("原型只做了同步内核这条接缝，见 kernel/README.zh-CN.md")


def storage_child(root: Path) -> List[str]:
    raise NotImplementedError("原型只做了同步内核这条接缝，见 kernel/README.zh-CN.md")
