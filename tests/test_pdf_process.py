"""坏 PDF 不能拖垮应用（docs/backlog/033-silent-data-loss.md 的 B1）。

样例在 ``tests/fixtures/bad-pdf/``：``nested.pdf`` 吃光内存，``crash.pdf`` 的第 2 页让 pdfium 崩溃，
``hang.pdf`` 的第 2 页画不完。前半是黑盒：起一个真的应用，像页面一样发请求，看它还在不在。后半直接用 ``docproc``。
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import pytest

from tests.test_export import Image, connect, draw, line, pdfium, pypdf, run, until
from whiteboard import docproc, docs

ROOT = Path(__file__).resolve().parents[1]
BAD = ROOT / "tests" / "fixtures" / "bad-pdf"


# ------------------------------------------------------------------ 起一个真的应用


def alive(pid):
    """还在跑，不算退出了、等着收尸的。"""
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def children(pid):
    lines = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines()
    pairs = [tuple(map(int, item.split())) for item in lines]
    return [child for child, parent in pairs if parent == pid and alive(child)]


def wait_until(condition, seconds=20.0):
    late = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < late, "等不到"
        time.sleep(0.02)


def _no_more_than_6_gb():
    """只在测试里：修复被撤掉时，应用不至于吃光整台机器。"""
    import resource

    if sys.platform != "darwin":  # macOS 不管这个限制
        resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))


class App:
    def __init__(self, folder):
        self.folder = folder
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.log = open(folder / "output.txt", "ab")
        args = ["--headless", "--no-mdns", "--no-bonjour", "--port", str(self.port), "--data-dir", str(folder / "data")]
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "run.py"), *args],
            env={**os.environ, "HOME": str(folder), "CFFIXED_USER_HOME": str(folder)},
            stdout=self.log,
            stderr=self.log,
            preexec_fn=_no_more_than_6_gb,
        )
        wait_until(self._answers)

    def _answers(self):
        assert self.proc.poll() is None, (self.folder / "output.txt").read_text()
        with socket.socket() as probe:
            return probe.connect_ex(("127.0.0.1", self.port)) == 0

    def logged(self):
        return (self.folder / "output.txt").read_text(errors="replace")

    def stop(self, how=signal.SIGINT):
        self.proc.send_signal(how)
        try:
            self.proc.wait(20)
        finally:
            self.proc.kill()  # 停不下来的也不留在机器上
            self.log.close()


@pytest.fixture
def app(tmp_path):
    started = App(tmp_path)
    yield started
    if started.proc.poll() is None:
        started.stop()


@asynccontextmanager
async def visitor(app):
    async with aiohttp.ClientSession(f"http://127.0.0.1:{app.port}") as client:
        yield client


async def upload(client, name):
    async with client.post(f"/api/doc?name={name}", data=(BAD / name).read_bytes()) as response:
        return response.status, await (response.json() if response.status == 200 else response.text())


async def get(client, path):
    async with client.get(path) as response:
        return response.status, await response.read()


async def lines_of(client, board):
    """白板上还剩哪几笔：从新的连接看，也就是别的设备看到的。"""
    ws = await client.ws_connect("/ws")
    await ws.send_json({"t": "hello", "role": "ipad", "client": f"look-{time.monotonic()}", "board": board, "since": 0})
    init = await until(ws, "init")
    await ws.close()
    return [stroke["id"] for stroke in init["strokes"]]


def test_a_pdf_that_eats_all_memory_is_only_refused(app):
    """导入那份 1942 字节的 PDF：说打不开，应用还在，正在写的白板接着写。"""

    async def main():
        async with visitor(app) as client:
            ws, board = await connect(client)
            await draw(ws, [line("before", 0, 0, 100, 100)])
            importing = asyncio.create_task(upload(client, "nested.pdf"))
            await draw(ws, [line("during", 0, 50, 100, 150)])
            status, text = await importing
            assert status == 400 and "可能已损坏" in text
            await draw(ws, [line("after", 0, 90, 100, 190)])
            assert await lines_of(client, board) == ["before", "during", "after"]
            assert app.proc.poll() is None

    run(main())
    assert re.search(r"\.pdf 第 1 页（probe）用的内存太多", app.logged())


def test_a_page_that_crashes_pdfium_is_the_only_one_lost(app):
    async def main():
        async with visitor(app) as client:
            ws, _ = await connect(client)
            status, made = await upload(client, "crash.pdf")
            assert status == 200
            board = made["board"]["id"]
            ws, shown = await connect(client, board=board)
            assert shown == board
            await draw(ws, [line("one", 50, 100, 300, 100), line("two", 50, 724, 300, 724)])

            assert (await get(client, f"/api/doc/{board}/0?w=400"))[0] == 200
            for width in (400, 640, 1024):  # 页面会换着宽度再要几次
                assert (await get(client, f"/api/doc/{board}/1?w={width}"))[0] == 404
            assert (await get(client, f"/api/doc/{board}/2?w=400"))[0] == 200

            status, body = await get(client, f"/api/doc/{board}/text-sizes")
            assert status == 200 and body == b'{"sizes": [24.0, null, 24.0]}'

            # 白板上的字都在，好的页照常导出；PDF 不用画页面，整份都导得出来
            assert await lines_of(client, board) == ["one", "two"]
            status, body = await get(client, f"/api/export/{board}?format=pdf")
            assert status == 200 and len(pypdf.PdfReader(io.BytesIO(body)).pages) == 3
            assert (await get(client, f"/api/export/{board}?format=png&select=0"))[0] == 200
            status, body = await get(client, f"/api/export/{board}?format=png&select=1")
            assert status == 400 and "第 2 页" in body.decode()

            # 别的文档照常打开、导出
            pdf = pdfium.PdfDocument.new()
            pdf.new_page(300, 300).close()
            fine = io.BytesIO()
            pdf.save(fine)
            async with client.post("/api/doc?name=fine.pdf", data=fine.getvalue()) as response:
                other = (await response.json())["board"]["id"]
            assert (await get(client, f"/api/doc/{other}/0?w=400"))[0] == 200
            assert (await get(client, f"/api/export/{other}?format=pdf"))[0] == 200
            assert app.proc.poll() is None
            return board

    board = run(main())
    assert re.search(rf"{board}\.pdf 第 2 页（view）让子进程崩溃了（SIG", app.logged())


def test_ink_on_a_page_that_crashes_survives_a_restart(app, tmp_path):
    """一打开又崩的那种白板：重新打开应用，字还在，应用也还在。"""

    async def write():
        async with visitor(app) as client:
            board = (await upload(client, "crash.pdf"))[1]["board"]["id"]
            ws, _ = await connect(client, board=board)
            await get(client, f"/api/doc/{board}/1?w=400")
            await draw(ws, [line("kept", 50, 724, 300, 724)])
            return board

    async def look(again, board):
        async with visitor(again) as client:
            assert (await get(client, f"/api/doc/{board}/1?w=400"))[0] == 404
            return await lines_of(client, board)

    board = run(write())
    app.stop()
    again = App(tmp_path)
    try:
        assert run(look(again, board)) == ["kept"]
        assert again.proc.poll() is None
    finally:
        again.stop()


@pytest.mark.parametrize("how", ["SIGINT", "SIGKILL"])
@pytest.mark.parametrize("busy", [False, True], ids=["idle", "busy"])
def test_no_process_is_left_behind(app, how, busy):
    """正常退出、被强制结束，读 PDF 的子进程都跟着没了；正在画一页画不完的也一样。"""

    async def main():
        async with visitor(app) as client:
            board = (await upload(client, "hang.pdf"))[1]["board"]["id"]
            if busy:
                asking = asyncio.create_task(get(client, f"/api/doc/{board}/1?w=400"))
                await asyncio.sleep(0)
                # 等它真的在画：一直占着处理器
                await asyncio.to_thread(wait_until, lambda: _seconds_used(children(app.proc.pid)) > 0.6)
                asking.cancel()

    run(main())
    [worker] = children(app.proc.pid)
    try:
        app.stop(getattr(signal, how))
        wait_until(lambda: not alive(worker), 5)
    finally:
        if alive(worker):  # 测出来留下了的，不能真的留在机器上
            os.kill(worker, signal.SIGKILL)


def _seconds_used(pids):
    """这几个进程用了多少处理器时间（秒）。"""
    total = 0.0
    for pid in pids:
        text = subprocess.run(["ps", "-o", "time=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        parts = [float(part) for part in text.replace("-", ":").split(":")] if text else []
        total += sum(part * 60**place for place, part in enumerate(reversed(parts)))
    return total


def test_pdfium_is_only_used_in_the_worker():
    """应用自己的进程里不加载 pdfium：别的模块一用它，坏 PDF 就又能把应用带走。"""
    users = [
        path.name for path in (ROOT / "whiteboard").rglob("*.py") if re.search(r"import pypdfium2", path.read_text())
    ]
    assert users == ["docworker.py"]


# ------------------------------------------------------------------ 子进程的规矩


@pytest.fixture
def pool(monkeypatch):
    """自己的一组子进程，数得清开过几个。"""
    made = docproc.Pool()
    made.started = []

    class Counted(docproc.Worker):
        def __init__(self):
            super().__init__()
            made.started.append(self)

    monkeypatch.setattr(docproc, "Worker", Counted)
    monkeypatch.setattr(docproc, "_pool", made)
    yield made
    made.close()
    wait_until(lambda: all(worker.proc.poll() is not None for worker in made.started), 10)


@pytest.fixture
def good(tmp_path):
    path = tmp_path / "good.pdf"
    path.write_bytes((BAD / "crash.pdf").read_bytes() + b"\n")  # 只用它好的第 1 页
    return path


def test_one_process_is_kept_and_reused(pool, good):
    for _ in range(3):
        docs.render_page(good, 0, 200)
    assert len(pool.started) == 1


def test_a_process_killed_while_idle_is_replaced(pool, good):
    first = docs.render_page(good, 0, 200)
    pool.started[0].proc.kill()
    pool.started[0].proc.wait()
    assert docs.render_page(good, 0, 200) == first
    assert len(pool.started) == 2


def test_a_process_that_retired_is_replaced_without_a_word(pool, good, monkeypatch, caplog):
    monkeypatch.setattr(docproc, "IDLE_SECONDS", 0.05)
    first = docs.render_page(good, 0, 200)
    pool.started[0].proc.wait(10)
    assert docs.render_page(good, 0, 200) == first
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_a_page_that_takes_too_long_is_given_up(pool, monkeypatch, caplog):
    monkeypatch.setattr(docproc, "LIMIT", 1.0)
    with pytest.raises(docs.DocError, match="第 2 页"):
        docs.render_page(BAD / "hang.pdf", 1, 400)
    assert pool.started[0].proc.poll() is not None
    assert re.search(r"hang\.pdf 第 2 页（view）太久没有做完", caplog.text)
    docs.render_page(BAD / "hang.pdf", 0, 400)


def test_a_page_that_eats_memory_is_given_up(pool, monkeypatch, caplog):
    monkeypatch.setattr(docproc, "MAX_MEMORY", 300 << 20)
    with pytest.raises(docs.DocError, match="第 1 页"):
        docs.probe(BAD / "nested.pdf")
    assert pool.started[0].proc.poll() is not None
    assert re.search(r"nested\.pdf 第 1 页（probe）用的内存太多", caplog.text)


def test_a_page_that_keeps_crashing_is_not_tried_again(pool, tmp_path):
    path = tmp_path / "crash.pdf"
    path.write_bytes((BAD / "crash.pdf").read_bytes())
    for _ in range(4):
        with pytest.raises(docproc.WorkerGone) as gone:
            docs.render_page(path, 1, 400)
    assert gone.value.why == "known"
    assert len(pool.started) == docproc.MAX_FAILURES
    docs.render_page(path, 0, 400)  # 别的页不受影响
    path.write_bytes((BAD / "crash.pdf").read_bytes() + b"\n")  # 换了一份文件，重新试
    with pytest.raises(docproc.WorkerGone) as gone:
        docs.render_page(path, 1, 400)
    assert gone.value.why == "crash"


def test_one_success_clears_the_count(pool, good, monkeypatch):
    """崩过一次又好了（比如当时内存不够）的页，不攒着算。"""
    for _ in range(3):
        docs.render_page(good, 0, 200)
        pool.started[-1].proc.kill()
        pool.started[-1].proc.wait()
    docs.render_page(good, 0, 200)


def test_a_file_that_keeps_hanging_gets_less_time(pool, monkeypatch):
    monkeypatch.setattr(docproc, "LIMIT", 1.0)
    monkeypatch.setattr(docproc, "SHORT_LIMIT", 0.2)
    monkeypatch.setattr(docproc, "MAX_FAILURES", 9)
    waits = []
    for _ in range(4):
        started = time.monotonic()
        with pytest.raises(docproc.WorkerGone):
            docs.render_page(BAD / "hang.pdf", 1, 400)
        waits.append(time.monotonic() - started)
    assert min(waits[:3]) >= 1.0 > waits[3]


def test_a_page_that_hangs_does_not_hold_up_other_files(pool, good, monkeypatch):
    monkeypatch.setattr(docproc, "PATIENCE", 0.1)
    stop, seen = threading.Event(), []

    def hang():
        try:
            docproc.call("view", BAD / "hang.pdf", 1, limit=60, cancel=stop, width=400)
        except docproc.WorkerGone as exc:
            seen.append(exc.why)

    threads = [threading.Thread(target=hang) for _ in range(2)]  # 同一份文件要两页，也只占一个子进程
    for thread in threads:
        thread.start()
    wait_until(lambda: pool.started)
    docs.render_page(good, 0, 200)
    assert len(pool.started) == 2
    assert not seen
    stop.set()  # 取消：结束子进程，不算这份文件失败
    for thread in threads:
        thread.join(20)
    assert seen == ["cancelled", "cancelled"]
    assert not pool._failures


def test_only_the_bad_pages_have_no_text_size(pool):
    assert docs.page_text_sizes(BAD / "crash.pdf", [0, None, 1, 2]) == [24.0, None, None, 24.0]


def test_a_process_that_cannot_start_is_said_so(pool, good, monkeypatch, caplog):
    real = docproc.command
    monkeypatch.setattr(docproc, "command", lambda fd: [sys.executable, "-c", "raise SystemExit('nope')"])
    with pytest.raises(docs.DocError, match="没有启动"):
        docs.render_page(good, 0, 200)
    assert "nope" in caplog.text
    monkeypatch.setattr(docproc, "command", lambda fd: ["/nonexistent/whiteboard"])
    with pytest.raises(docs.DocError, match="没有启动"):
        docs.render_page(good, 0, 200)
    monkeypatch.setattr(docproc, "command", real)
    docs.render_page(good, 0, 200)  # 没启动起来不算这份文件的错


def test_a_page_too_long_for_a_picture_is_refused(pool, tmp_path):
    """长截图存成的 PDF：放大到屏幕宽有几十万像素高，画出来要几 GB。"""
    path = tmp_path / "long.pdf"
    pdf = pdfium.PdfDocument.new()
    pdf.new_page(100, 14000).close()
    pdf.save(path)
    with pytest.raises(docs.DocError, match="第 1 页太长"):
        docs.render_page(path, 0, 1600)
    assert Image.open(io.BytesIO(docs.render_page(path, 0, 160)[0])).size == (160, 22400)


def test_pictures_leave_no_open_files(good):
    before = len(os.listdir("/dev/fd"))
    for _ in range(5):
        docs.render_page(good, 0, 800)
    assert len(os.listdir("/dev/fd")) <= before + 6  # 第一次用时开的子进程：套接字、管道、报错的文件
