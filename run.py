#!/usr/bin/env python3
"""白板启动入口。

python run.py                # 打开 Mac 窗口（pywebview）并启动局域网服务
python run.py --headless     # 只跑服务端，用浏览器访问
python run.py --port 9000 --data-dir ~/Documents/白板
"""

from __future__ import annotations

import sys

if __name__ == "__main__" and "--pdf-worker" in sys.argv[1:2]:
    # 应用自己开的子进程，专门读 PDF（whiteboard/docworker.py）：不加载应用的其余部分，不会返回
    from whiteboard import docworker

    docworker.main()

import argparse

from whiteboard import __version__, resources
from whiteboard.config import Config


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="局域网共享白板")
    parser.add_argument("--port", type=int, help="监听端口（默认 8848，占用时自动顺延）")
    parser.add_argument("--data-dir", help="白板存储目录")
    parser.add_argument("--headless", action="store_true", help="不开窗口，只跑服务端")
    parser.add_argument("--mdns", action="store_true", help="强制广播 mDNS 服务（macOS 默认交给系统）")
    parser.add_argument("--no-mdns", action="store_true", help="不广播 mDNS 服务")
    parser.add_argument(
        "--no-bonjour",
        action="store_true",
        help="不注册 iPad 外壳用的 _whiteboard._tcp 服务（macOS 默认注册）",
    )
    parser.add_argument("--debug", action="store_true", help="打开调试日志与开发者工具")
    parser.add_argument(
        "--check-updater",
        action="store_true",
        help="打印更新器（Sparkle）的加载结果和配置后退出，打包后的冒烟测试用",
    )
    parser.add_argument(
        "--check-window",
        metavar="DIR",
        help="打开窗口，核对 Mac 应用里该有的都在，结果和截图写进这个目录后退出，打包后的冒烟测试用",
    )
    parser.add_argument("--version", action="version", version=f"白板 {__version__}")

    # macOS 双击 .app 时系统会塞进来 -psn_0_xxx 之类的参数，别让 argparse 报错
    raw = list(sys.argv[1:] if argv is None else argv)
    raw = [item for item in raw if not item.startswith("-psn_")]
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        print(f"忽略无法识别的参数：{' '.join(unknown)}", file=sys.stderr)

    log_file = resources.setup_logging(args.debug)
    if log_file:
        print(f"日志写在 {log_file}")

    config = Config()
    if args.check_updater:
        import json

        from whiteboard import sparkle

        result = sparkle.self_check(config)
        print(json.dumps(result, ensure_ascii=False))
        # 能自动更新的构建就要能装界面补丁：公钥、验签名的库没有打进去时在 CI 里就失败
        broken = result["updater"] == "sparkle" and result["patches"]
        if broken:
            print(f"无法核对界面补丁的签名：{broken}", file=sys.stderr)
        return 1 if broken else 0

    # 命令行参数只管这一次运行，不写进配置文件：想长期换目录就在界面上选
    config.set_runtime(port=args.port or None, data_dir=args.data_dir or None)

    from whiteboard.netinfo import mdns_default

    advertise = mdns_default()
    if args.mdns:
        advertise = True
    if args.no_mdns:
        advertise = False

    bonjour = False if args.no_bonjour else None

    if args.headless:
        from whiteboard import startup
        from whiteboard.netinfo import candidate_urls
        from whiteboard.runner import ServerThread

        server = ServerThread(config, advertise=advertise, bonjour=bonjour)
        server.begin()
        try:
            if not server.ready_within(1.0) and server.backing_up_after(1.0):
                print("换了版本，正在备份白板…", flush=True)
            server.start()
        except KeyboardInterrupt:
            print("\n正在停止…")
            server.stop()
            return 130
        except Exception as exc:  # noqa: BLE001 - 不管什么原因，都说清楚
            print("白板无法启动\n" + startup.explain("run.main", exc), file=sys.stderr)
            return 1
        for notice in server.notices:
            print(notice, file=sys.stderr)
        print("白板服务已启动：")
        for url in candidate_urls(server.port):
            print(f"  {url}")
        print(f"  描述文件：{candidate_urls(server.port)[0]}profile.mobileconfig")
        print(f"  iPad 外壳安装页：{candidate_urls(server.port)[0]}ipad")
        print("按 Ctrl+C 退出。")
        try:
            import time

            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n正在保存白板…")
        finally:
            server.try_save("run.main：退出之前")
            server.stop()
        return 0

    try:
        from whiteboard.app import run as run_app
    except ImportError as exc:
        print(f"缺少 pywebview（{exc}）。可以先用 python run.py --headless 跑服务端。", file=sys.stderr)
        return 1
    from pathlib import Path

    check = Path(args.check_window).resolve() if args.check_window else None
    run_app(config, debug=args.debug, advertise=advertise, bonjour=bonjour, check=check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
