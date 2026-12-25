"""最近的日志（whiteboard/recentlog.py）里按请求测不方便的几样；其余在 test_feedback.py。"""

from __future__ import annotations

import logging
import logging.handlers

import pytest

from whiteboard import recentlog, resources


@pytest.mark.parametrize(
    "secret",
    [
        *(f"gh{kind}_" + "a1B2" * 9 for kind in "opusr"),
        "github_pat_" + "11AA_bb22" * 8,
        "Authorization: Bearer abc.def",
        "'authorization': 'Basic dXNlcjpwYXNz'",
        "https://user:hunter2@github.com/a/b",
    ],
)
def test_secrets_are_taken_out(secret):
    out = recentlog.redact(f"前面 {secret} 后面")
    assert out.startswith("前面 ") and out.endswith(" 后面") and "<令牌>" in out
    assert not any(part in out for part in ("a1B2a1B2", "11AA_bb22", "abc.def", "dXNlcjpwYXNz", "hunter2"))


@pytest.mark.parametrize("plain", ["ghost_writer 正常", "http://192.0.2.1:8848/?a=b@c", "笔迹 ghp_ 开头", "x@y.z"])
def test_ordinary_text_is_left_alone(plain):
    assert recentlog.redact(plain) == plain


def test_names_of_pictures_are_cut_short():
    """看过日志的设备不能凭图片的名字把图取走：名字就是钥匙（docs/protocol.zh-CN.md）。"""
    name = "0123456789abcdef" * 2 + "01234567"
    out = recentlog.redact(f"图片 {name} 不在，docs/picture-{name}.png")
    assert name not in out and out == "图片 01234567… 不在，docs/picture-01234567….png"


def test_rotated_files_are_joined_in_order(tmp_path):
    root = logging.getLogger()
    handler = logging.handlers.RotatingFileHandler(tmp_path / "w.log", maxBytes=1200, backupCount=2, encoding="utf-8")
    handler.setFormatter(resources.log_formatter())
    before = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        for n in range(60):
            logging.getLogger("whiteboard.test").info("第 %03d 行", n)
        kept = [line.split("第 ")[1][:3] for line in recentlog.recent().splitlines()]
    finally:
        root.removeHandler(handler)
        root.setLevel(before)
        handler.close()
    assert (tmp_path / "w.log.2").exists()
    assert len(kept) > 24 and kept == [f"{n:03}" for n in range(60 - len(kept), 60)]


def test_another_apps_log_is_never_read(tmp_path, monkeypatch):
    """从源码运行时自己没有日志文件：系统日志目录里那份是装着的另一个白板写的。"""
    path = tmp_path / "Whiteboard.log"
    path.write_text("2099-01-01 00:00:00 INFO    whiteboard: 别人的\n", "utf-8")
    monkeypatch.setattr(resources, "log_path", lambda: path)
    assert recentlog.recent(until=4070908801.0, seconds=1e6) == ""
