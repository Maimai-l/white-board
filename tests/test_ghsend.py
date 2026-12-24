"""送反馈到 GitHub（whiteboard/ghsend.py）：对着假的 GitHub，用假的 ``gh``，装了真的 ``gh`` 时再用真的跑一遍。

两种 ``gh`` 跑同一批用例，假的走了样就会在这里露出来。真的那份用自己的配置目录，经代理连到假的 GitHub，不碰这台机器的登录。
"""

from __future__ import annotations

import asyncio
import shutil
import sys
import threading
import time

import pytest

from fake_github import CODE, TOKEN, FakeGitHub
from whiteboard import ghsend
from whiteboard.ghsend import LOGIN, NETWORK, Blocked, GitHub, LoginError, Parcel, Target

FOLDER = "whiteboard-feedback/20261224-101500-mac-0a1b2c3d"
REAL_GH = shutil.which("gh")
PROXIES = ("http_proxy", "https_proxy", "all_proxy", "no_proxy")


@pytest.fixture(params=["fake", pytest.param("real", marks=pytest.mark.skipif(not REAL_GH, reason="没有装 gh"))])
def github(request, tmp_path, monkeypatch):
    with FakeGitHub(tmp_path / "github") as github:
        github.target = Target()
        monkeypatch.setenv(ghsend.GH_ENV, github.gh)
        if request.param == "real":
            config = tmp_path / "gh-config"
            config.mkdir()
            hosts = f"github.localhost:\n    oauth_token: {TOKEN}\n    user: tester\n"
            (config / "hosts.yml").write_text(hosts)
            github.token_file = config / "hosts.yml"
            for name in ("GH_TOKEN", "GITHUB_TOKEN", *PROXIES, *(name.upper() for name in PROXIES)):
                monkeypatch.delenv(name, raising=False)
            monkeypatch.setenv(ghsend.GH_ENV, REAL_GH)
            monkeypatch.setenv("GH_CONFIG_DIR", str(config))
            monkeypatch.setenv("HOME", str(tmp_path))
            monkeypatch.setenv("http_proxy", github.url)
            github.target = Target(host="github.localhost")
        github.real = request.param == "real"
        yield github


@pytest.fixture
def parcel(tmp_path):
    files = {"report.md": "写字时卡住了\n".encode(), "log.txt": b"line\n", "screen.png": b"\x89PNG" + bytes(range(256))}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    sent = Parcel(FOLDER, {name: tmp_path / name for name in files}, f"`{FOLDER}/`\n\n> 写字时卡住了\n", time.time())
    return sent, files


def blocked(github, parcel):
    with pytest.raises(Blocked) as caught:
        asyncio.run(GitHub(github.target).deliver(parcel))
    assert TOKEN not in str(caught.value)
    return caught.value.reason


def test_one_folder_and_one_comment(github, parcel):
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert github.folders() == {FOLDER: parcel[1]}
    assert github.comments == [parcel[0].comment]


def test_delivering_again_changes_nothing(github, parcel):
    for _ in range(2):
        asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert list(github.folders()) == [FOLDER] and len(github.comments) == 1


def test_no_network(github, parcel):
    github.online = False
    assert blocked(github, parcel[0]) == NETWORK


def test_a_token_github_no_longer_accepts(github, parcel):
    github.logged_in = False
    assert blocked(github, parcel[0]) == LOGIN


def test_never_logged_in(github, parcel):
    github.sign_out()
    assert blocked(github, parcel[0]) == LOGIN


def test_an_account_without_access_to_the_repository(github, parcel):
    github.access = False
    assert blocked(github, parcel[0]) == LOGIN


@pytest.mark.parametrize(
    "answer, reason",
    [(500, NETWORK), (502, NETWORK), (403, LOGIN), ((403, "You have exceeded a secondary rate limit"), NETWORK)],
)
def test_other_answers(github, parcel, answer, reason):
    github.failing["move"] = answer
    assert blocked(github, parcel[0]) == reason
    assert github.folders() == {}


def test_a_failed_comment_is_made_up_without_a_second_folder(github, parcel):
    github.failing["comment"] = 502
    assert blocked(github, parcel[0]) == NETWORK
    assert list(github.folders()) == [FOLDER] and github.comments == []
    del github.failing["comment"]
    github.requests.clear()
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert len(github.comments) == 1
    assert "move" not in github.requests and "blob" not in github.requests


@pytest.mark.parametrize("step", ["move", "comment"])
def test_a_lost_reply_does_not_send_it_twice(github, parcel, step):
    """GitHub 那边做完了，回应没有回来：再来一次时认得出已经有了。"""
    github.lost_replies[step] = 1
    assert blocked(github, parcel[0]) == NETWORK
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert list(github.folders()) == [FOLDER] and len(github.comments) == 1
    assert github.requests.count("move") == 1


def test_an_old_comment_is_found_among_many(github, parcel):
    github.lost_replies["comment"] = 1
    blocked(github, parcel[0])
    github.comments += [f"别的 {n}" for n in range(150)]
    github.comments.append(github.comments.pop(0))
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert sum(FOLDER in item for item in github.comments) == 1


def test_someone_else_pushes_at_the_same_time(github, parcel):
    github.rivals = 2
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert github.folders() == {FOLDER: parcel[1]}
    assert github.requests.count("blob") == 3, "撞上了只重做提交，不重新上传"


# -------------------------------------------------------------------- 登录


def login(github, act):
    """开始登录，``act(sender)`` 做用户那一步；返回 (验证码那几样, 成没成)。"""

    async def main():
        sender = GitHub(github.target)
        finished = asyncio.get_running_loop().create_future()

        async def done(ok):
            finished.set_result(ok)

        prompt = await sender.login(done)
        await act(sender)
        return prompt, await asyncio.wait_for(finished, 20)

    return asyncio.run(main())


def keychain(github):
    if github.real and sys.platform == "darwin":
        pytest.skip("真的 gh 会把令牌存进这台 Mac 的钥匙串")


def test_logging_in(github, parcel, caplog):
    keychain(github)
    github.sign_out()

    async def approve(sender):
        assert await sender.login(None) == {"code": CODE, "url": prompt_url(github)}, "再点一次还是同一个验证码"
        github.approve_login()

    with caplog.at_level("DEBUG"):
        prompt, ok = login(github, approve)
    assert ok and prompt == {"code": CODE, "url": prompt_url(github)}
    asyncio.run(GitHub(github.target).deliver(parcel[0]))
    assert list(github.folders()) == [FOLDER]
    assert CODE not in caplog.text and TOKEN not in caplog.text


def prompt_url(github):
    return "http://github.localhost/login/device" if github.real else "https://github.com/login/device"


def test_the_user_declines(github):
    github.sign_out()

    async def decline(_sender):
        github.approve_login(False)

    assert login(github, decline)[1] is False


def test_no_network_while_logging_in(github):
    github.online = False

    async def nobody(_sender):
        raise AssertionError("拿不到验证码")

    with pytest.raises(LoginError) as caught:
        login(github, nobody)
    assert caught.value.reason == NETWORK


def test_quitting_stops_the_waiting_login(github):
    github.sign_out()

    async def main():
        sender = GitHub(github.target)
        await sender.login(None)
        await asyncio.wait_for(sender.close(), 5)

    asyncio.run(main())


# -------------------------------------------------------------------- gh 在哪


def test_gh_is_found_without_the_shell_path(tmp_path, monkeypatch):
    """从 Finder 打开的应用，PATH 里没有 Homebrew。"""
    gh = tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text("#!/bin/sh\n")
    gh.chmod(0o755)
    monkeypatch.delenv(ghsend.GH_ENV)
    monkeypatch.setenv("PATH", "/nowhere")
    monkeypatch.setattr(ghsend, "GH_FOLDERS", ("/none", str(gh.parent)))
    assert ghsend.find_gh() == str(gh)
    monkeypatch.setattr(ghsend, "GH_FOLDERS", ())
    assert ghsend.find_gh() is None


def test_homebrew_is_one_of_the_places():
    assert {"/opt/homebrew/bin", "/usr/local/bin"} <= set(ghsend.GH_FOLDERS)


def test_without_gh(tmp_path, parcel):
    sender = GitHub(gh=lambda: None)
    with pytest.raises(Blocked) as caught:
        asyncio.run(sender.deliver(parcel[0]))
    assert caught.value.reason == LOGIN
    with pytest.raises(LoginError) as failed:
        asyncio.run(sender.login(None))
    assert failed.value.reason == "no-gh"


def test_the_system_proxy_is_passed_to_gh(monkeypatch):
    """gh 只认环境变量，从 Finder 打开的应用没有：把系统设置里的代理交给它。"""
    monkeypatch.setattr(sys, "platform", "darwin")
    found = {"https": "http://127.0.0.1:7890", "http": "http://127.0.0.1:7891", "socks": "x"}
    monkeypatch.setattr(ghsend.urllib.request, "getproxies", lambda: found)
    for name in PROXIES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://mine:1")
    monkeypatch.setenv("GH_DEBUG", "api")
    env = ghsend.gh_env()
    assert env["https_proxy"] == "http://127.0.0.1:7890"
    assert "http_proxy" not in env and "socks_proxy" not in env and "GH_DEBUG" not in env


def test_a_silent_github_counts_as_no_network(tmp_path, monkeypatch, parcel):
    """连得上但没有回应（被墙时常见）：到时间就算没有网络。"""
    with FakeGitHub(tmp_path / "github") as github:
        monkeypatch.setenv(ghsend.GH_ENV, github.gh)
        monkeypatch.setattr(ghsend, "QUICK", 0.5)
        github.held["look"] = threading.Event()
        assert blocked_by(parcel[0]) == NETWORK


def blocked_by(parcel):
    with pytest.raises(Blocked) as caught:
        asyncio.run(GitHub().deliver(parcel))
    return caught.value.reason
