"""让 pdfium 在测试自己的进程里跑：要改它的某个函数、看应用怎么应付时用（平时它在子进程里，改不到）。"""

from __future__ import annotations

from whiteboard import docproc, docworker


def pdf_here(monkeypatch) -> None:
    monkeypatch.setattr(docproc, "call", _call)


def _call(op, path=None, page=None, limit=None, blob=b"", remember=True, cancel=None, **args):
    given = {"path": path and str(path), "page": page, "blob": blob}
    got = []
    task = docworker.Task(lambda message: "got" in message and got.append(message["got"]))
    value = docworker.OPS[op](task, **args, **{name: given[name] for name in given if given[name] not in (None, b"")})
    return docproc.result(value, got, task.fd)
