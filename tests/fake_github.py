"""假的 GitHub，加上连到它的 ``gh``：反馈的测试都发到这里，不碰真的仓库。

    with FakeGitHub(tmp_path) as github:
        monkeypatch.setenv(ghsend.GH_ENV, github.gh)     # 应用从这时起用假的 gh
        ...
        github.folders()     # 分支上现在有哪些反馈：{文件夹: {文件名: 内容}}
        github.comments      # PR 上的评论

可以改的：``online`` 断网，``logged_in`` 登录失效（``approve_login()`` 是用户在网页上点了同意），``failing`` 让某一步出错，
``lost_replies`` 让某一步做完却收不到回应，``held`` 让某一步停在那里。
"""

import base64
import hashlib
import json
import os
import re
import shlex
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BRANCH = "whiteboard-feedback"
CODE = "WXYZ-1234"
# 拼出来的，免得扫描密钥的工具把它当真
TOKEN = "gho_" + "FakeFeedbackToken0123456789abcdefghij"[:36]

# 每一步的名字 → 方法、路径的结尾
STEPS = {
    "look": ("GET", r"/contents/(?P<path>.+)"),
    "blob": ("POST", r"/git/blobs"),
    "ref": ("GET", r"/git/ref/heads/(?P<branch>.+)"),
    "commit": ("GET", r"/git/commits/(?P<sha>\w+)"),
    "tree": ("POST", r"/git/trees"),
    "new-commit": ("POST", r"/git/commits"),
    "move": ("PATCH", r"/git/refs/heads/(?P<branch>.+)"),
    "comments": ("GET", r"/issues/1/comments"),
    "comment": ("POST", r"/issues/1/comments"),
}


class FakeGitHub:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.online = True
        self.access = True  # 登录的账号看得到仓库
        self.failing = {}  # 哪一步 → 状态码，或者 (状态码, 说明)
        self.lost_replies = {}  # 哪一步 → 还要丢几次回应
        self.held = {}  # 哪一步 → 等到这个 Event
        self.rivals = 0  # 移动分支时，还有几次被别人抢先
        self.requests = []  # 每一步的名字，按先后
        self.comments = []
        self.approved = None  # 用户在网页上点了：True 同意，False 取消
        self.logged_in = True
        self._blobs, self._trees, self._commits = {}, {"base": {"README.md": "old"}}, {}
        self._head = self._store(self._commits, {"tree": "base", "parents": []})
        self._lock = threading.Lock()

    # -------------------------------------------------------- 测试看的、改的

    def folders(self):
        found = {}
        for path, sha in self._trees[self._commits[self._head]["tree"]].items():
            if path.startswith(f"{BRANCH}/"):
                folder, name = path.rsplit("/", 1)
                found.setdefault(folder, {})[name] = self._blobs[sha]
        return found

    def sign_out(self):
        """这台 Mac 上根本没有登录过；``logged_in = False`` 是令牌还存着、GitHub 不认了。"""
        self.token_file.unlink()

    def approve_login(self, ok=True):
        self.approved = ok

    # -------------------------------------------------------- 起停

    def __enter__(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        fake = self
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), type("Handler", (_Handler,), {"github": fake}))
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.token_file = self.folder / "token"
        self.token_file.write_text(TOKEN)
        script = self.folder / "gh"
        words = {"FAKE_GITHUB": self.url, "FAKE_GH_TOKEN": str(self.token_file)}
        env = " ".join(f"{key}={shlex.quote(value)}" for key, value in words.items())
        fake_gh = Path(__file__).with_name("fake_gh.py")
        script.write_text(f'#!/bin/sh\n{env} exec {shlex.quote(sys.executable)} -S {shlex.quote(str(fake_gh))} "$@"\n')
        os.chmod(script, 0o755)
        self.gh = str(script)
        return self

    def __exit__(self, *_):
        for event in self.held.values():
            event.set()
        self.server.shutdown()
        self.server.server_close()

    # -------------------------------------------------------- 仓库

    @staticmethod
    def _store(where, value):
        raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True).encode()
        sha = hashlib.sha1(raw).hexdigest()
        where[sha] = value
        return sha

    def _commit_on(self, parent, entries, message):
        tree = dict(self._trees[self._commits[parent]["tree"]], **entries)
        return self._store(
            self._commits, {"tree": self._store(self._trees, tree), "parents": [parent], "message": message}
        )

    def do(self, step, found, query, body):
        if step == "look":
            path = found["path"]
            tree = self._trees[self._commits[self._head]["tree"]]
            assert query["ref"] == [BRANCH]
            return (200, {"path": path, "sha": tree[path]}) if path in tree else (404, {"message": "Not Found"})
        if step == "blob":
            return 201, {"sha": self._store(self._blobs, base64.b64decode(body["content"], validate=True))}
        if step == "ref":
            assert found["branch"] == BRANCH
            return 200, {"object": {"sha": self._head}}
        if step == "commit":
            return 200, {"tree": {"sha": self._commits[found["sha"]]["tree"]}}
        if step == "tree":
            tree = dict(self._trees[body["base_tree"]])
            tree.update({entry["path"]: entry["sha"] for entry in body["tree"]})
            return 201, {"sha": self._store(self._trees, tree)}
        if step == "new-commit":
            return 201, {"sha": self._store(self._commits, body)}
        if step == "move":
            assert body["force"] is False and found["branch"] == BRANCH
            if self.rivals:
                self.rivals -= 1
                other = self._store(self._blobs, f"other {self.rivals}".encode())
                self._head = self._commit_on(self._head, {f"other-{self.rivals}.txt": other}, "Someone else")
            if self._head not in self._commits[body["sha"]]["parents"]:
                return 422, {"message": "Update is not a fast forward"}
            self._head = body["sha"]
            return 200, {"object": {"sha": self._head}}
        if step == "comments":
            size, page = int(query["per_page"][0]), int(query["page"][0])
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", query["since"][0])
            return 200, [{"body": item} for item in self.comments[(page - 1) * size : page * size]]
        self.comments.append(body["body"])
        return 201, {"id": len(self.comments)}

    def login(self, path):
        if path.endswith("/device/code"):
            self.approved = None
            url = "http://github.localhost/login/device"
            return {"device_code": "d", "user_code": CODE, "verification_uri": url, "expires_in": 900, "interval": 1}
        if self.approved is None:
            return {"error": "authorization_pending"}
        if not self.approved:
            return {"error": "access_denied"}
        self.logged_in = True
        return {"access_token": TOKEN, "token_type": "bearer", "scope": "repo,read:org,gist"}


class _Handler(BaseHTTPRequestHandler):
    github: FakeGitHub
    protocol_version = "HTTP/1.1"

    def read_body(self):
        if self.headers.get("Transfer-Encoding") != "chunked":  # 真的 gh 从标准输入读时分块发
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = b""
        while size := int(self.rfile.readline(), 16):
            body += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return body

    def handle_any(self):
        github = self.github
        body = self.read_body()
        url = urlsplit(self.path)
        if not github.online:
            self.close_connection = True
            return
        if url.path.startswith("/login/"):
            self.answer(200, github.login(url.path))
            return
        if self.headers.get("Authorization") != f"token {TOKEN}" or not github.logged_in:
            self.answer(401, {"message": "Bad credentials"})
            return
        if url.path in ("/", "/graphql"):  # 真的 gh 登录之后会问一次自己是谁
            self.answer(200, {"data": {"viewer": {"login": "tester"}}})
            return
        step, found = next(
            (name, match.groupdict())
            for name, (method, path) in STEPS.items()
            if method == self.command and (match := re.fullmatch(rf"/repos/Maimai-l/ops-exchange{path}", url.path))
        )
        github.requests.append(step)
        if step in github.held:
            github.held[step].wait(30)
        if not github.access:
            self.answer(404, {"message": "Not Found"})
            return
        if step in github.failing:
            wrong = github.failing[step]
            status, message = wrong if isinstance(wrong, tuple) else (wrong, "Server Error")
            self.answer(status, {"message": message})
            return
        with github._lock:
            status, answer = github.do(step, found, parse_qs(url.query), json.loads(body) if body else None)
        if github.lost_replies.get(step):
            github.lost_replies[step] -= 1
            self.close_connection = True
            return
        self.answer(status, answer)

    do_GET = do_POST = do_PATCH = handle_any

    def answer(self, status, content):
        data = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Oauth-Scopes", "repo, read:org, gist")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass
