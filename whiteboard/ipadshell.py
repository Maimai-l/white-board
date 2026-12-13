"""iPad 外壳的分发：安装页、版本信息、IPA 下载（docs/ipad-shell.md 第 8 节）。

外壳是一个装着 WKWebView 的原生应用，通过 TrollStore 安装未签名的 IPA。每个版本
的 Mac 应用都自带同版本的 IPA（CI 构建时放进资源目录），iPad 从这台 Mac 上安装和
更新，不需要连外网。

这里的三个接口和 ``/profile.mobileconfig`` 一样不需要任何权限：iPad 在安装外壳
之前什么权限都没有，而这几样东西本来就是给它的。
"""

from __future__ import annotations

import html
import logging
import plistlib
import zipfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import __version__, resources

log = logging.getLogger(__name__)

# 网页认得的接口版本范围，必须与 inksync 前端 input.js（packages/inksync/inksync/web）的 SHELL_BRIDGE 一致
# （tests/test_ipadshell.py 会核对）。外壳据此判断自己要不要提示更新。
BRIDGE = (1, 1)

URL_SCHEME = "whiteboard-shell"
IPA_NAME = "Whiteboard.ipa"
# TrollStore 1.3 起提供的 URL 安装接口，需要在 TrollStore 的设置里打开 URL Scheme
TROLLSTORE_INSTALL = "apple-magnifier://install?url="


def ipa_path() -> Optional[Path]:
    """Mac 应用自带的 IPA；从源码运行时没有。"""
    path = resources.resource_root() / "ipad" / IPA_NAME
    return path if path.is_file() else None


_ipa_cache: Dict[Tuple[str, float], Dict[str, str]] = {}


def ipa_info(path: Path) -> Dict[str, str]:
    """附带的外壳自己的构建号（``build``，CFBundleVersion）和源码指纹（``rev``，CI 写入的
    ``ipad/`` 目录的 git tree，见 docs/ipad-shell.md 8.3 节）。读不出来时返回空字典。

    alpha 的版本号都是同一个数字版本（1.3.0），外壳只比版本号就永远不会提示更新；
    有了指纹，外壳的源码变了才提示，只改了网页的 alpha 不打扰。
    """
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError as exc:
        log.warning("ipadshell.ipa_info 读不了外壳 %s：%s", path, exc)
        return {}
    if key in _ipa_cache:
        return _ipa_cache[key]
    found: Dict[str, str] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            name = next(
                (n for n in archive.namelist() if n.startswith("Payload/") and n.endswith(".app/Info.plist")), None
            )
            if name is None:
                raise ValueError("IPA 里没有 Payload/*.app/Info.plist")
            plist = plistlib.loads(archive.read(name))
        for field, plist_key in (("build", "CFBundleVersion"), ("rev", "WBShellRevision")):
            value = plist.get(plist_key)
            if isinstance(value, str) and value:
                found[field] = value
    except (OSError, ValueError, zipfile.BadZipFile, plistlib.InvalidFileException) as exc:
        log.warning("ipadshell.ipa_info 读不了外壳 %s 的版本信息：%s", path, exc)
    _ipa_cache[key] = found
    return found


def version_info() -> Dict[str, Any]:
    path = ipa_path()
    info: Dict[str, Any] = {"version": __version__, "ipa": path is not None, "bridge": list(BRIDGE)}
    if path is not None:
        info.update(ipa_info(path))
    return info


# 最后一个只会比版本号的外壳（2026-11-22 dev 8bb640b 的构建）。它和更早的外壳在 alpha 之间永远不提示
# 更新：版本号都是 1.3.0。比它新的外壳会比源码指纹（docs/ipad-shell.md 8.3 节）。
LEGACY_LAST_BUILD = "20261122.093530"

_logged: set = set()


def _build_key(build: str) -> Tuple[int, ...]:
    """构建号 ``YYYYMMDD.HHMMSS`` 按数字逐段比；本地编译的 ``1`` 之类也能比。"""
    return tuple(int("".join(ch for ch in part if ch.isdigit()) or 0) for part in build.split("."))


def shell_identity(user_agent: str, query: Dict[str, str]) -> Tuple[Optional[str], Optional[str]]:
    """来问的外壳自己的构建号和源码指纹。新外壳在查询参数里带上两者；旧外壳只有系统默认的
    User-Agent ``Whiteboard/<构建号> CFNetwork/… Darwin/…``，没有指纹。"""
    build = query.get("build") or None
    rev = query.get("rev") or None
    if build is None and user_agent.startswith("Whiteboard/"):
        build = user_agent.split(" ", 1)[0].split("/", 1)[1] or None
    return build, rev


def answer_shell(user_agent: str, query: Dict[str, str]) -> Dict[str, Any]:
    """``GET /ipad/version`` 的回复。要不要更新由 Mac 定：Mac 跟着 Sparkle 自动更新，规则改了
    不用先重装外壳。

    - 新外壳（带 ``build`` 和 ``rev``）：回复里的 ``update`` 就是结论。
    - 只会比版本号的旧外壳（构建号不晚于 ``LEGACY_LAST_BUILD``）：它只认 ``version`` 比自己新，
      于是把 ``version`` 写成「版本号.附带外壳的构建号」，例如 ``1.3.0.20261213.143131``。
    - 会比指纹、但还不带参数的外壳：原样回复，它自己比。
    """
    info = version_info()
    bundled_build, bundled_rev = info.get("build"), info.get("rev")
    build, rev = shell_identity(user_agent, query)
    if not info["ipa"] or not bundled_build or build is None:
        return info
    newer = _build_key(bundled_build) > _build_key(build)
    if rev is not None:
        update = bool(newer and bundled_rev and bundled_rev != rev)
        info["update"] = update
        how = "新外壳"
    elif _build_key(build) <= _build_key(LEGACY_LAST_BUILD):
        update = newer
        if update:
            info["version"] = f"{info['version']}.{bundled_build}"
        how = "只比版本号的旧外壳"
    else:
        update = None
        how = "自己比指纹的外壳"
    key = (build, rev, bundled_build, update)
    if key not in _logged:
        _logged.add(key)
        log.info(
            "ipadshell.answer_shell：%s %s（指纹 %s），Mac 带的是 %s（指纹 %s）：%s",
            how,
            build,
            rev or "未知",
            bundled_build,
            bundled_rev or "未知",
            {True: "提示更新", False: "已是最新", None: "由外壳自己比"}[update],
        )
    return info


def base_url(host: str, port: int) -> str:
    return f"http://{host}:{port}"


def install_url(host: str, port: int) -> str:
    return TROLLSTORE_INSTALL + f"{base_url(host, port)}/ipad/{IPA_NAME}"


def connect_url(host: str, port: int) -> str:
    return f"{URL_SCHEME}://connect?host={host}&port={port}"


def install_page(host: str, port: int, releases: str) -> str:
    """``GET /ipad``：两个按钮，「安装白板外壳」和「打开外壳」。

    全程不需要输入文字：安装交给 TrollStore，「打开外壳」把这台 Mac 的地址直接交给
    外壳，路由器屏蔽 Bonjour 时就靠它。
    """
    esc = lambda text: html.escape(str(text), quote=True)  # noqa: E731
    if ipa_path() is not None:
        install = (
            f'<a class="button primary" href="{esc(install_url(host, port))}">安装白板外壳</a>'
            '<p class="note">由 TrollStore 安装</p>'
            '<p class="note">没有反应时先在 TrollStore 设置中打开 URL Scheme</p>'
        )
    else:
        install = (
            '<p class="note">这个版本没有附带外壳</p>'
            f'<p class="note"><a href="{esc(releases)}">从 GitHub Release 下载</a></p>'
        )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>白板外壳</title>
<style>
  :root {{ --bg: #f2f2f7; --card: #fff; --text: #1c1c1e; --muted: #6e6e73; --primary: #0a66ff; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --bg: #1c1c1e; --card: #2c2c2e; --text: #f2f2f7; --muted: #aeaeb2; --primary: #409cff; }}
  }}
  body {{ margin: 0; background: var(--bg); color: var(--text);
         font: 17px/1.5 -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; }}
  main {{ max-width: 520px; margin: 0 auto; padding: 48px 16px; }}
  h1 {{ font-size: 28px; margin: 0 0 8px; }}
  section {{ background: var(--card); border-radius: 14px; padding: 20px; margin-top: 20px; }}
  .button {{ display: block; text-align: center; padding: 14px; border-radius: 12px;
            text-decoration: none; font-weight: 600; color: var(--primary);
            border: 1px solid var(--primary); }}
  .button.primary {{ background: var(--primary); color: #fff; }}
  .note {{ color: var(--muted); font-size: 15px; margin: 10px 0 0; word-break: break-all; }}
  .note a {{ color: var(--primary); }}
</style>
</head>
<body>
<main>
  <h1>白板外壳</h1>
  <p class="note">版本 {esc(__version__)} · {esc(host)}:{esc(port)}</p>
  <section>{install}</section>
  <section>
    <a class="button" href="{esc(connect_url(host, port))}">打开外壳</a>
    <p class="note">已经装好外壳时点这里</p>
    <p class="note">外壳会记住这台 Mac 并直接进入白板</p>
  </section>
</main>
</body>
</html>
"""
