"""把反馈送到 GitHub：用 Mac 上已经登录的 ``gh``，应用自己不碰令牌（docs/backlog/030-feedback-and-logs.md）。

一份反馈是门铃分支上的一个文件夹，加上门铃 PR 的一条评论。文件走 GitHub 的 Git 数据接口（上传内容、建目录树、
建提交、移动分支），一次提交里要么全有要么全没有，不用在本机留一份仓库，也不靠 ``git``（没装 Xcode 命令行工具的 Mac 上
``/usr/bin/git`` 会弹安装窗口）。

:meth:`GitHub.deliver` 可以重复调用：每次先看文件夹、评论在不在，缺哪样补哪样。所以推送成功而回应丢了、评论失败、
应用中途退出，再来一次都不会重复。
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .recentlog import redact

log = logging.getLogger(__name__)

# 从 Finder 打开的应用的 PATH 只有 /usr/bin:/bin:/usr/sbin:/sbin，不含 Homebrew
GH_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin", "~/.local/bin", "~/bin")
# 指定用哪个 gh；空串是当作没有装。测试靠它保证不会真的发出去（tests/conftest.py）
GH_ENV = "WHITEBOARD_GH"

QUICK = 30.0  # 一次普通请求最多等多久（秒）
UPLOAD = 900.0  # 上传一个文件
LOGIN_CODE = 30.0  # 等 gh 给出一次性验证码
CONFLICTS = 5  # 别人同时往分支上推时，最多重来几次

REPORT = "report.md"  # 每个文件夹里都有的那个文件，认它就知道推过没有

NETWORK = "network"
LOGIN = "login"


class Blocked(Exception):
    """这次没有送到。``reason`` 是在等什么：``network``（没有网络、GitHub 出错），或 ``login``（要重新登录）。"""

    def __init__(self, reason: str, detail: str):
        super().__init__(redact(detail))
        self.reason = reason


class LoginError(Exception):
    """登录开始不了。``reason``：``no-gh``（这台 Mac 上没有 gh）或 ``network``。"""

    def __init__(self, reason: str, detail: str):
        super().__init__(redact(detail))
        self.reason = reason


@dataclass(frozen=True)
class Target:
    repo: str = "Maimai-l/ops-exchange"
    branch: str = "whiteboard-feedback"
    pull: int = 1
    host: str = "github.com"


@dataclass(frozen=True)
class Parcel:
    """要送的一份，``files`` 里一定有 :data:`REPORT`。``folder`` 每份都不同，凭它认出已经送到的。``since`` 是不会晚于评论的时间。"""

    folder: str
    files: Dict[str, Path]
    comment: str
    since: float


def find_gh() -> Optional[str]:
    chosen = os.environ.get(GH_ENV)
    if chosen is not None:
        return chosen or None
    folders = [os.environ.get("PATH", ""), *(os.path.expanduser(item) for item in GH_FOLDERS)]
    return shutil.which("gh", path=os.pathsep.join(folders))


def gh_env() -> Dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in ("GH_DEBUG", "DEBUG")}
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", GH_SPINNER_DISABLED="1", NO_COLOR="1")
    if sys.platform == "darwin":
        # gh 只认环境变量里的代理，不看系统设置；从 Finder 打开的应用没有终端里配的那些变量
        for scheme, url in urllib.request.getproxies().items():
            if scheme in ("http", "https") and f"{scheme}_proxy" not in env and f"{scheme}_proxy".upper() not in env:
                env[f"{scheme}_proxy"] = url
    return env


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:  # 忽略：刚好自己退出了
            pass
        await process.wait()


class GitHub:
    """送到一个 GitHub 仓库。换一个发送目标，就实现同样的 ``deliver``、``login``、``close``。"""

    def __init__(self, target: Target = Target(), gh: Callable[[], Optional[str]] = find_gh):
        self.target = target
        self._gh = gh
        self._pushing = asyncio.Lock()  # 上传可以同时，移动分支一个一个来
        self._login_prompt: Optional[Dict[str, str]] = None
        self._login_task: Optional[asyncio.Task] = None
        self._login_starting = asyncio.Lock()

    # ------------------------------------------------------------ 请求

    async def _api(self, method: str, path: str, body: Any = None, timeout: Optional[float] = None) -> Tuple[int, Any]:
        """一次请求，返回 ``(状态码, 内容)``；只有 2xx、404、422 会返回，别的都抛 :class:`Blocked`。

        状态从 ``--include`` 打出来的第一行读，不靠报错的文字。``gh auth status`` 分不清断网和登录失效，不用它。
        """
        timeout = QUICK if timeout is None else timeout
        gh = self._gh()
        if gh is None:
            raise Blocked(LOGIN, "ghsend：这台 Mac 上找不到 gh")
        url = f"repos/{self.target.repo}/{path}"
        args = [gh, "api", "--hostname", self.target.host, "--include", "-X", method, url]
        if body is not None:
            args += ["--input", "-"]
        what = f"{method} {url}"
        try:
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE if body is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=gh_env(),
            )
        except OSError as exc:
            raise Blocked(LOGIN, f"ghsend：{gh} 运行不了：{exc}") from exc
        try:
            payload = None if body is None else json.dumps(body).encode("utf-8")
            out, err = await asyncio.wait_for(process.communicate(payload), timeout)
        except asyncio.TimeoutError as exc:
            raise Blocked(NETWORK, f"ghsend：{what} {timeout:g} 秒没有回应") from exc
        finally:
            await _stop(process)
        head, _, content = out.partition(b"\r\n\r\n")
        status = re.match(rb"HTTP/[\d.]+ (\d{3})", head)
        if status is None:
            # 4 是 gh 自己的「没有登录」；别的都是请求没有发成
            reason = LOGIN if process.returncode == 4 else NETWORK
            raise Blocked(reason, f"ghsend：{what}：{err.decode('utf-8', 'replace').strip()[:300]}")
        code = int(status.group(1))
        if code in (404, 422) or 200 <= code < 300:
            try:
                return code, json.loads(content) if content.strip() else None
            except ValueError as exc:
                raise Blocked(NETWORK, f"ghsend：{what} 的回应不是 JSON（{code}）") from exc
        said = f"ghsend：{what} 得到 {code}：{content.decode('utf-8', 'replace')[:300]}"
        limited = re.search(rb"(?im)^(x-ratelimit-remaining: *0|retry-after:)", head) or b"rate limit" in content
        raise Blocked(LOGIN if code == 401 or (code == 403 and not limited) else NETWORK, said)

    async def _need(self, method: str, path: str, body: Any = None) -> Any:
        """非成功不可的请求。"""
        code, content = await self._api(method, path, body)
        if code >= 300:
            raise Blocked(NETWORK, f"ghsend：{method} {path} 得到 {code}：{str(content)[:300]}")
        return content

    # ------------------------------------------------------------ 送一份

    async def deliver(self, parcel: Parcel) -> None:
        """缺文件夹就推，缺评论就评论，都在就什么也不做。没送到抛 :class:`Blocked`。"""
        there, _ = await self._api("GET", f"contents/{parcel.folder}/{REPORT}?ref={self.target.branch}")
        if there == 404:
            await self._push(parcel)
        if there == 404 or not await self._commented(parcel):
            await self._need("POST", f"issues/{self.target.pull}/comments", {"body": parcel.comment})

    async def _push(self, parcel: Parcel) -> None:
        entries: List[Dict[str, str]] = []
        for name, path in sorted(parcel.files.items()):
            data = await asyncio.to_thread(path.read_bytes)
            body = {"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"}
            code, blob = await self._api("POST", "git/blobs", body, UPLOAD)
            if code == 404:
                # GitHub 对看不到、不能写的私有仓库都答 404：登录着的账号不对
                raise Blocked(LOGIN, f"ghsend：现在登录的账号不能写 {self.target.repo}")
            if code >= 300:
                raise Blocked(NETWORK, f"ghsend：{name} 传不上去（{code}）：{str(blob)[:300]}")
            entries.append({"path": f"{parcel.folder}/{name}", "mode": "100644", "type": "blob", "sha": blob["sha"]})
        async with self._pushing:
            for _ in range(CONFLICTS):
                ref = await self._need("GET", f"git/ref/heads/{self.target.branch}")
                parent = ref["object"]["sha"]
                base = (await self._need("GET", f"git/commits/{parent}"))["tree"]["sha"]
                tree = await self._need("POST", "git/trees", {"base_tree": base, "tree": entries})
                message = f"Add feedback {parcel.folder.rsplit('/', 1)[-1]}"
                commit = {"message": message, "tree": tree["sha"], "parents": [parent]}
                made = await self._need("POST", "git/commits", commit)
                move = {"sha": made["sha"], "force": False}
                code, _ = await self._api("PATCH", f"git/refs/heads/{self.target.branch}", move)
                if code < 300:
                    return
                log.info("ghsend._push：分支在这期间动了，重来")
        raise Blocked(NETWORK, f"ghsend：{self.target.branch} 一直在动，推不上去")

    async def _commented(self, parcel: Parcel) -> bool:
        since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(parcel.since))
        page = 1
        while True:
            path = f"issues/{self.target.pull}/comments?since={since}&per_page=100&page={page}"
            found = await self._need("GET", path)
            # 文件夹写在评论的第一行
            if any(parcel.folder in (item.get("body") or "").partition("\n")[0] for item in found):
                return True
            if len(found) < 100:
                return False
            page += 1

    # ------------------------------------------------------------ 登录

    async def login(self, done: Callable[[bool], Any]) -> Dict[str, str]:
        """开始网页登录，返回 ``{"code": 一次性验证码, "url": 在哪输入}``；``gh`` 在后台等用户做完，然后调 ``done(成没成)``。

        已经在登录时返回同一个验证码。验证码不进日志。没有终端时 ``gh`` 不开浏览器，也不改 git 的设置。
        """
        async with self._login_starting:
            if self._login_prompt is not None:
                return self._login_prompt
            gh = self._gh()
            if gh is None:
                raise LoginError("no-gh", "ghsend.login：这台 Mac 上找不到 gh")
            args = [gh, "auth", "login", "--hostname", self.target.host, "--web", "--skip-ssh-key"]
            try:
                process = await asyncio.create_subprocess_exec(
                    *args,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                    env=gh_env(),
                )
            except OSError as exc:
                raise LoginError("no-gh", f"ghsend.login：{gh} 运行不了：{exc}") from exc
            try:
                self._login_prompt = await asyncio.wait_for(self._read_prompt(process), LOGIN_CODE)
            except asyncio.TimeoutError as exc:
                raise LoginError(NETWORK, f"ghsend.login：{LOGIN_CODE:g} 秒没有拿到验证码") from exc
            finally:
                if self._login_prompt is None:
                    await _stop(process)
            self._login_task = asyncio.get_running_loop().create_task(self._wait_login(process, done))
            return self._login_prompt

    async def _read_prompt(self, process: asyncio.subprocess.Process) -> Dict[str, str]:
        said = ""
        async for raw in process.stderr:
            said += raw.decode("utf-8", "replace")
            code = re.search(r"one-time code: *([A-Z0-9-]+)", said)
            url = re.search(r"https?://\S+/login/device\b", said)
            if code and url:
                return {"code": code.group(1), "url": url.group()}
        raise LoginError(NETWORK, f"ghsend.login：gh 没有给出验证码：{said.strip()[:300]}")

    async def _wait_login(self, process: asyncio.subprocess.Process, done: Callable[[bool], Any]) -> None:
        try:
            rest = (await process.stderr.read()).decode("utf-8", "replace")
            ok = await process.wait() == 0
            if ok:
                log.info("ghsend.login：已经登录 GitHub")
            else:
                log.warning("ghsend.login：没有登录成：%s", redact(rest.strip()[:300]))
        finally:
            await _stop(process)
            self._login_prompt = None
        await done(ok)

    async def close(self) -> None:
        """应用要退出：还在等的登录停下。"""
        task, self._login_task = self._login_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
