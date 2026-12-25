"""启动失败时告诉用户什么（docs/backlog/033-silent-data-loss.md 的 A4、A15）。

服务端起不来时，Mac 应用开一个写着原因的窗口，命令行打印同样的话。能认出来的原因用
:class:`StartupError`，说明直接写在异常里；其余的只说出错了、日志在哪。原因的细节都进日志。
"""

from __future__ import annotations

import errno
import logging
import sqlite3
from pathlib import Path

from inksync import dirlock

from . import resources

log = logging.getLogger(__name__)


class StartupError(RuntimeError):
    """启动不了，原因用户能处理。说明给用户看：一行一句（docs/ui-text.md），路径单独一行。

    ``unused`` 是换存储目录时怎么说这件事，不带怎么办：原来的目录还在用，不用重新打开。"""

    def __init__(self, text: str, unused: str):
        super().__init__(text)
        self.unused = unused


def open_data_dir(data_dir: Path) -> dirlock.DirLock:
    """建好存储目录并独占它，返回用完要 ``release()`` 的锁。

    备份在存储打开之前做，这段时间也不能有别的进程在写。同一个进程可以重复加锁：存储打开
    以后自己有一把，这里的就可以放开。别的进程占着时抛 ``dirlock.StorageBusyError``。
    """
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise storage_error(data_dir, exc) from exc
    return dirlock.acquire(data_dir)


def storage_error(data_dir: Path, exc: Exception) -> StartupError:
    """存储目录用不了：外置盘没接、没有权限、磁盘满了。"""
    log.error("startup.storage_error：存储目录 %s 无法打开：%r", data_dir, exc)
    full = getattr(exc, "errno", None) == errno.ENOSPC or (isinstance(exc, sqlite3.Error) and "full" in str(exc))
    if full:
        return StartupError(
            f"存储目录所在的磁盘已满\n{data_dir}\n腾出空间后重新打开白板", f"这个目录所在的磁盘已满\n{data_dir}"
        )
    return StartupError(
        f"无法打开存储目录\n{data_dir}\n接好磁盘或检查权限后重新打开白板", f"无法使用这个目录\n{data_dir}"
    )


def explain(where: str, exc: BaseException) -> str:
    """记下启动失败的原因，返回给用户看的说明，一行一句。``where`` 是哪里接住的。"""
    if isinstance(exc, (StartupError, dirlock.StorageBusyError)):
        log.error("%s：服务端没有启动：%s", where, exc)
        return str(exc)
    log.error("%s：服务端没有启动", where, exc_info=exc)
    return f"启动时出错\n详细信息见日志\n{resources.log_path()}"


def explain_unused(where: str, data_dir: Path, exc: BaseException) -> str:
    """换存储目录时新的用不了：和 :func:`explain` 一样，但是原来的目录还在用。"""
    explain(where, exc)  # 原因记进日志
    if isinstance(exc, StartupError):
        reason = exc.unused
    elif isinstance(exc, dirlock.StorageBusyError):
        reason = str(exc).splitlines()[0]
    else:
        reason = f"无法使用这个目录\n{data_dir}"
    return f"{reason}\n仍在使用原来的目录"
