"""做一份界面包给测试用：现在的界面加上几处改动（格式见 whiteboard/webbundle.py 和 docs/backlog/045-web-hotfix.md）。

用的是发补丁的工具（tools/web_patch.py），钥匙每次跑测试现做。要应用认它，测试得用上 ``web_key``（tests/conftest.py）。
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Callable, Dict, Optional, Union

from nacl.signing import SigningKey

from tools import web_patch
from whiteboard import __version__

ROOT = Path(__file__).resolve().parents[1]
INDEX = "whiteboard/web/index.html"
APP = "whiteboard/web/static/js/app.js"
PAD = "packages/inksync/inksync/web/pad.js"
NET = "packages/inksync/inksync/web/net.js"

KEY = SigningKey.generate()

Edit = Union[bytes, Callable[[str], str]]


def swap(old: str, new: str) -> Callable[[str], str]:
    """把文件里的 ``old`` 换成 ``new``；没有这一段就是测试写错了。"""

    def edit(text: str) -> str:
        assert old in text, old
        return text.replace(old, new, 1)

    return edit


def titled(title: str) -> Dict[str, Edit]:
    """页面标题换成 ``title``：看标题就知道现在是哪一份。"""
    return {INDEX: swap("<title>白板</title>", f"<title>{title}</title>")}


def edited(edits: Optional[Dict[str, Edit]] = None, extra: Optional[Dict[str, bytes]] = None) -> Dict[str, bytes]:
    files = web_patch.collect()
    for name, edit in (edits or {}).items():
        files[name] = edit if isinstance(edit, bytes) else edit(files[name].decode("utf-8")).encode("utf-8")
    return {**files, **(extra or {})}


def make(
    folder: Path,
    patch: int = 1,
    edits: Optional[Dict[str, Edit]] = None,
    app: str = __version__,
    extra: Optional[Dict[str, bytes]] = None,
    key: SigningKey = KEY,
) -> Path:
    """在 ``folder`` 里摆好第 ``patch`` 个补丁。``edits`` 是改哪些文件，``extra`` 是清单里也写上的新文件。"""
    files = edited(edits, extra)
    manifest = web_patch.manifest_of(files, app, patch)
    files.update({"manifest.json": manifest, "manifest.sig": web_patch.sign(manifest, key)})
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return folder


def sign(folder: Path, key: SigningKey = KEY) -> None:
    """清单改过以后重新签好：看的是别的检查，不是签名。"""
    (folder / "manifest.sig").write_bytes(web_patch.sign((folder / "manifest.json").read_bytes(), key))


def zipped(folder: Path) -> Path:
    path = folder.with_suffix(".zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                archive.write(item, item.relative_to(folder).as_posix())
    return path


def install(server, source: Path) -> int:
    """在跑着的服务端上装。"""
    from whiteboard.server import WEB_KEY

    return server.run_coroutine(server.app[WEB_KEY].install(source)).result(60)
