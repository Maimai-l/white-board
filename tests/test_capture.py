"""截 Mac 窗口（whiteboard/capture.py）：截不到时是 None，日志里有原因。真的截出来的图在测试 Mac 上看。"""

from __future__ import annotations

import sys
import types

import pytest

from whiteboard import capture

PNG = b"\x89PNG\r\n\x1a\nok"


class View:
    """够用的 NSView：``web`` 是不是那个 WKWebView。"""

    def __init__(self, *children, web=False, answer=None):
        self.children, self.web, self.answer = children, web, answer

    def isKindOfClass_(self, _kind):
        return self.web

    def subviews(self):
        return self.children

    def takeSnapshotWithConfiguration_completionHandler_(self, _config, done):
        if self.answer is not None:
            done(*self.answer)


class Image:
    def TIFFRepresentation(self):
        return b"tiff"


class Bitmap:
    @staticmethod
    def imageRepWithData_(data):
        assert data == b"tiff"
        return Bitmap()

    def representationUsingType_properties_(self, kind, _properties):
        assert kind == "png"
        return PNG


@pytest.fixture
def show(monkeypatch):
    """在假的 Mac 上开一个窗口，里面是 ``content``。"""
    names = {"NSBitmapImageRep": Bitmap, "NSBitmapImageFileTypePNG": "png"}
    monkeypatch.setitem(sys.modules, "AppKit", types.SimpleNamespace(**names))
    monkeypatch.setitem(sys.modules, "WebKit", types.SimpleNamespace(WKWebView=object))
    helper = types.SimpleNamespace(callAfter=lambda run: run())
    monkeypatch.setitem(sys.modules, "PyObjCTools", types.SimpleNamespace(AppHelper=helper))
    monkeypatch.setattr(capture.sys, "platform", "darwin")
    monkeypatch.setattr(capture, "WAIT", 0.05)

    def show(content):
        native = types.SimpleNamespace(contentView=lambda: content)
        monkeypatch.setattr(capture, "window", types.SimpleNamespace(native=native))

    return show


def test_the_page_inside_the_window(show):
    show(View(View(), View(View(web=True, answer=(Image(), None)))))
    assert capture.window_png() == PNG


@pytest.mark.parametrize(
    "content, why",
    [
        (View(View()), "窗口里没有网页"),
        (View(web=True, answer=(None, "WKErrorDomain 1")), "WKErrorDomain 1"),
        (View(web=True), "没有截到"),  # 一直不回话
        (None, "窗口里没有网页"),
    ],
)
def test_no_picture_is_not_an_error(show, caplog, content, why):
    show(content)
    assert capture.window_png() is None
    assert why in caplog.text


def test_without_a_window(monkeypatch):
    """只跑服务端，或者不是 Mac。"""
    monkeypatch.setattr(capture.sys, "platform", "darwin")
    assert capture.window is None and capture.window_png() is None
