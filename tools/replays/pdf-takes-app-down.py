BUG = "一份坏 PDF（吃光内存，或者让 pdfium 崩溃）让整个应用退出，几秒内写的字没了（033 的 B1）"
FILE = "whiteboard/docproc.py"
OLD = "    return _pool.call(op, *args, **kwargs)\n"
NEW = """    given = dict(zip(("path", "page"), args), **kwargs)
    given = {name: value for name, value in given.items() if name not in ("limit", "remember", "cancel")}
    got = []
    task = docworker.Task(lambda message: "got" in message and got.append(message["got"]))
    value = docworker.OPS[op](task, **{**given, **({"path": str(given["path"])} if "path" in given else {})})
    return result(value, got, task.fd)
"""
TESTS = [
    "tests/test_pdf_process.py::test_a_page_that_crashes_pdfium_is_the_only_one_lost",
    "tests/test_pdf_process.py::test_ink_on_a_page_that_crashes_survives_a_restart",
]
