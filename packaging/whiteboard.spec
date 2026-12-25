# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 配置：把服务端、前端资源和 pywebview 一起打成 Whiteboard.app。"""

import os

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPECPATH)))
if not os.path.exists(os.path.join(ROOT, "whiteboard")):
    ROOT = os.path.dirname(os.path.abspath(SPECPATH))

VERSION = os.environ.get("WHITEBOARD_VERSION", "0.0.0")
# CFBundleShortVersionString / CFBundleVersion 只收数字和点：1.0.0-rc.1 写成 1.0.0。
# 完整的版本号（含后缀）在 whiteboard/__init__.py 里，界面和更新检查用的是那个。
import re as _re

MARKETING = _re.sub(r"[^0-9.].*$", "", VERSION) or "0.0.0"
# Sparkle 只比 CFBundleVersion：CI 写入构建时间（YYYYMMDD.HHMMSS），只会增长。
# alpha 构建的显示版本带着构建时间，Sparkle 的窗口里能看出是哪一次构建。
# 见 docs/design/ci-and-updates.zh-CN.md 第 3.2 节。
BUILD = os.environ.get("WHITEBOARD_BUILD") or MARKETING
CHANNEL = os.environ.get("WHITEBOARD_CHANNEL", "stable")
DISPLAY = VERSION if CHANNEL == "alpha" else MARKETING
# 两个都有才启用 Sparkle；没配公钥的构建继续用旧的更新流程（whiteboard/sparkle.py）
FEED_URL = os.environ.get("SPARKLE_FEED_URL", "")
PUBLIC_KEY = os.environ.get("SPARKLE_PUBLIC_ED_KEY", "")
SPARKLE_PLIST = {}
if FEED_URL and PUBLIC_KEY:
    SPARKLE_PLIST = {
        "SUFeedURL": FEED_URL,
        "SUPublicEDKey": PUBLIC_KEY,
        "SUEnableAutomaticChecks": True,
        # alpha 一天会出很多版：每小时查一次，自动下载，退出时装上
        "SUScheduledCheckInterval": 3600 if CHANNEL == "alpha" else 86400,
        "SUAutomaticallyUpdate": CHANNEL == "alpha",
        "SUAllowsAutomaticUpdates": True,
    }
else:
    print("[spec] 没有 SPARKLE_FEED_URL / SPARKLE_PUBLIC_ED_KEY，这个包不启用 Sparkle")
ICON = os.path.join(SPECPATH, "whiteboard.icns")

def _is_lab(dest):
    """打包目标路径是不是 whiteboard/web/static/lab/ 底下的文件。"""
    return dest.replace(os.sep, "/").startswith("whiteboard/web/static/lab/")


datas = [
    (os.path.join(ROOT, "whiteboard", "web"), "whiteboard/web"),
    # 手写板的前端文件随 inksync 分发（inksync.serve_sdk 从包里的 web/ 提供）
    (os.path.join(ROOT, "packages", "inksync", "inksync", "web"), "inksync/web"),
]
# 同版本的 iPad 外壳：CI 的 ipad 任务先构建好放在这里，安装页和 /ipad/Whiteboard.ipa
# 从资源目录里取（见 whiteboard/ipadshell.py）。本地打包没有它时照常打，安装页会
# 提示去 Release 下载。
IPA = os.path.join(ROOT, "packaging", "ipad", "Whiteboard.ipa")
if os.path.exists(IPA):
    datas.append((IPA, "whiteboard/ipad"))
else:
    print("[spec] 没有 packaging/ipad/Whiteboard.ipa，这个包不带 iPad 外壳")
# 核对界面补丁签名的公钥（whiteboard/websign.py），就是 Sparkle 用的那一把
UPDATE_KEY = os.path.join(ROOT, "packaging", "sparkle-public-key.txt")
if os.path.exists(UPDATE_KEY):
    datas.append((UPDATE_KEY, "whiteboard"))
binaries = []
# _cffi_backend 是 PyNaCl 的动态库自己导入的，PyInstaller 看不出来
hiddenimports = ["webview.platforms.cocoa", "_cffi_backend"]

# pywebview / zeroconf / aiohttp 都有运行时才用到的子模块和资源
# pypdfium2 带着一个动态库，PIL / pypdf 也有运行时才导入的子模块；segno（/api/qr）在函数里才导入；fontTools 的子集化按表名动态导入
for package in ("webview", "zeroconf", "aiohttp", "certifi", "pypdfium2", "pypdfium2_raw", "PIL", "pypdf", "segno", "fontTools", "nacl"):
    try:
        package_datas, package_binaries, package_hidden = collect_all(package)
    except Exception as exc:  # 少了某个可选依赖时照常打包，功能在运行时降级
        print(f"[spec] 跳过 {package}：{exc}")
        continue
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT, os.path.join(ROOT, "packages", "inksync")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    excludes=["tkinter", "pytest", "playwright"],
    noarchive=False,
)
# static/lab/ 是在真机上调手感用的开发页面（见 README「拖动」一节），不进正式包；
# 从源码运行时照常能打开。
a.datas = [entry for entry in a.datas if not _is_lab(entry[0])]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Whiteboard",
    console=False,
    debug=False,
    strip=False,
    upx=False,
)

collected = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Whiteboard",
)

app = BUNDLE(
    collected,
    name="Whiteboard.app",
    icon=ICON if os.path.exists(ICON) else None,
    bundle_identifier="local.whiteboard",
    version=MARKETING,
    info_plist={
        # 菜单栏上的应用名（关于、隐藏、退出后面接的也是它）；数据目录用的是 config.APP_NAME，不受影响
        "CFBundleName": "白板",
        # 应用的语言是简体中文：系统的关于窗口、存储面板、Sparkle 的更新窗口都跟着显示中文
        "CFBundleDevelopmentRegion": "zh-Hans",
        "CFBundleLocalizations": ["zh-Hans"],
        "CFBundleDisplayName": "白板",
        "CFBundleShortVersionString": DISPLAY,
        "CFBundleVersion": BUILD,
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        # macOS 15 起，访问局域网要有这段说明，否则 iPad 连不上
        "NSLocalNetworkUsageDescription": "与同一局域网内的 iPad 同步白板内容。",
        # _whiteboard._tcp 给 iPad 外壳自动发现这台 Mac 用（docs/ipad-shell.md 8.4 节）
        "NSBonjourServices": ["_http._tcp", "_whiteboard._tcp"],
        # 「打开方式」：.wbz 归本应用；PDF 和图片只作为备选（Alternate），不抢默认打开方式
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "白板文件",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["local.whiteboard.board"],
            },
            {
                "CFBundleTypeName": "PDF 文档",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["com.adobe.pdf"],
            },
            {
                "CFBundleTypeName": "图片",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": [
                    "public.png",
                    "public.jpeg",
                    "com.compuserve.gif",
                    "com.microsoft.bmp",
                    "org.webmproject.webp",
                    "public.tiff",
                ],
            },
        ],
        **SPARKLE_PLIST,
        "UTExportedTypeDeclarations": [
            {
                "UTTypeIdentifier": "local.whiteboard.board",
                "UTTypeDescription": "白板文件",
                "UTTypeConformsTo": ["public.data"],
                "UTTypeTagSpecification": {"public.filename-extension": ["wbz"]},
            },
        ],
    },
)
