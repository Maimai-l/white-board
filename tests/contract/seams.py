"""两条接缝的接口：同步内核和存储（docs/backlog/034-decoupling.md「目标：七条接缝」）。

契约测试（``test_kernel_contract.py``、``test_text_contract.py``、``test_storage_contract.py``）只用这里写的东西。换实现时
（例如 kernel/ 里的 Rust 内核）只写一份新的适配，测试不改：

* 适配是一个模块，提供 ``open_kernel``、``open_storage`` 和 ``storage_child``，默认用
  ``adapter_inksync``，环境变量 ``WB_CONTRACT_ADAPTER`` 换成别的；
* 适配只翻译，不补救：内核给出来的是活对象就原样交出去，失败了没说就不替它说。
  能从公开状态推出来的（例如哪几块还没存上）可以推。
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

Meta = Dict[str, Any]
Stroke = Dict[str, Any]
Op = Dict[str, Any]


@dataclass(frozen=True)
class Receipt:
    """``apply`` 的回答。``status``：``applied``（``op`` 是归一化后带 ``seq`` 的操作）、``unchanged``
    （合法，但没有可改的，例如重发）或 ``rejected``（``reason`` 说明原因，内容没有动）。"""

    status: str
    seq: int
    op: Optional[Op] = None
    reason: Optional[str] = None


@dataclass(frozen=True)
class Snapshot:
    meta: Meta
    strokes: List[Stroke]  # 按层叠顺序
    seq: int
    epoch: str
    locked: Optional[Dict[str, Any]] = None  # 只读的原因


class Kernel(abc.ABC):
    """同步内核：白板的内容和历史。不知道连接、权限和跟随。

    事件（``on``）：``changed(board, op)`` 内容变了；``saved(board, seq)`` 到 ``seq`` 为止的都已经在
    磁盘上；``failed(board, reason)`` 没存上，内容还在内存里，之后会再试。
    """

    @abc.abstractmethod
    async def open(self, board: str, create: Optional[Dict[str, Any]] = None) -> Optional[Snapshot]:
        """打开一块白板；不存在时按 ``create`` 新建，没给 ``create`` 返回 None。"""

    @abc.abstractmethod
    async def apply(self, board: str, cid: str, op: Op, before: Optional[Dict[str, Stroke]] = None) -> Receipt:
        """应用一个操作；同一个 ``cid`` 只生效一次。

        ``before``：设备改之前看到的那几笔（``{编号: 整笔}``）。和现在的不一样，就是别人在它不知道的
        时候改过或删过，文字框要合起来（docs/backlog/032 的「文字框怎么合」）。"""

    @abc.abstractmethod
    async def ops_since(self, board: str, epoch: str, seq: int) -> Optional[List[Op]]:
        """``seq`` 之后的操作；补不齐（换过 epoch、历史不够）时返回 None，调用方改取整块。"""

    @abc.abstractmethod
    async def snapshot(self, board: str) -> Optional[Snapshot]: ...

    @abc.abstractmethod
    async def boards(self) -> Dict[str, Meta]:
        """白板列表。"""

    @abc.abstractmethod
    async def edit_meta(self, board: str, patch: Dict[str, Any], quiet: bool = False) -> Optional[Meta]:
        """服务端改元数据。``quiet``：不记操作，由调用方自己通知。不合法时返回 None，内容不动。"""

    @abc.abstractmethod
    async def replace(self, board: str, meta: Meta, strokes: List[Stroke]) -> Optional[Meta]:
        """整块换掉，换一个 epoch。不合法时返回 None，内容不动。"""

    @abc.abstractmethod
    async def flush(self) -> Dict[str, str]:
        """把没存的都存下去。返回没存上的 ``{白板: 原因}``，全存上了是空的。"""

    @abc.abstractmethod
    def on(self, event: str, callback: Callable[..., None]) -> None: ...

    @abc.abstractmethod
    async def close(self) -> None:
        """正常退出：先存盘。"""

    @abc.abstractmethod
    async def crash(self) -> None:
        """断电：没存的就没了。"""


@dataclass(frozen=True)
class Document:
    meta: Meta
    strokes: List[Stroke]
    version: Any  # 交给 commit 的 expected，只能比相等
    problem: Optional[Dict[str, Any]] = None  # 没能完整读出来的原因


@dataclass(frozen=True)
class Commit:
    """``version`` 是写下去的版本。版本对不上时 ``conflict`` 为 True，两份都留着：一份在原来的
    编号上，另一份存成 ``kept_as`` 那块，哪份在哪里由实现定。写不下去不返回这个，抛异常。"""

    version: Any
    conflict: bool = False
    kept_as: Optional[str] = None


class Storage(abc.ABC):
    """存储：白板的文件和索引。别人不碰里面的文件，也看不到路径。"""

    @abc.abstractmethod
    def boards(self) -> Dict[str, Meta]: ...

    @abc.abstractmethod
    def read(self, board: str) -> Optional[Document]:
        """读一块。白板不存在时返回 None；在列表里却读不出来时返回 ``problem``，不当成空白板。"""

    @abc.abstractmethod
    def commit(self, board: str, meta: Meta, strokes: List[Stroke], expected: Any) -> Commit:
        """一次写完内容和索引。``expected``：据此改出这一份的版本，新白板是 None。"""

    @abc.abstractmethod
    def delete(self, board: str) -> bool: ...

    @abc.abstractmethod
    def close(self) -> None: ...


@dataclass
class Events:
    """把一个内核的事件按先后记下来。"""

    log: List[tuple] = field(default_factory=list)

    @classmethod
    def of(cls, kernel: Kernel) -> "Events":
        events = cls()
        for name in ("changed", "saved", "failed"):
            kernel.on(name, lambda *args, name=name: events.log.append((name, *args)))
        return events

    def named(self, name: str) -> List[tuple]:
        return [entry[1:] for entry in self.log if entry[0] == name]

    def saved_seq(self, board: str) -> int:
        return max((seq for one, seq in self.named("saved") if one == board), default=0)
