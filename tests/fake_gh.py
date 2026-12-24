"""假的 ``gh``：只会反馈用到的 ``gh api --include`` 和 ``gh auth login --web``，请求发给 fake_github.py。

打印的内容和退出码照着真的 gh 2.89.0 写；``test_ghsend.py`` 里同一批用例也拿真的 gh 跑一遍，防止两边走样。
环境变量：``FAKE_GITHUB`` 是假 GitHub 的地址，``FAKE_GH_TOKEN`` 是存令牌的文件。
"""

import http.client
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

HOST = urlsplit(os.environ["FAKE_GITHUB"])
TOKEN = Path(os.environ["FAKE_GH_TOKEN"])


def call(method, path, body=None):
    headers = {"Authorization": f"token {TOKEN.read_text()}"} if TOKEN.exists() else {}
    conn = http.client.HTTPConnection(HOST.hostname, HOST.port)
    conn.request(method, path, body, headers)
    response = conn.getresponse()
    return response, response.read()


def api(args):
    method = args[args.index("-X") + 1]
    path = next(item for item in args if item.startswith("repos/"))
    if not TOKEN.exists():
        print("To get started with GitHub CLI, please run:  gh auth login", file=sys.stderr)
        return 4
    body = sys.stdin.buffer.read() if "--input" in args else None
    try:
        response, content = call(method, f"/{path}", body)
    except (OSError, http.client.HTTPException) as exc:
        print(f'{method} "http://api.github.com/{path}": {exc}', file=sys.stderr)
        return 1
    head = "".join(f"{key}: {value}\r\n" for key, value in response.getheaders())
    sys.stdout.write(f"HTTP/2.0 {response.status} {response.reason}\n{head}\r\n")
    sys.stdout.flush()
    sys.stdout.buffer.write(content)
    if response.status >= 300:
        print(f"gh: {json.loads(content)['message']} (HTTP {response.status})", file=sys.stderr)
        return 1
    return 0


def login():
    def ask(path):
        return json.loads(call("POST", path, b"")[1])

    try:
        code = ask("/login/device/code")
        print(f"\n! First copy your one-time code: {code['user_code']}", file=sys.stderr)
        print("Open this URL to continue in your web browser: https://github.com/login/device", file=sys.stderr)
        sys.stderr.flush()
        while "access_token" not in (answer := ask("/login/oauth/access_token")):
            if answer["error"] != "authorization_pending":
                print(f"failed to authenticate via web browser: {answer['error']}", file=sys.stderr)
                return 1
            time.sleep(0.02)
    except (OSError, http.client.HTTPException) as exc:
        print(f"failed to authenticate via web browser: {exc}", file=sys.stderr)
        return 1
    TOKEN.write_text(answer["access_token"])
    print("✓ Authentication complete.\n✓ Logged in as tester", file=sys.stderr)
    return 0


args = sys.argv[1:]
sys.exit(api(args) if args[0] == "api" else login())
