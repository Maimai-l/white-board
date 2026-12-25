"""换版本时的备份：带上 PDF 原件、按时间留、写到一半不留坏的、不占启动时限，恢复出来都打得开
（docs/backlog/033-silent-data-loss.md 的 A15）。

能从外面看的都从外面看：起真正的服务端，用网页发的那些请求建板、恢复、打开。
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
import types
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import aiohttp
import pytest

from test_app_spaces import hello, install_app, receive, stroke
from whiteboard import backup
from whiteboard.config import Config
from whiteboard.runner import ServerThread

ROOT = Path(__file__).resolve().parents[1]


def make_config(root: Path, name: str = "data", port: int = 8491) -> Config:
    config = Config(path=root / f"{name}.json")
    config.data_dir = root / name
    config.port = port
    return config


@contextmanager
def running(config: Config, **options):
    server = ServerThread(config, advertise=False, bonjour=False)
    server.start(**options)
    try:
        yield server
    finally:
        server.save_now()
        server.stop()


def get(server: ServerThread, path: str) -> bytes:
    with urllib.request.urlopen(f"http://127.0.0.1:{server.port}{path}", timeout=20) as response:
        assert response.status == 200
        return response.read()


def pdf_bytes(pages: int = 2) -> bytes:
    import pypdf

    writer = pypdf.PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=400)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def upload(server: ServerThread, name: str, data: bytes) -> str:
    request = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/doc?name={name}", data=data, method="POST")
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())["board"]["id"]


def make_library(config: Config) -> tuple[str, str]:
    """一块写了一笔的普通板和一块 PDF 文档板，返回两个 id。"""
    with running(config) as server:
        plain = server.hub.current_id
        server.hub.board().apply({"op": "add", "strokes": [{"id": "ink", "p": [0, 0, 0.5, 9, 9, 0.5]}]})
        doc = upload(server, "a.pdf", pdf_bytes())
    return plain, doc


def without_clone(monkeypatch) -> None:
    """测试 Mac 的磁盘（APFS）复制文件不用真的写一遍；这几个测试要的是真的在复制。"""
    monkeypatch.setattr(backup, "_clone", lambda source, target: False, raising=False)


def upgrades(config: Config) -> list[Path]:
    root = config.data_dir / "backups" / "upgrade"
    return sorted(p for p in root.iterdir() if not p.name.startswith(".")) if root.is_dir() else []


def opens_everything(config: Config, plain: str, doc: str) -> None:
    """普通板的笔迹、文档板的每一页和导出都在。"""
    with running(config) as server:
        boards = {meta["id"] for meta in json.loads(get(server, "/api/boards"))["boards"]}
        assert {plain, doc} <= boards
        assert [s["id"] for s in server.hub.store.load_board(plain)[1]] == ["ink"]
        for page in (0, 1):
            assert len(get(server, f"/api/doc/{doc}/{page}")) > 100
        assert get(server, f"/api/export/{doc}").startswith(b"%PDF")


def upgrade(config: Config, before: str = "1.0.0") -> Path:
    """像换了版本那样启动一次，返回这次做的备份。"""
    config.last_version = before
    count = len(upgrades(config))
    with running(config):
        pass
    made = upgrades(config)
    assert len(made) == count + 1
    return made[-1]


# ------------------------------------------------------------------ 恢复


def test_a_backup_copied_into_an_empty_folder_opens_boards_and_documents(tmp_path):
    config = make_config(tmp_path)
    plain, doc = make_library(config)
    made = upgrade(config)

    restored = make_config(tmp_path, "restored")
    shutil.copytree(made, restored.data_dir)
    shutil.rmtree(config.data_dir)  # 原来的整个没了也不影响
    opens_everything(restored, plain, doc)


async def answer_in_an_app(server: ServerThread, strokes=()) -> list[str]:
    """像刷题页那样打开应用里的第 3 题，写上 ``strokes``，返回这道题上原来有哪几笔。"""
    async with aiohttp.ClientSession(f"http://127.0.0.1:{server.port}") as client:
        ws, init = await hello(client, "q3")
        if strokes:
            await ws.send_json({"t": "op", "cid": "c1", "op": {"op": "add", "strokes": [stroke(s) for s in strokes]}})
            assert "rejected" not in await receive(ws, "ack", timeout=10)
        await ws.close()
    return [one["id"] for one in init["strokes"]]


def test_a_backup_also_restores_the_boards_of_apps(tmp_path):
    """应用（刷题一类）里写的单独存在 spaces/：备份里也要有，恢复之后打开那道题，写的都在。"""
    config = make_config(tmp_path)
    install_app(config)
    with running(config) as server:
        asyncio.run(answer_in_an_app(server, ["answer"]))
    made = upgrade(config)

    restored = make_config(tmp_path, "restored")
    shutil.copytree(made, restored.data_dir)
    install_app(restored)
    shutil.rmtree(config.data_dir)
    with running(restored) as server:
        assert asyncio.run(answer_in_an_app(server)) == ["answer"]


def test_an_old_backup_without_originals_still_restores_and_still_counts(tmp_path):
    """1.3.1 以前的备份里没有 docs/：补上现在的 docs/ 就能恢复，清理时也当成一份备份。"""
    config = make_config(tmp_path)
    plain, doc = make_library(config)
    root = config.data_dir / "backups" / "upgrade"
    old = root / "20260101-080000.000000001_1.2.0_to_1.3.0"
    old.mkdir(parents=True)
    shutil.copytree(config.data_dir / "boards", old / "boards")
    for name in ("index.sqlite", "space.json"):
        shutil.copy2(config.data_dir / name, old / name)

    upgrade(config)
    assert old in upgrades(config)
    restored = make_config(tmp_path, "restored")
    shutil.copytree(old, restored.data_dir)
    shutil.copytree(config.data_dir / "docs", restored.data_dir / "docs")
    opens_everything(restored, plain, doc)


# ------------------------------------------------------------------ 磁盘占用


def disk_use(folder: Path) -> int:
    """真正占的字节：同一个文件的几个硬链接只算一次，和 du 一样。"""
    seen = {}
    for path in folder.rglob("*"):
        if path.is_file():
            stat = path.stat()
            seen[(stat.st_dev, stat.st_ino)] = stat.st_size
    return sum(seen.values())


def library_with_a_big_original(config: Config, size: int = 3_000_000) -> bytes:
    (config.data_dir / "boards").mkdir(parents=True)
    (config.data_dir / "docs").mkdir()
    (config.data_dir / "boards" / "abc.wbz").write_bytes(b"board")
    data = os.urandom(size)
    (config.data_dir / "docs" / "abc.pdf").write_bytes(data)
    return data


def test_the_same_original_is_stored_once(tmp_path, monkeypatch):
    without_clone(monkeypatch)  # 克隆也不占空间，但按 inode 数看不出来；这里数的是硬链接
    config = make_config(tmp_path)
    data = library_with_a_big_original(config)
    for version in ("1", "2", "3", "4"):
        assert backup.backup_if_upgraded(config, version) is not None
    assert len(upgrades(config)) == 4
    for made in upgrades(config):
        assert (made / "docs" / "abc.pdf").read_bytes() == data
    assert disk_use(config.data_dir) < 1.5 * len(data)


def without_links(monkeypatch) -> None:
    """exFAT、有些网络盘：没有硬链接，也不能克隆。"""

    def refuse(*args, **kwargs):
        raise OSError(45, "Operation not supported")

    monkeypatch.setattr(backup.os, "link", refuse)
    without_clone(monkeypatch)


def originals(made: Path) -> dict[str, bytes] | None:
    """按 docs/format.zh-CN.md 写的办法从一份备份里取出原件；没带原件时返回 None。"""
    if (made / "docs").is_dir():
        return {path.name: path.read_bytes() for path in (made / "docs").iterdir()}
    if not (made / "originals.json").exists():
        return None
    used = json.loads((made / "originals.json").read_text("utf-8"))
    return {name: (made.parents[1] / "originals" / kept).read_bytes() for name, kept in used.items()}


def test_a_disk_without_hard_links_keeps_one_copy_of_the_originals(tmp_path, monkeypatch):
    """每份备份都带着原件，共用的那份不会每次多占一遍。"""
    config = make_config(tmp_path)
    data = library_with_a_big_original(config)
    without_links(monkeypatch)
    for version in ("1", "2", "3", "4"):
        assert backup.backup_if_upgraded(config, version) is not None
    assert [originals(made) for made in upgrades(config)] == [{"abc.pdf": data}] * 4
    assert disk_use(config.data_dir) < 2.5 * len(data)


def test_a_backup_does_not_change_when_the_board_file_is_damaged_in_place(tmp_path):
    config = make_config(tmp_path)
    library_with_a_big_original(config)
    made = backup.backup_if_upgraded(config, "1")
    with open(config.data_dir / "boards" / "abc.wbz", "r+b") as handle:
        handle.write(b"XXXXX")
    assert (made / "boards" / "abc.wbz").read_bytes() == b"board"


# ------------------------------------------------------------------ 留哪些


def test_a_good_backup_survives_many_upgrades_on_later_days(tmp_path, monkeypatch):
    """板坏了以后又连着升级，好的那份还在。"""
    config = make_config(tmp_path)
    library_with_a_big_original(config, 10)
    now = [time.mktime((2026, 12, 1, 9, 0, 0, 0, 0, -1))]
    monkeypatch.setattr(backup.time, "time_ns", lambda: int(now[0] * 1e9))
    good = backup.backup_if_upgraded(config, "good")
    (config.data_dir / "boards" / "abc.wbz").write_bytes(b"damaged")
    for version in range(12):
        now[0] += 3600 * 5
        assert backup.backup_if_upgraded(config, str(version)) is not None
    assert (good / "boards" / "abc.wbz").read_bytes() == b"board"
    assert len(upgrades(config)) < 13  # 也不是全都留着


class Clock:
    """备份看到的时间。"""

    def __init__(self, monkeypatch):
        self.now = time.mktime((2026, 12, 1, 9, 0, 0, 0, 0, -1))
        monkeypatch.setattr(backup.time, "time_ns", lambda: int(self.now * 1e9))

    def forward(self, days: float) -> None:
        self.now += days * 86400


def test_the_backup_just_made_stays_when_the_clock_is_wrong(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    many_boards(config)
    clock = Clock(monkeypatch)
    for version in range(20):
        clock.forward(days=7)
        backup.backup_if_upgraded(config, str(version))
    clock.now = time.mktime((2001, 1, 1, 9, 0, 0, 0, 0, -1))
    made = backup.backup_if_upgraded(config, "today")
    assert made in upgrades(config)


def test_the_last_backup_with_originals_outlives_newer_ones_without(tmp_path, monkeypatch):
    """原件一直放不下：带着原件的那一份不会被后来只有白板的挤掉。"""
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    clock = Clock(monkeypatch)
    first = backup.backup_if_upgraded(config, "0")
    shutil.rmtree(config.data_dir / "docs")
    (config.data_dir / "docs").symlink_to("/没接上/docs")
    for version in range(1, 15):
        clock.forward(days=8)
        backup.backup_if_upgraded(config, str(version))
    assert originals(first) == {"abc.pdf": data}


def test_fewer_backups_are_kept_when_every_one_is_a_full_copy(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    for version in range(60):
        clock.forward(days=0.5)
        backup.backup_if_upgraded(config, str(version))
    assert 5 < len(upgrades(config)) <= 8


def test_old_backups_make_room_for_a_new_one(tmp_path, monkeypatch):
    """磁盘满了：先清掉本来就该淘汰的旧备份，放得下就照常备份。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    for version in range(12):
        clock.forward(days=1)
        backup.backup_if_upgraded(config, str(version))
    before = upgrades(config)
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(
        backup.shutil,
        "disk_usage",
        lambda path: usage._replace(free=0 if set(before) <= set(upgrades(config)) else backup.RESERVE * 2),
    )
    clock.forward(days=1)
    told = []
    made = backup.backup_if_upgraded(config, "new", tell=told.append)
    assert made in upgrades(config) and told == []


def names(*stamps: str) -> list[str]:
    return [f"{stamp}.000000000_1.0_to_1.1" for stamp in stamps]


def test_which_backups_are_kept():
    """最近 5 份，加上最近 7 个有备份的日子和 8 个有备份的星期里最早的一份。"""
    day = names(*(f"20261207-{hour:02d}0000" for hour in range(8, 20)))
    kept = backup.to_keep(day)
    assert kept == {day[0], *day[-5:]}

    # 每天一份、连着三十天（12 月 1 日是星期二）：最近 7 天，再加几个星期里最早的那份
    month = names(*(f"202612{d:02d}-090000" for d in range(1, 31)))
    kept = backup.to_keep(month)
    assert set(month[-7:]) <= kept
    assert {month[0], month[6], month[13], month[20], month[27]} <= kept
    assert len(kept) == 7 + 4

    # 隔了很久没升级，最近几份照样留着；系统时钟跳到以后也不会把原来的清掉
    sparse = names("20240101-000000", "20250101-000000", "20260101-000000", "20360101-000000")
    assert backup.to_keep(sparse) == set(sparse)


def test_folders_with_other_names_are_never_deleted():
    odd = ["我自己留的", "20269999-000000_x_to_y"]
    many = names(*(f"20261207-{hour:02d}0000" for hour in range(8, 20)))
    assert set(odd) <= backup.to_keep(odd + many)


# ------------------------------------------------------------------ 没有硬链接的磁盘


def restore(made: Path, target: Path) -> None:
    """照 docs/format.zh-CN.md 的步骤恢复。"""
    shutil.copytree(made, target)
    if not (target / "docs").exists():
        (target / "docs").mkdir()
        for name, data in originals(made).items():
            (target / "docs" / name).write_bytes(data)


def test_a_backup_from_a_disk_without_hard_links_can_be_restored(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    plain, doc = make_library(config)
    without_links(monkeypatch)
    upgrade(config)
    made = upgrade(config, "1.1.0")
    restored = make_config(tmp_path, "restored")
    restore(made, restored.data_dir)
    shutil.rmtree(config.data_dir)
    opens_everything(restored, plain, doc)


def spoil(case: str, config: Config, monkeypatch) -> None:
    """上一份备份做好以后出的事，下一次升级时碰上。"""
    path = config.data_dir / "docs" / "abc.pdf"
    if case == "截断了":
        path.write_bytes(b"")
    elif case == "彻底删掉了":
        path.unlink()
    elif case == "docs 指向没接上的磁盘":
        shutil.rmtree(path.parent)
        path.parent.symlink_to("/没接上/docs")
    elif case == "整个 docs 没了":
        shutil.rmtree(path.parent)
    elif case in ("读不出来", "磁盘满了", "途中关了窗口"):
        os.utime(path, (1, 1))  # 同步盘重新下载过，修改时间变了
        (path.parent / "new.pdf").write_bytes(b"n" * 100)
        if case == "磁盘满了":
            full_disk(monkeypatch)
        elif case == "读不出来":
            real = open

            def broken(file, *args, **kwargs):
                if str(file) == str(path):
                    raise OSError(5, "Input/output error")
                return real(file, *args, **kwargs)

            monkeypatch.setattr("builtins.open", broken)


@pytest.mark.parametrize(
    "case",
    ["截断了", "彻底删掉了", "docs 指向没接上的磁盘", "整个 docs 没了", "读不出来", "磁盘满了", "途中关了窗口"],
)
@pytest.mark.parametrize("links", [True, False], ids=["有硬链接", "没有硬链接"])
def test_nothing_that_happens_later_takes_originals_out_of_an_earlier_backup(tmp_path, monkeypatch, case, links):
    """正在用的原件坏了、没了，或者下一次备份没做成：以前的备份里的原件一份不少。"""
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    without_clone(monkeypatch)
    if not links:
        without_links(monkeypatch)
    first = backup.backup_if_upgraded(config, "1")
    with monkeypatch.context() as patch:
        if case == "截断了" and links:  # 硬链接的是同一个文件，只有换成另一个文件才算
            (config.data_dir / "docs" / "abc.pdf").unlink()
        spoil(case, config, patch)
        asked = []

        def cancelled():
            asked.append(1)
            return case == "途中关了窗口" and len(asked) > 2

        try:
            backup.backup_if_upgraded(config, "2", cancelled=cancelled)
        except backup.BackupCancelled:
            assert case == "途中关了窗口"
    assert originals(first) == {"abc.pdf": data}
    # 后面的备份要么带着当时的全部原件，要么写明没带、缺哪些
    for made in upgrades(config)[1:]:
        kept = originals(made)
        lost = json.loads((made / "missing.json").read_text()) if (made / "missing.json").exists() else []
        now = {p.name for p in (config.data_dir / "docs").glob("*.pdf")}
        assert kept is None or set(kept) | {Path(name).name for name in lost} == now


def test_a_damaged_original_is_kept_beside_the_good_one(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    without_links(monkeypatch)
    first = backup.backup_if_upgraded(config, "1")
    (config.data_dir / "docs" / "abc.pdf").write_bytes(b"damaged")
    second = backup.backup_if_upgraded(config, "2")
    third = backup.backup_if_upgraded(config, "3")
    assert originals(first) == {"abc.pdf": data}
    assert originals(second) == originals(third) == {"abc.pdf": b"damaged"}
    assert len(list((config.data_dir / "backups" / "originals").iterdir())) == 2


def test_the_same_original_with_another_date_is_not_stored_again(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    without_links(monkeypatch)
    backup.backup_if_upgraded(config, "1")
    os.utime(config.data_dir / "docs" / "abc.pdf", (1, 1))
    made = backup.backup_if_upgraded(config, "2")
    assert originals(made) == {"abc.pdf": data}
    assert len(list((config.data_dir / "backups" / "originals").iterdir())) == 1


def test_shared_originals_go_away_with_the_last_backup_that_needs_them(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    (config.data_dir / "docs" / "gone.pdf").write_bytes(b"gone")
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    first = backup.backup_if_upgraded(config, "0")
    (config.data_dir / "docs" / "gone.pdf").unlink()
    pool = config.data_dir / "backups" / "originals"
    for version in range(1, 12):
        assert first not in upgrades(config) or (pool / "gone.pdf").exists()
        clock.forward(days=7)
        backup.backup_if_upgraded(config, str(version))
    assert first not in upgrades(config)
    assert [path.name for path in pool.iterdir()] == ["abc.pdf"]
    assert all(originals(made) == {"abc.pdf": data} for made in upgrades(config))


def test_an_unreadable_list_of_originals_keeps_all_of_them(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    library_with_a_big_original(config, 1000)
    without_links(monkeypatch)
    first = backup.backup_if_upgraded(config, "1")
    (first / "originals.json").write_text("{坏了")
    (config.data_dir / "docs" / "abc.pdf").unlink()
    backup.backup_if_upgraded(config, "2")
    assert (config.data_dir / "backups" / "originals" / "abc.pdf").exists()


def test_attribute_files_of_macos_are_not_backed_up(tmp_path, monkeypatch):
    """exFAT 上带扩展属性的 x 旁边有一个 ._x，它不是原件，删 x 时会跟着消失。"""
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 1000)
    without_links(monkeypatch)
    for folder, name in (("docs", "._abc.pdf"), ("boards", "._abc.wbz")):
        (config.data_dir / folder / name).write_bytes(b"attributes")
    made = backup.backup_if_upgraded(config, "1")
    assert originals(made) == {"abc.pdf": data}
    assert [path.name for path in (made / "boards").iterdir()] == ["abc.wbz"]


def test_old_backups_are_deleted_whole_on_exfat(tmp_path, monkeypatch, caplog):
    """删掉 x 时系统顺手删掉 ._x：随后找不到 ._x 不算出错，其余的接着删。"""
    config = make_config(tmp_path)
    library_with_a_big_original(config, 10)
    monkeypatch.setattr(backup, "to_keep", lambda names, *shares: set(sorted(names)[-1:]))
    many_boards(config)  # 新的那份也有这么多板，旧的不算白板最多的
    old = backup.backup_if_upgraded(config, "1")
    for i in range(20):
        (old / "boards" / f"._b{i}.wbz").write_bytes(b"x")
    real = os.unlink

    def unlink(path, **kwargs):
        real(path, **kwargs)
        name = os.path.basename(path)
        if not name.startswith("._"):
            Path(os.path.dirname(path), f"._{name}").exists() and real(os.path.join(os.path.dirname(path), f"._{name}"))

    monkeypatch.setattr(os, "unlink", unlink)
    backup.backup_if_upgraded(config, "2")
    left = [path.name for path in (config.data_dir / "backups" / "upgrade").iterdir()]
    assert left == [upgrades(config)[0].name]
    assert "删不掉" not in caplog.text


def small_disk(monkeypatch, config: Config, size: int) -> None:
    """一个不支持硬链接、``size`` 字节的小磁盘，上面只有这个白板库。留的余量也按比例缩小。"""
    without_links(monkeypatch)
    usage = shutil.disk_usage("/")

    def free(path):
        files = [found for found in config.data_dir.rglob("*") if found.is_file()]
        return usage._replace(free=max(0, size - sum(found.stat().st_size for found in files)))

    monkeypatch.setattr(backup.shutil, "disk_usage", free)
    monkeypatch.setattr(backup, "RESERVE", 200_000)
    monkeypatch.setattr(backup, "MARGIN", 20_000, raising=False)
    monkeypatch.setattr(backup, "SPARE", 5_000, raising=False)
    monkeypatch.setattr(backup, "_cluster", lambda folder: 1, raising=False)


def documents_and_boards(config: Config) -> None:
    """20 块板共 200 KB，20 份原件共 2 MB。"""
    many_boards(config)
    for i in range(20):
        (config.data_dir / "boards" / f"b{i}.wbz").write_bytes(b"b" * 10_000)
        (config.data_dir / "docs").mkdir(exist_ok=True)
        (config.data_dir / "docs" / f"b{i}.pdf").write_bytes(bytes([i]) * 100_000)


def shared(config: Config) -> list[str]:
    pool = config.data_dir / "backups" / "originals"
    return sorted(path.name for path in pool.iterdir()) if pool.exists() else []


def test_originals_that_do_not_fit_never_take_the_room_of_the_boards(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    documents_and_boards(config)
    small_disk(monkeypatch, config, 4_000_000)
    for version in ("2", "3", "4"):
        told = []
        made = backup.backup_if_upgraded(config, version, tell=told.append)
        assert made is not None and len(list((made / "boards").iterdir())) == 20
        assert originals(made) is None and [text.split("\n")[0] for text in told] == ["因磁盘空间不足没有备份 PDF 原件"]
        assert shared(config) == []


def test_originals_that_stop_fitting_half_way_are_taken_out_again(tmp_path, monkeypatch):
    """事先看放得下，复制途中磁盘被别的应用写满。"""
    config = make_config(tmp_path)
    documents_and_boards(config)
    small_disk(monkeypatch, config, 100_000_000)
    room = backup.shutil.disk_usage
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda path: room(path)._replace(free=0 if len(shared(config)) > 5 else 10**9)
    )
    assert originals(backup.backup_if_upgraded(config, "2")) is None
    assert shared(config) == []


@pytest.mark.parametrize("room", [100_000, 0], ids=["还放得下白板", "先清掉才放得下白板"])
def test_originals_left_behind_by_a_killed_backup_make_room_for_the_boards(tmp_path, monkeypatch, room):
    """上一次放了一半原件就被杀掉：没有清单列着它们，docs/ 里又都有同名的。"""
    config = make_config(tmp_path)
    documents_and_boards(config)
    pool = config.data_dir / "backups" / "originals"
    pool.mkdir(parents=True)
    for i in range(10):
        shutil.copy2(config.data_dir / "docs" / f"b{i}.pdf", pool)
    small_disk(monkeypatch, config, 2_200_000 + 1_000_000 + 200_000 + room)
    made = backup.backup_if_upgraded(config, "2")
    assert made is not None and len(list((made / "boards").iterdir())) == 20
    assert shared(config) == []


def test_boards_still_fit_next_time_when_the_originals_nearly_filled_the_disk(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    documents_and_boards(config)
    small_disk(monkeypatch, config, 100_000_000)
    first = backup.backup_if_upgraded(config, "2")
    assert len(originals(first)) == 20
    small_disk(monkeypatch, config, sum(p.stat().st_size for p in config.data_dir.rglob("*") if p.is_file()) + 230_000)
    second = backup.backup_if_upgraded(config, "3")
    assert second is not None and len(list((second / "boards").iterdir())) == 20
    assert len(originals(first)) == 20


def test_originals_leave_room_for_the_boards_of_the_next_backup(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    documents_and_boards(config)
    # 白板两份、原件两份、余量都放得下，只差下一次的白板
    small_disk(monkeypatch, config, 2 * 2_200_000 + 200_000 + 100_000)
    assert originals(backup.backup_if_upgraded(config, "2")) is None
    assert backup.backup_if_upgraded(config, "3") is not None


CLUSTER = 128 * 1024  # 大的 exFAT 磁盘一个文件最少占这么多


class ExFat:
    """一个大的 exFAT 磁盘，上面只有这个白板库：没有硬链接，文件和文件夹都按整簇占地方。"""

    def __init__(self, monkeypatch, config: Config, cluster: int = CLUSTER):
        without_links(monkeypatch)
        self.cluster = cluster
        self.folder, self.usage = config.data_dir, shutil.disk_usage("/")
        self.size = 0
        monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: self.usage._replace(free=max(0, self.free())))
        monkeypatch.setattr(backup, "_cluster", lambda folder: cluster, raising=False)

    def used(self) -> int:
        files = [path.stat().st_size if path.is_file() else 1 for path in self.folder.rglob("*")]
        return sum(-(-size // self.cluster) for size in files) * self.cluster

    def free(self) -> int:
        return self.size - self.used()

    def leave(self, free: int) -> None:
        self.size = self.used() + free


def small_boards_and_big_originals(config: Config) -> None:
    """30 块板各 20 KB（在大的 exFAT 上占 4 MB），3 份原件共 12 MB。"""
    for folder in ("boards", "docs"):
        (config.data_dir / folder).mkdir(parents=True)
    for i in range(30):
        (config.data_dir / "boards" / f"b{i}.wbz").write_bytes(bytes([i]) * 20_000)
    for i in range(3):
        (config.data_dir / "docs" / f"b{i}.pdf").write_bytes(bytes([i]) * 4_000_000)


def asked_for(text: str) -> int:
    """提示里说要多少可用空间，字节。"""
    return int(re.search(r"需要 (\d+) MB 可用空间", text)[1]) * 1_000_000


@pytest.mark.parametrize("room", [17, 24, 36, 60])
def test_every_later_upgrade_still_backs_up_the_boards(tmp_path, monkeypatch, room):
    """不管一开始剩多少（MB）、带没带原件，以后每次升级白板都备份得了。

    最近两份始终留着，所以磁盘至少要放得下三份白板。"""
    config = make_config(tmp_path)
    monkeypatch.setattr(backup, "MARGIN", 2_000_000)
    monkeypatch.setattr(backup, "RESERVE", 6_000_000)
    small_boards_and_big_originals(config)
    ExFat(monkeypatch, config).leave(room * 1_000_000)
    clock = Clock(monkeypatch)
    for version in range(14):
        clock.forward(days=4)
        told = []
        made = backup.backup_if_upgraded(config, str(version), tell=told.append)
        assert made is not None and len(list((made / "boards").iterdir())) == 30, (version, told)
        assert not told or "没有备份 PDF 原件" in told[0]


def test_older_backups_give_way_when_the_boards_do_not_fit(tmp_path, monkeypatch):
    """别的文件占掉了留的地方：多淘汰几份旧的，够了就停；带原件的最近一份还在，原件也没丢。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk, clock = ExFat(monkeypatch, config), Clock(monkeypatch)
    disk.leave(1_000_000_000)
    for version in range(5):
        clock.forward(days=1)
        backup.backup_if_upgraded(config, str(version))
    before = upgrades(config)
    disk.leave(24_000_000)
    told = []
    made = backup.backup_if_upgraded(config, "new", tell=told.append)
    assert upgrades(config) == [*before[1:], made] and told == []
    assert len(list((made / "boards").iterdir())) == 30 and len(originals(made)) == 3


def test_older_backups_give_way_where_unchanged_boards_are_shared(tmp_path, monkeypatch):
    """有硬链接、不能克隆的磁盘：每次全部白板都改过，就也是一份份完整的。没变的 docs/ 不占地方。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    without_clone(monkeypatch)
    clock, usage = Clock(monkeypatch), shutil.disk_usage("/")
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda path: usage._replace(free=37_000_000 - disk_use(config.data_dir))
    )
    monkeypatch.setattr(backup, "MARGIN", 20_000_000)
    for version in range(20):
        clock.forward(days=1)
        for board in (config.data_dir / "boards").iterdir():
            board.write_bytes(bytes([version]) * 20_000)
        made = backup.backup_if_upgraded(config, str(version))
        assert made is not None and len(originals(made)) == 3
        assert {path.read_bytes()[0] for path in (made / "boards").iterdir()} == {version}
    assert 2 < len(upgrades(config)) < 12


def test_backups_that_would_not_make_enough_room_all_stay(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk, clock = ExFat(monkeypatch, config), Clock(monkeypatch)
    disk.leave(1_000_000_000)
    for version in range(3):
        clock.forward(days=1)
        backup.backup_if_upgraded(config, str(version))
    before = upgrades(config)
    disk.leave(5_000_000)
    told = []
    assert backup.backup_if_upgraded(config, "new", tell=told.append) is None
    assert upgrades(config) == before
    # 照提示的数字腾出来，下一次就成
    disk.leave(asked_for(told.pop()))
    assert backup.backup_if_upgraded(config, "new", tell=told.append) is not None and told == []


def several_backups(config: Config, clock: Clock, count: int) -> list[Path]:
    made = []
    for version in range(count):
        clock.forward(days=1)
        made.append(backup.backup_if_upgraded(config, str(version)))
    return made


def names_of(paths: list[Path]) -> list[str]:
    return [path.name for path in paths]


def everything_expendable_goes(monkeypatch, config: Config) -> None:
    """磁盘一直放不下，又总以为删旧的有用：能淘汰的全被淘汰。"""
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(
        backup.shutil, "disk_usage", lambda path: usage._replace(free=10**7 - len(upgrades(config)) * 10**5)
    )
    monkeypatch.setattr(backup, "_freed_by", lambda root, folders, cluster: 10**10 if len(folders) > 1 else 10**5)


def lose_boards(made: Path, how: str) -> None:
    """最近一份备份几乎没有白板，看上去却不缺什么。"""
    if how == "没有 boards":  # 恢复时在访达里把它拖走了
        shutil.rmtree(made / "boards")
    elif how == "空目录":
        shutil.rmtree(made)
        made.mkdir()
    elif how == "没有白板文件":
        for path in (made / "boards").iterdir():
            path.unlink()
    elif how == "只有一块板":  # 升级时别的板还没同步下来
        for path in sorted((made / "boards").iterdir())[1:]:
            path.unlink()
    elif how == "都是空文件":  # 同步盘的占位文件，内容还没下载
        for path in (made / "boards").iterdir():
            path.write_bytes(b"")
    elif how == "缺板":
        (made / "boards" / "b1.wbz").unlink()
        (made / "missing.json").write_text('["boards/b1.wbz"]')


@pytest.mark.parametrize("how", ["没有 boards", "空目录", "没有白板文件", "都是空文件", "只有一块板", "缺板"])
def test_good_backups_stay_when_the_latest_one_is_nearly_empty(tmp_path, monkeypatch, how):
    """真有白板又齐全的最近两份、白板最多的一份始终留着，新的没写成也还有好的。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 5)
    lose_boards(made[-1], how)
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    # 只有一块板的看不出不对，算齐全的：留它、前一份，前一份也是白板最多的。
    # 只缺一块的还算得上好的，又是最近的，除了齐全的两份也留着
    kept = {"只有一块板": made[3:], "缺板": made[2:]}.get(how, made[2:4])
    assert names_of(upgrades(config)) == names_of(kept)
    assert len(list((made[3] / "boards").iterdir())) == 20


def test_the_backup_with_the_most_boards_stays(tmp_path, monkeypatch):
    """最近两份都只有一块板：再往前白板最多的那份还在。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 6)
    for nearly_empty in made[-2:]:
        lose_boards(nearly_empty, "只有一块板")
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of(made[3:])


def test_the_latest_good_backup_stays_beside_the_oldest_and_fullest(tmp_path, monkeypatch):
    """白板最多的是很早的一份，最近两份又几乎是空的：中间最近的那份好的也留着。"""
    config = make_config(tmp_path)
    many_boards(config, 22)
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    made = [backup.backup_if_upgraded(config, "first")]
    for name in ("b0.wbz", "b1.wbz"):
        (config.data_dir / "boards" / name).unlink()
    for version, days in enumerate((8, 8, 1, 1, 1, 1)):  # 隔得开，按平常的规则都留着
        clock.forward(days)
        made.append(backup.backup_if_upgraded(config, str(version)))
    for nearly_empty in made[-2:]:
        lose_boards(nearly_empty, "只有一块板")
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of([made[0], *made[4:]])


def test_ordinary_backups_need_no_more_than_two_to_stay(tmp_path, monkeypatch):
    """平常的情形（白板慢慢变多，偶尔删一块）：必须留的只有最近两份。"""
    config = make_config(tmp_path)
    many_boards(config, 30)
    without_links(monkeypatch)
    clock, made = Clock(monkeypatch), []
    for i in range(6):
        (config.data_dir / "boards" / f"new{i}.wbz").write_bytes(b"board")
        clock.forward(days=1)
        made.append(backup.backup_if_upgraded(config, f"v{i}"))
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of(made[-2:])


def test_a_complete_backup_is_preferred_among_equally_full_ones(tmp_path, monkeypatch):
    """一样多的几份里，缺了板的不算最多的那份，哪怕它更近。"""
    config = make_config(tmp_path)
    many_boards(config, 21)
    without_links(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 6)
    lose_boards(made[2], "缺板")  # 20 块，清单说缺了一块
    for path in (made[0], made[1], made[3]):
        (path / "boards" / "b1.wbz").unlink()  # 20 块，不缺
    for nearly_empty in made[-2:]:
        lose_boards(nearly_empty, "只有一块板")
    (made[3] / "missing.json").write_text('["boards/b1.wbz"]')
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    # 最多的里齐全又最近的是 made[1]；不少于一半的最近一份是 made[3]
    assert names_of(upgrades(config)) == names_of([made[1], *made[3:]])


def locked(monkeypatch, *folders: Path) -> None:
    """访达里勾了「锁定」的文件夹：改不了名，也删不掉。"""
    real = Path.rename

    def rename(path, target):
        if path in folders:
            raise PermissionError(1, "Operation not permitted", str(path))
        return real(path, target)

    monkeypatch.setattr(Path, "rename", rename)


def test_a_locked_backup_is_skipped(tmp_path, monkeypatch, caplog):
    """最旧的一份删不掉：不等它，删下一份，照常备份。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk = ExFat(monkeypatch, config)
    disk.leave(1_000_000_000)
    made = several_backups(config, Clock(monkeypatch), 5)
    locked(monkeypatch, made[0])
    monkeypatch.setattr(backup, "SETTLE", 3)
    disk.leave(24_000_000)
    new = backup.backup_if_upgraded(config, "new")
    assert names_of(upgrades(config)) == names_of([made[0], *made[2:], new])
    assert f"旧备份 {made[0]} 删不掉" in caplog.text


def test_nothing_is_deleted_when_only_a_locked_backup_would_make_room(tmp_path, monkeypatch):
    """要连删不掉的那份一起才放得下：别的也不删，必须留的更不删。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk = ExFat(monkeypatch, config)
    disk.leave(1_000_000_000)
    made = several_backups(config, Clock(monkeypatch), 5)
    locked(monkeypatch, made[0])
    disk.leave(16_000_000)  # 一份 4 MB，要 26 MB：得删三份，不算必须留的和锁定的只有两份
    told = []
    assert backup.backup_if_upgraded(config, "new", tell=told.append) is None
    assert names_of(upgrades(config)) == names_of(made) and "没有备份白板" in told[0]


def test_quitting_while_waiting_for_freed_space_stops_at_once(tmp_path, monkeypatch):
    """删了一份、正等磁盘报出空间时退出：马上停，也不当成空间不足。"""
    config = make_config(tmp_path)
    many_boards(config)
    for path in (config.data_dir / "boards").iterdir():
        path.write_bytes(b"x" * 200_000)
    without_links(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 5)
    monkeypatch.setattr(backup, "SETTLE", 5)
    usage, told = shutil.disk_usage("/"), []
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: usage._replace(free=backup.MARGIN + 100_000))
    started = time.monotonic()
    with pytest.raises(backup.BackupCancelled):
        backup.backup_if_upgraded(config, "new", tell=told.append, cancelled=lambda: len(upgrades(config)) < 5)
    assert time.monotonic() - started < 4 and told == []
    assert names_of(upgrades(config)) == names_of(made[1:])


def test_originals_that_go_with_old_backups_count_as_room(tmp_path, monkeypatch):
    """旧备份独自用着的共用原件也会跟着删掉：算上它们才放得下时，也要去删。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk = ExFat(monkeypatch, config)
    disk.leave(1_000_000_000)
    clock = Clock(monkeypatch)
    made = several_backups(config, clock, 2)
    for i, path in enumerate(sorted((config.data_dir / "docs").iterdir())):
        path.unlink()
        (config.data_dir / "docs" / f"new{i}.pdf").write_bytes(b"new")
    for i in range(3):
        clock.forward(days=1)
        made.append(backup.backup_if_upgraded(config, f"v{i}"))
    disk.leave(10_000_000)  # 要 25 MB。删三份白板腾出 12 MB 多，差的是前两份用的 12 MB 原件
    new = backup.backup_if_upgraded(config, "new")
    assert new is not None and names_of(upgrades(config)) == names_of([*made[2:], new])
    assert not [path for path in (config.data_dir / "backups" / "originals").iterdir() if path.name.startswith("b")]


def test_the_space_asked_for_the_originals_covers_the_next_boards(tmp_path, monkeypatch):
    """有硬链接、不能克隆：照提示腾出来，下一次先写一遍改过的白板，剩下的还放得下原件。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    boards = sorted((config.data_dir / "boards").iterdir())
    for path in boards:
        path.write_bytes(b"1" * 400_000)
    without_clone(monkeypatch)
    for name, size in (("RESERVE", 2_000_000), ("MARGIN", 1_000_000), ("SPARE", 100_000)):
        monkeypatch.setattr(backup, name, size)
    # docs/ 在别的磁盘上：链接不过去，要真的写一遍
    real, link = backup._Copy._is_free, backup._link
    monkeypatch.setattr(
        backup._Copy, "_is_free", lambda self, source, shared, original=False: real(self, source, shared)
    )
    monkeypatch.setattr(backup, "_link", lambda source, target: "docs" not in source.parts and link(source, target))
    usage, folder = shutil.disk_usage("/"), config.data_dir
    size = disk_use(folder) + 14_000_000
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: usage._replace(free=size - disk_use(folder)))
    clock, told = Clock(monkeypatch), []
    assert originals(backup.backup_if_upgraded(config, "1", tell=told.append)) is None
    size = disk_use(folder) + asked_for(told.pop())
    for path in boards:
        path.write_bytes(b"2" * 400_000)
    clock.forward(days=1)
    assert len(originals(backup.backup_if_upgraded(config, "2", tell=told.append))) == 3 and told == []


def test_many_nearly_empty_backups_do_not_push_out_the_good_one(tmp_path, monkeypatch):
    """磁盘不满，按份数淘汰：以后每次升级都只有一块板，白板最多的那份一直留着。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    good = several_backups(config, clock, 1)[0]
    for path in sorted((config.data_dir / "boards").iterdir())[1:]:
        path.unlink()
    several_backups(config, clock, 60)
    assert len(list((good / "boards").iterdir())) == 20


def test_a_backup_with_all_originals_never_gives_way(tmp_path, monkeypatch):
    """后来的几份放不下原件：再挤也留着带原件的最近一份，原件也还在。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    without_links(monkeypatch)
    clock = Clock(monkeypatch)
    made = several_backups(config, clock, 2)
    for path in (config.data_dir / "docs").iterdir():
        path.rename(tmp_path / path.name)
    (config.data_dir / "docs").rmdir()  # 没有 docs/：后来的都不带原件
    made += several_backups(config, clock, 4)
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of([made[1], *made[-2:]])
    assert len(originals(made[1])) == 3


def test_the_backup_that_unchanged_boards_are_shared_with_stays(tmp_path, monkeypatch):
    """有硬链接的磁盘：没变的白板正要和上一份共用，上一份缺了板也不能删。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_clone(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 5)
    lose_boards(made[-1], "缺板")
    (config.data_dir / "boards" / "new.wbz").write_bytes(b"x")  # 有一块要真的写
    everything_expendable_goes(monkeypatch, config)
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of(made[2:])


@pytest.mark.parametrize("links", [True, False], ids=["有硬链接", "没有硬链接"])
def test_deleting_stops_when_it_frees_nothing(tmp_path, monkeypatch, caplog, links):
    """删掉的还被本地快照占着，或者进了网盘的回收站：不能一份接一份删下去。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_links(monkeypatch) if not links else without_clone(monkeypatch)
    monkeypatch.setattr(backup, "SETTLE", 0.2)
    clock, made = Clock(monkeypatch), []
    for board in range(5):
        clock.forward(days=1)
        made.append(backup.backup_if_upgraded(config, f"v{board}"))
        for path in (config.data_dir / "boards").iterdir():
            path.write_bytes(bytes([board]) * 200_000)
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: usage._replace(free=26_000_000))
    monkeypatch.setattr(backup, "MARGIN", 24_000_000)
    told = []
    assert backup.backup_if_upgraded(config, "new", tell=told.append) is None
    assert names_of(upgrades(config)) == names_of(made[1:])
    assert told[0].startswith("因磁盘空间不足没有备份白板\n需要 ")
    assert "磁盘却没有多出地方" in caplog.text


def test_space_that_is_freed_a_little_later_counts(tmp_path, monkeypatch):
    """有的磁盘删完过一会儿才报出腾出来的空间。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk = ExFat(monkeypatch, config)
    disk.leave(1_000_000_000)
    clock = Clock(monkeypatch)
    made = several_backups(config, clock, 5)
    disk.leave(24_000_000)
    real, answers = disk.free, []

    def late():
        """空间变大以后，头几次还答原来的。"""
        now = real()
        if answers and now > answers[0] and len(answers) < 6:
            answers.append(now)
            return answers[0]
        answers[:1] = [now]
        return now

    monkeypatch.setattr(disk, "free", late)
    new = backup.backup_if_upgraded(config, "new")
    assert new is not None and len(answers) == 6
    assert names_of(upgrades(config)) == names_of([*made[1:], new])


def test_backups_that_share_everything_are_not_deleted_for_space(tmp_path, monkeypatch):
    """有硬链接、白板都没变过：删旧备份腾不出地方，一份都不动。"""
    config = make_config(tmp_path)
    many_boards(config)
    for path in (config.data_dir / "boards").iterdir():
        path.write_bytes(b"x" * 1_000_000)
    without_clone(monkeypatch)
    made = several_backups(config, Clock(monkeypatch), 5)
    (config.data_dir / "boards" / "new.wbz").write_bytes(b"x" * 5_000_000)
    usage = shutil.disk_usage("/")
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: usage._replace(free=backup.MARGIN))
    assert backup.backup_if_upgraded(config, "new") is None
    assert names_of(upgrades(config)) == names_of(made)


def test_older_backups_do_not_give_way_for_originals(tmp_path, monkeypatch):
    """原件不急：放不下就不带，不为它删旧备份。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    monkeypatch.setattr(backup, "RESERVE", 1_000_000)
    disk = ExFat(monkeypatch, config)
    disk.leave(1_000_000_000)
    clock = Clock(monkeypatch)
    (config.data_dir / "docs").rename(tmp_path / "docs")
    made = several_backups(config, clock, 5)
    (tmp_path / "docs").rename(config.data_dir / "docs")
    disk.leave(28_000_000)  # 白板放得下；再删掉两三份，原件也就放得下了
    clock.forward(days=1)
    told = []
    new = backup.backup_if_upgraded(config, "new", tell=told.append)
    assert originals(new) is None and "没有备份 PDF 原件" in told[0]
    assert names_of(upgrades(config)) == names_of([*made, new])


def test_originals_leave_room_for_all_the_backups_that_will_be_kept(tmp_path, monkeypatch):
    """每份白板占 7 MB 多：再放得下三份不够，再放得下七份才带原件。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    monkeypatch.setattr(backup, "RESERVE", 1_000_000)
    disk = ExFat(monkeypatch, config, 256 * 1024)
    for room, carried in ((60_000_000, False), (120_000_000, True)):
        shutil.rmtree(config.data_dir / "backups", ignore_errors=True)
        disk.leave(room)
        made = backup.backup_if_upgraded(config, str(room))
        assert (originals(made) is not None) == carried


def test_originals_need_no_room_for_later_boards_where_files_are_shared(tmp_path, monkeypatch):
    """能硬链接的磁盘（普通的 Mac 磁盘）：每份备份不是完整的一遍，不用留八份白板的地方。"""
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    without_clone(monkeypatch)
    monkeypatch.setattr(backup, "RESERVE", 1_000_000)
    monkeypatch.setattr(backup, "MARGIN", 1_000_000)
    # docs/ 在别的磁盘上：链接不过去，要真的写一遍
    real, link = backup._Copy._is_free, backup._link
    monkeypatch.setattr(
        backup._Copy, "_is_free", lambda self, source, shared, original=False: real(self, source, shared)
    )
    monkeypatch.setattr(backup, "_link", lambda source, target: "docs" not in source.parts and link(source, target))
    disk = 1_000_000 + 12_500_000 + 700_000 + 500_000
    usage = shutil.disk_usage("/")

    def free(path):
        copied = [path for path in (config.data_dir / "backups").rglob("*") if path.is_file()]
        return usage._replace(free=disk - sum(path.stat().st_size for path in copied))

    monkeypatch.setattr(backup.shutil, "disk_usage", free)
    assert len(originals(backup.backup_if_upgraded(config, "1"))) == 3


@pytest.mark.parametrize(
    "taken, unit, size",
    [
        (256, 512, 128 * 1024),  # macOS 上的 exFAT：statvfs 只说 512
        (2048, 4096, 256 * 1024),  # 有的网盘说一个字节占 1 MB
        (0, 65536, 65536),  # 占多少不知道的，看 statvfs
        (0, 512, 4096),
    ],
)
def test_the_space_a_small_file_takes_is_measured(tmp_path, monkeypatch, taken, unit, size):
    real = Path.stat

    def stat(path, **kwargs):
        if path.name == ".size-probe":
            return types.SimpleNamespace(st_blocks=taken, st_mode=0o100644)
        return real(path, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(backup.os, "statvfs", lambda folder: types.SimpleNamespace(f_frsize=unit))
    assert backup._cluster(tmp_path) == size
    assert list(tmp_path.iterdir()) == []


def test_nothing_of_the_measurements_stays_in_the_backup(tmp_path):
    config = make_config(tmp_path)
    many_boards(config)
    made = backup.backup_if_upgraded(config, "1")
    assert [path.name for path in made.iterdir() if path.name != "docs"] == ["boards"]


@pytest.mark.parametrize("convert", [False, True], ids=["升级", "1.0.x 转换格式"])
def test_the_space_asked_for_the_boards_is_enough(tmp_path, monkeypatch, convert):
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    shutil.rmtree(config.data_dir / "docs")
    for i in range(300):
        (config.data_dir / "boards" / f"small{i}.wbz").write_bytes(b"x")
    if convert:
        (config.data_dir / "index.json").write_text("{}")
    disk, told = ExFat(monkeypatch, config), []
    disk.leave(20_000_000)
    if convert:
        with pytest.raises(backup.BackupError) as raised:
            backup.backup_if_upgraded(config, "2")
        told.append(str(raised.value))
    else:
        assert backup.backup_if_upgraded(config, "2", tell=told.append) is None
    disk.leave(asked_for(told.pop()))
    assert backup.backup_if_upgraded(config, "2", tell=told.append) is not None and told == []


@pytest.mark.parametrize("earlier", [0, 3, 12], ids=["第一次", "有几份", "攒够了"])
def test_the_space_asked_for_the_originals_is_enough(tmp_path, monkeypatch, earlier):
    config = make_config(tmp_path)
    small_boards_and_big_originals(config)
    disk, clock, told = ExFat(monkeypatch, config, 256 * 1024), Clock(monkeypatch), []  # 一份白板 7 MB 多
    originals_away = config.data_dir / "docs"
    originals_away.rename(tmp_path / "docs")
    disk.leave(1_000_000_000)
    for version in range(earlier):
        clock.forward(days=2)
        backup.backup_if_upgraded(config, str(version))
    (tmp_path / "docs").rename(originals_away)
    disk.leave(100_000_000)
    clock.forward(days=7)
    assert originals(backup.backup_if_upgraded(config, "a", tell=told.append)) is None
    disk.leave(asked_for(told.pop()))
    clock.forward(days=7)
    assert len(originals(backup.backup_if_upgraded(config, "b", tell=told.append))) == 3 and told == []


def test_a_backup_stopped_while_storing_originals_takes_them_out_again(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    documents_and_boards(config)
    without_links(monkeypatch)
    with pytest.raises(backup.BackupCancelled):
        backup.backup_if_upgraded(config, "2", cancelled=lambda: len(shared(config)) > 5)
    assert shared(config) == []


def test_an_original_whose_name_changed_case_stays(tmp_path, monkeypatch):
    """磁盘不分大小写时，清单里写的是 abc.PDF，共用文件夹里的文件叫 abc.pdf。"""
    config = make_config(tmp_path)
    library_with_a_big_original(config, 1000)
    without_links(monkeypatch)
    first = backup.backup_if_upgraded(config, "1")
    (first / "originals.json").write_text('{"abc.PDF": "abc.PDF"}')
    (config.data_dir / "docs" / "abc.pdf").unlink()
    backup.backup_if_upgraded(config, "2")
    assert shared(config) == ["abc.pdf"]


def test_a_file_name_that_is_not_utf8_does_not_stop_the_start(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    library_with_a_big_original(config, 1000)
    strange = os.fsdecode(b"a\xff.pdf")
    try:
        (config.data_dir / "docs" / strange).write_bytes(b"strange")
    except OSError:
        pytest.skip("这个文件系统不收这样的名字")
    without_links(monkeypatch)
    with running(config) as server:
        get(server, "/api/boards")
    made = upgrades(config)[0]
    assert originals(made)[strange] == b"strange"


# ------------------------------------------------------------------ 几个进程、几个目录


def start_a_slow_backup(config: Config, tmp_path: Path) -> subprocess.Popen:
    """另一个进程里的备份：写了几块板以后停住，标准输入来一行再接着写。"""
    script = tmp_path / "slow.py"
    script.write_text(
        textwrap.dedent(
            """
            import shutil, sys
            from pathlib import Path
            from whiteboard import backup
            from whiteboard.config import Config

            count, real = [], backup._copy_file

            def copy(source, target, check):
                count.append(source)
                if len(count) == 5:
                    print("half", flush=True)
                    sys.stdin.readline()
                return real(source, target, check)

            backup._copy_file = copy
            backup._clone = lambda source, target: False
            print(backup.backup_if_upgraded(Config(path=Path(sys.argv[1])), "9.9.9"), flush=True)
            """
        ),
        "utf-8",
    )
    process = subprocess.Popen(
        [sys.executable, str(script), str(config.path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "packages" / "inksync")])},
    )
    assert process.stdout.readline().strip() == "half"
    return process


def many_boards(config: Config, count: int = 20) -> None:
    (config.data_dir / "boards").mkdir(parents=True, exist_ok=True)
    for i in range(count):
        (config.data_dir / "boards" / f"b{i}.wbz").write_bytes(b"board")
    config.last_version = "1.0"
    config.save()


def test_two_processes_backing_up_at_once_both_get_everything(tmp_path):
    """磁盘不支持锁时两个进程可能同时备份：都是全的，谁也不清掉对方正在写的。"""
    config = make_config(tmp_path)
    many_boards(config)
    other = start_a_slow_backup(config, tmp_path)
    try:
        assert backup.backup_if_upgraded(Config(path=config.path), "9.9.9") is not None
        out, _ = other.communicate("go\n", timeout=20)
    finally:
        other.kill()
        other.wait(10)
    assert Path(out.strip()).is_dir()
    made = upgrades(config)
    assert len(made) == 2
    assert [len(list((path / "boards").iterdir())) for path in made] == [20, 20]


def test_a_backup_whose_folder_disappears_does_not_count(tmp_path, monkeypatch):
    """写到一半的文件夹被别人删了：这次备份算没做成，不把文件夹建回来接着写。"""
    config = make_config(tmp_path)
    many_boards(config)
    without_clone(monkeypatch)
    asked, told = [], []

    def cancelled():
        asked.append(1)
        if len(asked) == 6:
            for unfinished in (config.data_dir / "backups" / "upgrade").glob(".partial-*"):
                shutil.rmtree(unfinished)
        return False

    assert backup.backup_if_upgraded(config, "2", tell=told.append, cancelled=cancelled) is None
    assert upgrades(config) == []
    assert told == ["因文件读写出错没有备份白板"]
    assert backup.backup_if_upgraded(config, "2") is not None  # 下次启动再试


def test_a_file_that_disappears_from_the_unfinished_backup_is_noticed(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    many_boards(config)
    without_clone(monkeypatch)
    real, copied = backup._copy_file, []

    def copy(source, target, check):
        real(source, target, check)
        copied.append(Path(target))
        if len(copied) == 5:
            copied[0].unlink()

    monkeypatch.setattr(backup, "_copy_file", copy)
    assert backup.backup_if_upgraded(config, "2") is None
    assert upgrades(config) == []


def test_a_half_written_backup_of_another_computer_is_left_alone_for_a_day(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    many_boards(config)
    foreign = config.data_dir / "backups" / "upgrade" / ".partial-20260101-000000.000000000_1_to_2"
    (foreign / "boards").mkdir(parents=True)
    (foreign / ".writer.json").write_text('{"pid": 1, "host": "另一台电脑"}')
    backup.backup_if_upgraded(config, "2")
    assert foreign.exists()
    monkeypatch.setattr(backup, "ABANDONED_AFTER", 0)
    backup.backup_if_upgraded(config, "3")
    assert not foreign.exists()


def test_opening_another_folder_first_does_not_skip_the_backup(tmp_path):
    """--data-dir 打开过一个空目录，之后真正的白板库照样备份；各个目录各记各的，只备份一次。"""
    config = make_config(tmp_path)
    many_boards(config)
    trial = Config(path=config.path)
    trial.set_runtime(data_dir=tmp_path / "empty")
    assert backup.backup_if_upgraded(trial, "2") is None

    config = Config(path=config.path)
    assert backup.backup_if_upgraded(config, "2") is not None
    assert backup.backup_if_upgraded(Config(path=config.path), "2") is None


def test_a_store_of_an_older_version_is_not_backed_up_again_for_the_same_version(tmp_path):
    """以前的版本只在配置里记版本，存储目录里没有：照样认。"""
    config = make_config(tmp_path)
    many_boards(config)
    config.last_version = "2"
    assert backup.backup_if_upgraded(config, "2") is None
    config.last_version = ""  # 之后换过目录：存储目录里已经记下了，不用再靠配置
    assert backup.backup_if_upgraded(config, "2") is None
    assert backup.backup_if_upgraded(config, "3") is not None


def test_going_back_to_a_version_that_only_knows_the_config_is_noticed(tmp_path):
    config = make_config(tmp_path)
    many_boards(config)
    assert backup.backup_if_upgraded(config, "3") is not None
    config.last_version = "1.3.0"  # 中间用 1.3.0 打开过，它不认识存储目录里的记录
    assert backup.backup_if_upgraded(config, "3") is not None


def test_two_computers_with_different_versions_do_not_back_up_every_time(tmp_path):
    """同步盘上的目录，两台电脑的版本不同，轮流打开。"""
    config = make_config(tmp_path)
    many_boards(config)
    ours, theirs = tmp_path / "a.json", tmp_path / "b.json"
    for path in (ours, theirs):
        shutil.copyfile(config.path, path)
    for _ in range(6):
        backup.backup_if_upgraded(Config(path=ours), "2")
        backup.backup_if_upgraded(Config(path=theirs), "3")
    assert len(upgrades(config)) == 2

    # 其中一台真的升级了，照常备份；退回去再升上来也是
    assert backup.backup_if_upgraded(Config(path=ours), "4") is not None
    assert backup.backup_if_upgraded(Config(path=ours), "2") is not None
    assert backup.backup_if_upgraded(Config(path=ours), "4") is not None


def test_another_disk_with_the_same_path_is_still_backed_up(tmp_path):
    """两个同名的移动硬盘轮流接：配置里的目录一样，第二个上次是由旧版本打开的。"""
    config = make_config(tmp_path)
    many_boards(config)
    assert backup.backup_if_upgraded(config, "2") is not None
    shutil.rmtree(config.data_dir)
    (config.data_dir / "boards").mkdir(parents=True)
    (config.data_dir / "boards" / "other.wbz").write_bytes(b"other")
    (config.data_dir / ".last-version").write_text("1\n")
    assert backup.backup_if_upgraded(Config(path=config.path), "2") is not None


# ------------------------------------------------------------------ 个别文件读不出来


def break_the_last_backup(config: Config) -> None:
    """上一份备份坏了：里面的 boards、docs 读不出来（用 root 跑测试时去掉权限没有用）。"""
    last = config.data_dir / "backups" / "upgrade" / "20250101-000000.000000001_0.9_to_1.0"
    last.mkdir(parents=True)
    for name in ("boards", "docs"):
        (last / name).write_bytes(b"damaged")


def test_a_damaged_earlier_backup_does_not_count_as_unreadable_boards(tmp_path):
    config = make_config(tmp_path)
    many_boards(config, 3)
    break_the_last_backup(config)
    told = []
    made = backup.backup_if_upgraded(config, "2", tell=told.append)
    assert len(list((made / "boards").iterdir())) == 3
    assert told == []


def test_a_damaged_earlier_backup_does_not_stop_the_conversion(tmp_path):
    config = make_config(tmp_path)
    many_boards(config, 3)
    (config.data_dir / "index.json").write_text("{}")
    break_the_last_backup(config)
    assert len(list((backup.backup_if_upgraded(config, "2") / "boards").iterdir())) == 3


def test_an_error_while_cleaning_up_does_not_undo_the_backup(tmp_path, monkeypatch, caplog):
    config = make_config(tmp_path)
    many_boards(config, 3)

    def denied(folder):
        raise PermissionError(13, "Permission denied", str(folder))

    monkeypatch.setattr(backup, "_last_with_originals", denied)
    told = []
    assert backup.backup_if_upgraded(config, "2", tell=told.append) == upgrades(config)[0]
    assert told == []
    assert Config(path=config.path).last_version == "2"
    assert "Permission denied" in caplog.text


@pytest.mark.parametrize("convert", [False, True], ids=["升级", "1.0.x 转换格式"])
def test_a_pipe_among_the_boards_does_not_keep_the_app_waiting(tmp_path, monkeypatch, caplog, convert):
    """打开管道读会一直等到有人往里写：跳过它，说一声。"""
    config = make_config(tmp_path)
    many_boards(config, 3)
    without_clone(monkeypatch)
    pipe = config.data_dir / "boards" / "pipe.wbz"
    os.mkfifo(pipe)
    if convert:
        (config.data_dir / "index.json").write_text("{}")
    made, told = [], []
    thread = threading.Thread(target=lambda: made.append(backup.backup_if_upgraded(config, "2", told.append)))
    thread.start()
    thread.join(10)
    waited = thread.is_alive()
    if waited:
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))  # 让它读完，测试才能结束
        thread.join(10)
    assert not waited, "备份一直等着读管道"
    assert sorted(path.name for path in (made[0] / "boards").iterdir()) == ["b0.wbz", "b1.wbz", "b2.wbz"]
    assert told == ["有 1 个文件没有备份"]
    assert "pipe.wbz" in caplog.text


def cannot_write(monkeypatch, name: str) -> None:
    """备份里的 ``name`` 写不进去（磁盘有坏块）；读原来的文件没有问题。"""

    def opening(path, mode="r", *args, **kwargs):
        if "w" in mode and backup.PARTIAL in str(path) and Path(path).name == name:
            raise OSError(5, "Input/output error", str(path))
        return open(path, mode, *args, **kwargs)

    without_links(monkeypatch)
    monkeypatch.setattr(backup, "open", opening, raising=False)


def test_a_backup_that_cannot_be_written_does_not_blame_a_good_board(tmp_path, monkeypatch, caplog):
    config = make_config(tmp_path)
    many_boards(config, 3)
    (config.data_dir / "index.json").write_text("{}")
    cannot_write(monkeypatch, "b1.wbz")
    with pytest.raises(backup.BackupError) as raised:
        backup.backup_if_upgraded(config, "2")
    assert str(raised.value) == "升级前无法备份白板\n请检查存储目录所在的磁盘后重新打开"
    assert upgrades(config) == []
    assert "备份写不进去" in caplog.text and "读不出来" not in caplog.text


@pytest.mark.parametrize("lost", ["全部", "大部分"])
@pytest.mark.parametrize("links", [True, False], ids=["有硬链接", "没有硬链接"])
def test_backups_without_readable_originals_do_not_push_out_the_good_one(tmp_path, monkeypatch, lost, links):
    config = make_config(tmp_path)
    library_with_a_big_original(config, 1000)
    (config.data_dir / "docs" / "other.pdf").write_bytes(b"other")
    without_links(monkeypatch) if not links else without_clone(monkeypatch)
    clock = Clock(monkeypatch)
    first = backup.backup_if_upgraded(config, "0")
    good = originals(first)
    for name in ["abc.pdf", "other.pdf"][: 2 if lost == "全部" else 1]:
        (config.data_dir / "docs" / name).unlink()
        (config.data_dir / "docs" / name).symlink_to("/没有/这个")
    for version in range(1, 80):
        clock.forward(days=1)
        told = []
        made = backup.backup_if_upgraded(config, str(version), tell=told.append)
    if lost == "全部":
        assert originals(made) is None
        assert told == ["因文件读写出错没有备份 PDF 原件"]
    else:
        assert told == ["有 1 份 PDF 原件没有备份"]
    assert len(good) == 2 and originals(first) == good


def test_one_unreadable_board_does_not_stop_the_others_from_being_backed_up(tmp_path, caplog):
    config = make_config(tmp_path)
    many_boards(config, 3)
    (config.data_dir / "boards" / "broken.wbz").symlink_to("/没有/这个")
    told = []
    made = backup.backup_if_upgraded(config, "2", tell=told.append)
    assert sorted(path.name for path in (made / "boards").iterdir()) == ["b0.wbz", "b1.wbz", "b2.wbz"]
    assert told == ["有 1 块白板没有备份"]
    assert json.loads((made / "missing.json").read_text("utf-8")) == ["boards/broken.wbz"]
    assert "broken.wbz" in caplog.text


def test_converting_needs_every_board_in_the_backup(tmp_path):
    config = make_config(tmp_path)
    many_boards(config, 3)
    (config.data_dir / "index.json").write_text("{}")
    broken = config.data_dir / "boards" / "broken.wbz"
    broken.symlink_to("/没有/这个")
    with pytest.raises(backup.BackupError) as raised:
        backup.backup_if_upgraded(config, "2")
    assert str(raised.value) == f"升级前无法备份以下文件\n{broken}\n修好或移走它后重新打开白板"
    assert upgrades(config) == []


# ------------------------------------------------------------------ 中断和磁盘满


def test_a_backup_killed_half_way_leaves_nothing_that_looks_complete(tmp_path):
    config = make_config(tmp_path)
    plain, doc = make_library(config)
    config.last_version = "1.0.0"
    config.save()
    script = tmp_path / "killed.py"
    script.write_text(
        textwrap.dedent(
            """
            import shutil, sys, time
            from pathlib import Path
            from whiteboard import backup
            from whiteboard.config import Config

            done = []
            real = backup._copy_file

            def slow(source, target, check):
                if done:
                    print("half", flush=True)
                    time.sleep(600)
                done.append(target)
                return real(source, target, check)

            backup._copy_file = slow
            backup._clone = lambda source, target: False  # APFS 上也走一个个复制的路
            backup.backup_if_upgraded(Config(path=Path(sys.argv[1])), "9.9.9")
            """
        ),
        "utf-8",
    )
    process = subprocess.Popen(
        [sys.executable, str(script), str(config.path)],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "packages" / "inksync")])},
    )
    try:
        assert process.stdout.readline().strip() == "half"
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait(10)
    root = config.data_dir / "backups" / "upgrade"
    assert upgrades(config) == [] and list(root.iterdir()), "要真的停在一半"

    # 下次启动补做一份完整的，半截的清掉
    config = Config(path=config.path)
    with running(config):
        pass
    assert len(list(root.iterdir())) == 1
    restored = make_config(tmp_path, "restored")
    shutil.copytree(upgrades(config)[0], restored.data_dir)
    opens_everything(restored, plain, doc)


def full_disk(monkeypatch, free: int = 0) -> None:
    usage = shutil.disk_usage("/")
    without_clone(monkeypatch)
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda path: usage._replace(free=free))


def test_a_full_disk_skips_the_backup_and_says_so(tmp_path, monkeypatch, caplog):
    config = make_config(tmp_path)
    make_library(config)
    config.last_version = "1.0.0"
    full_disk(monkeypatch)
    with caplog.at_level(logging.ERROR, logger="whiteboard.backup"):
        with running(config) as server:
            assert json.loads(get(server, "/api/boards"))["boards"]
            assert server.notices == ["因磁盘空间不足没有备份白板\n需要 27 MB 可用空间"]
    assert "备份" in caplog.text
    assert not list((config.data_dir / "backups" / "upgrade").iterdir())

    # 腾出空间之后的下一次启动补上
    monkeypatch.undo()
    with running(config) as server:
        assert server.notices == []
    assert len(upgrades(config)) == 1


def test_originals_that_do_not_fit_do_not_stop_the_boards_from_being_backed_up(tmp_path, monkeypatch, caplog):
    """放得下白板、放不下 PDF 原件：白板照样备份，备份里不留半套原件。"""
    config = make_config(tmp_path)
    library_with_a_big_original(config)
    (config.data_dir / "docs" / "aaa.pdf").write_bytes(b"small")

    without_links(monkeypatch)
    full_disk(monkeypatch, free=backup.RESERVE + 1_000_000)
    told = []
    with caplog.at_level(logging.ERROR, logger="whiteboard.backup"):
        made = backup.backup_if_upgraded(config, "1", tell=told.append)
    assert (made / "boards" / "abc.wbz").read_bytes() == b"board"
    assert originals(made) is None
    assert told == ["因磁盘空间不足没有备份 PDF 原件\n需要 219 MB 可用空间"]
    assert "原件" in caplog.text


@pytest.mark.parametrize("convert", [False, True], ids=["升级", "1.0.x 转换格式"])
def test_boards_are_backed_up_when_little_but_enough_space_is_left(tmp_path, monkeypatch, convert):
    config = make_config(tmp_path)
    many_boards(config)
    if convert:
        (config.data_dir / "index.json").write_text("{}")
    full_disk(monkeypatch, free=100_000_000)
    assert len(list((backup.backup_if_upgraded(config, "2") / "boards").iterdir())) == 20


def test_the_conversion_says_how_much_space_it_needs(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    many_boards(config)
    (config.data_dir / "index.json").write_text("{}")
    (config.data_dir / "boards" / "big.wbz").write_bytes(b"b" * 30_000_000)
    full_disk(monkeypatch, free=40_000_000)
    with pytest.raises(backup.BackupError) as raised:
        backup.backup_if_upgraded(config, "2")
    assert str(raised.value) == "升级前无法备份白板\n存储目录所在的磁盘需要 57 MB 可用空间"
    assert upgrades(config) == []


def test_originals_that_do_not_fit_leave_the_earlier_backup_complete(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    data = library_with_a_big_original(config)
    without_links(monkeypatch)
    first = backup.backup_if_upgraded(config, "1")
    (config.data_dir / "docs" / "new.pdf").write_bytes(data)
    full_disk(monkeypatch, free=backup.RESERVE + 1_000_000)
    second = backup.backup_if_upgraded(config, "2")
    assert originals(second) is None
    assert originals(first) == {"abc.pdf": data}


def test_an_old_backup_killed_while_being_deleted_does_not_look_complete(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    library_with_a_big_original(config, 10)
    monkeypatch.setattr(backup, "to_keep", lambda names, *shares: set(sorted(names)[-1:]))
    old = backup.backup_if_upgraded(config, "1")
    real = Path.unlink

    def killed(path, **kwargs):
        if old.name in str(path):
            real(path)
            raise KeyboardInterrupt  # 删了一个就被中断
        real(path, **kwargs)

    monkeypatch.setattr(Path, "unlink", killed)
    with pytest.raises(KeyboardInterrupt):
        backup.backup_if_upgraded(config, "2")
    assert old not in upgrades(config)
    assert all((made / "boards" / "abc.wbz").exists() for made in upgrades(config))

    monkeypatch.setattr(Path, "unlink", real)
    backup.backup_if_upgraded(config, "3")
    assert len(list((config.data_dir / "backups" / "upgrade").iterdir())) == 1  # 剩下的也清掉了


# ------------------------------------------------------------------ 启动时限


def test_the_backup_does_not_count_towards_the_startup_limit(tmp_path, monkeypatch):
    """备份花的时间比启动时限还长，照样启动成功。"""
    config = make_config(tmp_path)
    make_library(config)
    config.last_version = "1.0.0"
    real = backup._copy_file
    limit, slow = 3.0, [3.5]

    def copy(*args):
        time.sleep(slow.pop() if slow else 0)
        return real(*args)

    monkeypatch.setattr(backup, "_copy_file", copy)
    without_clone(monkeypatch)
    started = time.monotonic()
    with running(config, timeout=limit) as server:
        assert time.monotonic() - started > limit
        assert json.loads(get(server, "/api/boards"))["boards"]
    assert len(upgrades(config)) == 1


def test_stopping_does_not_wait_for_a_big_file(tmp_path, monkeypatch):
    """几 GB 的原件复制到一半关窗口：不等它复制完。"""
    config = make_config(tmp_path)
    data = library_with_a_big_original(config, 30_000_000)
    without_links(monkeypatch)

    def half_way() -> bool:
        written = [path.stat().st_size for path in (config.data_dir / "backups").rglob("*abc.pdf")]
        return any(0 < size < len(data) for size in written)

    with pytest.raises(backup.BackupCancelled):
        backup.backup_if_upgraded(config, "2", cancelled=half_way)
    assert upgrades(config) == [] and shared(config) == []


def test_stopping_during_the_backup_gives_up_quickly(tmp_path, monkeypatch):
    """备份途中关掉窗口：做完手上这个文件就停，不留半截的。"""
    config = make_config(tmp_path)
    library_with_a_big_original(config, 10)
    for i in range(50):
        (config.data_dir / "boards" / f"b{i}.wbz").write_bytes(b"x")
    server = ServerThread(config, advertise=False, bonjour=False)
    copied = []
    real = backup._copy_file

    def copy(source, target, check):
        copied.append(target)
        if len(copied) == 2:
            stopper = threading.Thread(target=server.stop, kwargs={"timeout": 0})  # 用户在这时关了窗口
            stopper.start()
            stopper.join()
        return real(source, target, check)

    monkeypatch.setattr(backup, "_copy_file", copy)
    without_clone(monkeypatch)
    with pytest.raises(backup.BackupCancelled):
        server.start()
    assert len(copied) == 2
    assert not list((config.data_dir / "backups" / "upgrade").iterdir())
    assert Config(path=config.path).last_version == ""
