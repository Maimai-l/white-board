"""界面包的签名（docs/backlog/045-web-hotfix.md）。

用的是给 Sparkle 更新签名的那把钥匙，格式也一样：``manifest.sig`` 是对 ``manifest.json`` 原字节的 Ed25519 签名，写成
base64。私钥只在 CI 的 secret 里，这里只有公钥。没有公钥的构建（别人自己打的）不认任何界面包。
"""

from __future__ import annotations

import base64
from typing import Optional

from . import resources
from .webbundle import BundleError


def _key() -> bytes:
    path = resources.update_key()
    try:
        return base64.b64decode(path.read_text("ascii").strip(), validate=True)
    except (OSError, ValueError) as exc:
        raise BundleError(f"没有可用的公钥：{exc}") from exc


def verify(manifest: bytes, signature: Optional[bytes]) -> None:
    """不是我们签的就抛 :class:`BundleError`。"""
    if signature is None:
        raise BundleError("没有签名")
    key = _key()
    # 要几十毫秒，平时没有界面包，不拖慢启动
    from nacl.exceptions import CryptoError
    from nacl.signing import VerifyKey

    try:
        VerifyKey(key).verify(manifest, base64.b64decode(signature.strip(), validate=True))
    except (CryptoError, ValueError, TypeError) as exc:
        raise BundleError(f"签名不对：{exc}") from exc


def problem() -> str:
    """这个构建为什么验不了签名；能验就是空串。"""
    try:
        from nacl.signing import VerifyKey

        VerifyKey(_key())
    except Exception as exc:  # noqa: BLE001 - 库没打进来、公钥坏了，都是用不了
        return f"{type(exc).__name__}: {exc}"
    return ""
