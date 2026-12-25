#!/usr/bin/env python3
"""把现在的界面做成一个补丁：签好名的界面包，和应用每分钟来看的 web-patch.json（docs/backlog/045-web-hotfix.md）。

    SPARKLE_ED_PRIVATE_KEY=… python tools/web_patch.py --app 1.3.6 --patch 3 --out dist/web-patch

写出 ``web-1.3.6-p3-<SHA-256 的前 8 位>.zip`` 和 ``web-patch.json``，都传成 v1.3.6 那个 Release 的附件，先传包、再换清单。
撤回也是这样：在好的那份代码上再跑一次，``--patch`` 加一。

私钥是给 Sparkle 更新签名的那一把，``generate_keys -x`` 导出的样子（32 字节的 base64），只从环境变量读，不打印。写出之前
核对它和仓库里的公钥是一对，再照应用那样把包核对一遍。
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from typing import Dict, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from nacl.signing import SigningKey  # noqa: E402

from whiteboard import resources, webbundle, webpatch, websign  # noqa: E402

KEY_ENV = "SPARKLE_ED_PRIVATE_KEY"
LAB = f"{webbundle.APP_WEB}static/lab/"  # 开发用的页面，正式包里也没有


def read_key(text: str) -> SigningKey:
    """Sparkle 导出的私钥。报错里不带内容。"""
    try:
        seed = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("私钥不是 base64") from None
    if len(seed) == 96:
        raise ValueError("这是 Sparkle 旧格式的私钥（96 字节），签不了：用新的 generate_keys -x 再导出一次")
    if len(seed) != 32:
        raise ValueError(f"私钥应该是 32 字节，这个是 {len(seed)} 字节")
    return SigningKey(seed)


def collect(root: Path = ROOT) -> Dict[str, bytes]:
    """界面的两个目录里现在的文件。"""
    files = {}
    for place in (webbundle.APP_WEB, webbundle.SDK_WEB):
        for path in sorted((root / place).rglob("*")):
            name = path.relative_to(root).as_posix()
            if path.is_file() and not path.name.startswith(".") and not name.startswith(LAB):
                files[name] = path.read_bytes()
    return files


def manifest_of(files: Dict[str, bytes], app: str, patch: int) -> bytes:
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    manifest = {"format": webbundle.FORMAT, "app": app, "patch": patch, "files": digests}
    return (json.dumps(manifest, indent=1) + "\n").encode("utf-8")


def sign(manifest: bytes, key: SigningKey) -> bytes:
    return base64.b64encode(key.sign(manifest).signature)


def pack(files: Dict[str, bytes], app: str, patch: int, key: SigningKey) -> bytes:
    """签好名的 zip。同样的文件每次做出来都一样。"""
    manifest = manifest_of(files, app, patch)
    whole = {webbundle.MANIFEST: manifest, webbundle.SIGNATURE: sign(manifest, key), **files}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in whole.items():
            archive.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def listing(archive: bytes, app: str, patch: int) -> Tuple[str, bytes]:
    """包的附件名，和写着它的 ``web-patch.json``。"""
    digest = hashlib.sha256(archive).hexdigest()
    name = f"web-{app}-p{patch}-{digest[:8]}.zip"
    entry = {
        "format": webpatch.FORMAT,
        "app": app,
        "patch": patch,
        "file": name,
        "sha256": digest,
        "size": len(archive),
    }
    return name, (json.dumps(entry, indent=1) + "\n").encode("utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="做一个界面补丁")
    parser.add_argument("--app", required=True, help="给哪个正式版，例如 1.3.6")
    parser.add_argument("--patch", required=True, type=int, help="第几个补丁，每次加一")
    parser.add_argument("--out", required=True, type=Path, help="写到哪个目录")
    args = parser.parse_args(argv)
    try:
        key = read_key(os.environ.get(KEY_ENV, ""))
        public = resources.update_key().read_text("ascii").strip()
        if base64.b64encode(bytes(key.verify_key)).decode("ascii") != public:
            raise ValueError(f"私钥和 {resources.update_key().name} 不是一对，签了应用也不认")
        archive = pack(collect(), args.app, args.patch, key)
        name, entry = listing(archive, args.app, args.patch)
        webpatch.Patch.parse(entry, args.app)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / name).write_bytes(archive)
        webbundle.check(args.out / name, args.app, websign.verify)
    except (OSError, ValueError, webpatch.Failed) as exc:
        print(f"没有做成补丁：{exc}", file=sys.stderr)
        return 1
    (args.out / webpatch.LIST).write_bytes(entry)
    print(f"{args.out / name}（{len(archive) / 1024:.0f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
