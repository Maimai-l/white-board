"""坏 PDF 不能拖垮应用（docs/backlog/033-silent-data-loss.md 的 B1）。

样例在 ``tests/fixtures/bad-pdf/``：``nested.pdf`` 吃光内存，``crash.pdf`` 的第 2 页让 pdfium 崩溃，
``hang.pdf`` 的第 2 页画不完。前半是黑盒：起一个真的应用，像页面一样发请求，看它还在不在。后半直接用 ``docproc``。
"""

from __future__ import annotations

import asyncio
import io
import json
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
from aiohttp.test_utils import TestClient, TestServer

from tests.test_export import Image, connect, draw, export, line, make_client, pdfium, pypdf, run, until
from whiteboard import docproc, docs, inkraster
from whiteboard.config import Config
from whiteboard.server import create_app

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
            assert status == 200 and json.loads(body)["sizes"] == [24.0, None, 24.0]

            # 点下去打字时要的那一页：坏的页当成没有字，好的页照常
            for index, there in ((0, True), (1, False)):
                status, body = await get(client, f"/api/doc/{board}/{index}/text")
                assert status == 200 and bool(json.loads(body)["lines"]) == there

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


@pytest.mark.parametrize("asking", ["one page many times", "several files", "text sizes"])
def test_quitting_does_not_wait_for_what_is_queued(app, asking):
    """有页画不完、后面还排着别的时退出：排着的不再开始，不是一件一件等到时限。"""

    async def main():
        async with visitor(app) as client:
            boards = [(await upload(client, "hang.pdf"))[1]["board"]["id"] for _ in range(3)]
            paths = {
                "one page many times": [f"/api/doc/{boards[0]}/1?w={w}" for w in (320, 400, 640, 1024, 1600, 2400)],
                "several files": [f"/api/doc/{board}/1?w={w}" for board in boards for w in (400, 640)],
                "text sizes": [f"/api/doc/{board}/text-sizes" for board in boards],
            }[asking]
            waiting = [asyncio.create_task(get(client, path)) for path in paths]
            await asyncio.sleep(0)
            await asyncio.to_thread(wait_until, lambda: _seconds_used(children(app.proc.pid)) > 1.5)
            started = time.monotonic()
            await asyncio.to_thread(app.stop)
            for task in waiting:
                task.cancel()
            return time.monotonic() - started

    assert run(main()) < 6
    assert not children(app.proc.pid)


def test_a_page_that_hangs_does_not_hold_up_the_other_pages(app):
    """一页画不完，页面又按几种清晰度要它：同一份 PDF 的别的页不用等到它超时。"""

    async def main():
        async with visitor(app) as client:
            board = (await upload(client, "hang.pdf"))[1]["board"]["id"]
            waiting = [asyncio.create_task(get(client, f"/api/doc/{board}/1?w={w}")) for w in (640, 1600, 2400)]
            await asyncio.to_thread(wait_until, lambda: _seconds_used(children(app.proc.pid)) > 0.6)
            started = time.monotonic()
            assert (await get(client, f"/api/doc/{board}/0?w=640"))[0] == 200
            assert time.monotonic() - started < 10
            assert not any(task.done() for task in waiting)
            for task in waiting:
                task.cancel()

    run(main())


def test_a_pdf_still_opens_after_the_idle_process_was_killed(app):
    """内存紧张时系统会结束闲着的子进程：下一份 PDF 照常导入，普通白板照常导出图片。"""

    async def main():
        async with visitor(app) as client:
            ws, board = await connect(client)
            await draw(ws, [line("ink", 0, 0, 100, 100)])
            assert (await upload(client, "crash.pdf"))[0] == 200
            for again in (lambda: upload(client, "hang.pdf"), lambda: get(client, f"/api/export/{board}?format=png")):
                for worker in children(app.proc.pid):
                    os.kill(worker, signal.SIGKILL)
                await asyncio.to_thread(wait_until, lambda: not children(app.proc.pid))
                status, body = await again()
                assert status == 200, body

    run(main())
    assert "ERROR" not in app.logged()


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
        def __init__(self, *args):
            super().__init__(*args)
            made.started.append(self)

    monkeypatch.setattr(docproc, "Worker", Counted)
    monkeypatch.setattr(docproc, "_pool", made)
    yield made
    made.close()
    wait_until(lambda: all(worker.proc.poll() is not None for worker in made.started), 10)


# 子进程里真的 docworker，只是照 faked() 说的，在某件事上先磨蹭、占内存或者死掉
FAKED = """
import json, os, pathlib, sys, time
sys.path[:0] = [{root!r}, {root!r} + "/packages/inksync"]
from whiteboard import docworker

def wrap(name, real):
    def op(task, **args):
        how = json.loads(pathlib.Path({plan!r}).read_text()).get(name, {{}})
        for page in [args["page"]] if "page" in args else args.get("pages") or [pair[0] for pair in args.get("pairs", ())]:
            task.at(page)
            if page in how.get("pages", [page]):
                time.sleep(how.get("sleep", 0))
                if how.get("die"):
                    os._exit(3)
        if how.get("die") and "blob" in args:
            os._exit(3)
        if args.get("scale", 0) > how.get("heavy above", 1e9):
            hog = b"x" * (400 << 20)
            time.sleep(30)
        return real(task, **args)
    return op

docworker.OPS = {{name: wrap(name, real) for name, real in docworker.OPS.items()}}
docworker.main()
"""


@pytest.fixture
def faked(monkeypatch, tmp_path):
    """``faked(view={"sleep": 0.5})``：接下来子进程画每一页之前先等半秒。每次调用换掉上一次说的。"""
    plan = tmp_path / "plan.json"
    code = FAKED.format(root=str(ROOT), plan=str(plan))
    real = docproc.command
    monkeypatch.setattr(docproc, "command", lambda fd: [sys.executable, "-c", code, *real(fd)[-3:]])

    def set_plan(**ops):
        plan.write_text(json.dumps(ops))

    set_plan()
    return set_plan


@pytest.fixture
def pages5(tmp_path):
    """五页空白的 PDF。"""
    pdf = pdfium.PdfDocument.new()
    for _ in range(5):
        pdf.new_page(300, 300).close()
    path = tmp_path / "pages5.pdf"
    pdf.save(path)
    return path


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


def test_a_process_that_only_ever_refused_retires_too(pool, good, monkeypatch, tmp_path):
    """开了子进程，做的第一件事是拒绝一份打不开的 PDF；闲够退出以后，好的 PDF 照常导入。"""
    monkeypatch.setattr(docproc, "IDLE_SECONDS", 0.05)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\nnothing")
    with pytest.raises(docs.DocError, match="打不开"):
        docs.probe(bad)
    pool.started[0].proc.wait(10)
    assert docs.probe(good)["total"] == 3


def test_ink_is_drawn_after_the_idle_process_was_killed(pool):
    canvas = Image.new("RGBA", (100, 100))
    for _ in range(2):
        inkraster.paint_strokes(canvas, [line("a", 10, 10, 90, 90)])
        pool.started[-1].proc.kill()
        pool.started[-1].proc.wait()
    assert canvas.getbbox()


def test_ink_that_cannot_be_drawn_does_not_blame_a_pdf(pool, faked):
    faked(ink={"die": True})
    with pytest.raises(docs.DocError) as gone:
        inkraster.paint_strokes(Image.new("RGBA", (100, 100)), [line("a", 10, 10, 90, 90)])
    assert "笔迹" in str(gone.value) and "PDF" not in str(gone.value)


def test_a_page_that_takes_too_long_is_given_up(pool, monkeypatch, caplog):
    monkeypatch.setattr(docproc, "LIMIT", 1.0)
    with pytest.raises(docs.DocError, match="第 2 页太复杂") as gone:
        docs.render_page(BAD / "hang.pdf", 1, 400)
    assert "损坏" not in str(gone.value)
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


def _render(path, index, width=200):
    """画一页用了多久、失败了是为什么。"""
    started = time.monotonic()
    try:
        docs.render_page(path, index, width)
        why = ""
    except docproc.WorkerGone as exc:
        why = exc.why
    return why, time.monotonic() - started


def test_the_process_that_reads_files_does_not_load_the_app():
    """每开一个子进程都要等它加载完：带上网页服务要多花半秒，翻 PDF 时看得出来。"""
    told = "import sys; from whiteboard import docworker; print(*(name.partition('.')[0] for name in sys.modules))"
    done = subprocess.run([sys.executable, "-c", told], cwd=ROOT, capture_output=True, text=True, check=True)
    assert not {"aiohttp", "inksync", "asyncio"} & set(done.stdout.split())


def test_a_file_that_keeps_hanging_gets_less_time(pool, faked, pages5, monkeypatch):
    monkeypatch.setattr(docproc, "LIMIT", 1.0)
    monkeypatch.setattr(docproc, "SHORT_LIMIT", 0.2)
    faked(view={"sleep": 9})
    seen = [_render(pages5, index) for index in range(4)]
    assert [why for why, _ in seen] == ["timeout"] * 4
    assert min(took for _, took in seen[:3]) >= 1.0 > seen[3][1]
    # 画成功一页就从头算：接下来慢的那一页有足够的时间
    faked()
    assert _render(pages5, 4)[0] == ""
    faked(view={"sleep": 0.5})
    assert _render(pages5, 4, 201)[0] == ""


def test_a_hurried_file_is_given_time_again_later(pool, faked, pages5, monkeypatch):
    """时限缩短以后，慢的页一直画不成、也就清不掉：过一会儿自己恢复。"""
    monkeypatch.setattr(docproc, "LIMIT", 0.6)
    monkeypatch.setattr(docproc, "SHORT_LIMIT", 0.1)
    monkeypatch.setattr(docproc, "SLOW_FOR", 3.0)
    faked(view={"sleep": 9})
    assert [_render(pages5, index)[0] for index in range(3)] == ["timeout"] * 3
    faked(view={"sleep": 0.3})
    assert _render(pages5, 3)[0] == "timeout"
    monkeypatch.setattr(docproc, "SLOW_FOR", 0.0)  # 过了 SLOW_FOR 秒
    assert _render(pages5, 4)[0] == ""


def test_measuring_text_slowly_costs_the_pages_nothing(pool, faked, pages5, monkeypatch, tmp_path):
    """大幅图纸：量字号每页都超时，看页、导出 PNG、导出写了字的 PDF 都照常（只是慢）。"""
    monkeypatch.setattr(docs, "TEXT_LIMIT", 0.2)
    monkeypatch.setattr(docproc, "SHORT_LIMIT", 0.2)
    slow = {"sleep": 0.5}
    faked(text_sizes=slow, view=slow, compare=slow)
    assert docs.page_texts(pages5, range(5)) == [(None, None)] * 5
    for index in range(5):
        assert _render(pages5, index)[0] == ""
    docs.export_pdf(pages5, [line("a", 10, 10, 90, 90)], tmp_path / "out.pdf")


def test_exports_are_not_hurried_by_pages_that_took_too_long(pool, faked, pages5, monkeypatch, tmp_path):
    monkeypatch.setattr(docproc, "LIMIT", 0.3)
    monkeypatch.setattr(docproc, "SHORT_LIMIT", 0.1)
    slow = {"sleep": 0.6}
    faked(view=slow, picture=slow, compare=slow, redraw=slow)
    assert [_render(pages5, index)[0] for index in range(3)] == ["timeout"] * 3
    docproc.call("picture", pages5, 0, limit=20, scale=1.0).pixels.image()
    docproc.call("redraw", pages5, limit=20, pages=[0], out=str(tmp_path / "redrawn.pdf"))
    docs.export_pdf(pages5, [line("a", 10, 10, 90, 90)], tmp_path / "out.pdf")


def test_an_export_that_took_too_long_can_be_tried_again_at_once(pool, faked, pages5):
    faked(picture={"sleep": 9})
    for _ in range(3):
        with pytest.raises(docproc.WorkerGone) as gone:
            docproc.call("picture", pages5, 0, limit=0.2, scale=1.0)
        assert gone.value.why == "timeout" and "损坏" not in str(gone.value)
    faked()
    docproc.call("picture", pages5, 0, limit=20, scale=1.0).pixels.image()


def test_a_page_that_took_too_long_is_tried_again_later(pool, faked, pages5, monkeypatch):
    """超时不等于坏：先歇一会儿，页面每秒来要也不再画；过了时间再试，画得出来就好了。"""
    monkeypatch.setattr(docproc, "LIMIT", 0.3)
    faked(view={"sleep": 9, "pages": [1]})
    assert _render(pages5, 1, 640)[0] == "timeout"
    for width in (640, 1600):  # 更清楚的只会更慢
        with pytest.raises(docproc.WorkerGone) as gone:
            docs.render_page(pages5, 1, width)
        assert gone.value.why == "known" and "损坏" not in str(gone.value)
    assert _render(pages5, 0, 640)[0] == ""
    faked()
    assert _render(pages5, 1, 200)[0] == ""  # 低一些的照常画
    assert _render(pages5, 1, 640)[0] == "known"
    now = time.monotonic
    monkeypatch.setattr(docproc.time, "monotonic", lambda: now() + docproc.PAUSE)
    assert _render(pages5, 1, 640)[0] == ""


def test_a_sharp_picture_that_needs_too_much_memory_leaves_the_others(pool, faked, pages5, monkeypatch):
    """600 dpi 用的内存太多，换成 144 dpi 照样导得出来。"""
    monkeypatch.setattr(docproc, "MAX_MEMORY", 300 << 20)
    faked(picture={"heavy above": 4.0})
    for why in ("memory", "memory", "known"):
        with pytest.raises(docproc.WorkerGone, match="清晰度") as gone:
            docproc.call("picture", pages5, 0, limit=20, scale=8.0)
        assert gone.value.why == why
    for scale in (2.0, 1.0):
        docproc.call("picture", pages5, 0, limit=20, scale=scale).pixels.image()


def test_a_page_whose_form_crashes_leaves_the_other_pages(pool, faked, pages5, tmp_path):
    """几页一起做的事，崩了只记那一页：别的页的表单照样现画。"""
    faked(redraw={"die": True, "pages": [1]})
    out = str(tmp_path / "redrawn.pdf")
    for why in ("crash", "known"):
        with pytest.raises(docproc.WorkerGone) as gone:
            docproc.call("redraw", pages5, limit=20, pages=[0, 1], out=out)
        assert (gone.value.why, gone.value.page) == (why, 1)
    docproc.call("redraw", pages5, limit=20, pages=[0, 2], out=out)


def test_nothing_new_starts_after_closing(pool, good):
    docs.render_page(good, 0, 200)
    pool.close()
    with pytest.raises(docproc.WorkerGone) as gone:
        docs.render_page(good, 0, 200)
    assert gone.value.why == "cancelled"
    assert docs.page_texts(good, [0, 2]) == [(None, None)] * 2
    assert len(pool.started) == 1
    pool.reopen()  # 换存储目录：服务端在同一个进程里重开
    docs.render_page(good, 0, 200)


def test_a_server_that_stops_late_leaves_the_next_one_reading(pool, good, tmp_path):
    """换存储目录：旧的服务端 8 秒没停下就不等了，它停完时新的已经开着。"""

    def serve(name):
        config = Config(tmp_path / name / "config.json")
        config.data_dir = tmp_path / name
        return TestClient(TestServer(create_app(config)))

    async def go():
        old, new = serve("old"), serve("new")
        await old.start_server()
        await new.start_server()
        try:
            await old.close()
            async with new.post("/api/doc?name=a.pdf", data=good.read_bytes()) as response:
                return response.status, await response.text()
        finally:
            await new.close()

    status, text = asyncio.run(go())
    assert status == 200, text


def test_pdfs_can_be_read_when_no_temporary_file_can_be_made(pool, good, monkeypatch, caplog):
    """磁盘一个字节都不剩时重新打开应用：看 PDF 用不着写磁盘。"""

    def full(*_args, **_kwargs):
        raise FileNotFoundError("No usable temporary directory found")

    monkeypatch.setattr(docproc.tempfile, "TemporaryFile", full)
    docs.render_page(good, 0, 200)
    assert "No usable temporary directory" in caplog.text
    monkeypatch.setattr(docproc, "command", lambda fd: [sys.executable, "-c", "raise SystemExit('nope')"])
    pool.close()
    pool.reopen()
    with pytest.raises(docs.DocError, match="没有启动"):
        docs.render_page(good, 0, 200)


def test_an_unexpected_error_is_logged_with_where_it_happened(pool, good, caplog):
    with pytest.raises(RuntimeError):
        docproc.call("view", good, page="first", width=200)
    assert "Traceback" in caplog.text and "docworker.py" in caplog.text


@pytest.mark.parametrize("args", [[], ["x", "y"], ["99", "600"]])
def test_starting_the_worker_by_hand_says_why_not(args):
    done = subprocess.run(
        [sys.executable, str(ROOT / "run.py"), "--pdf-worker", *args], capture_output=True, text=True, timeout=30
    )
    assert done.returncode == 1
    assert "不能单独运行" in done.stderr and "Traceback" not in done.stderr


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
    pages = docs.page_texts(BAD / "crash.pdf", [0, None, 1, 2])
    assert [page.size for page in pages] == [24.0, None, None, 24.0]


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


def test_time_limits_are_long_enough_for_real_files():
    """定过的几个时限：大幅图纸一页要画 40 多秒，导出 A1 的矢量图纸要 80 秒，改短了就又打不开、导不出。

    只比数：别的用例都把时限改小了跑，真等的话一条就要几分钟；数写错了没有别的地方看得出来。
    """
    assert (docproc.LIMIT, docproc.EXPORT_LIMIT, docproc.IDLE_SECONDS) == (90, 300, 600)


def test_an_exported_page_may_take_longer_than_one_on_the_screen(pool, faked, pages5, monkeypatch, tmp_path):
    """导出一页 PNG 用的是导出的时限：屏幕上早就放弃了的一页，照样导得出来。"""

    async def scenario():
        async with make_client(tmp_path) as (client, _app):
            done = await client.post("/api/doc?name=图纸.pdf", data=pages5.read_bytes())
            board = (await done.json())["board"]["id"]
            monkeypatch.setattr(docproc, "LIMIT", 0.3)
            faked(picture={"sleep": 0.8})
            answer = await export(client, board, format="png", select=[0], dpi=72)
            assert answer.status == 200, await answer.text()

    run(scenario())
