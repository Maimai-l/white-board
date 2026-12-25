"""tools/release_tag.py：stable 更新后什么时候打标签、什么时候拒绝（只看发给 GitHub 的请求）。"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
spec = importlib.util.spec_from_file_location("release_tag", ROOT / "tools" / "release_tag.py")
release_tag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_tag)

SHA = "a" * 40
OTHER = "b" * 40


class GitHub:
    """假的 gh：按请求的地址回答，记下所有改东西的请求。"""

    def __init__(self, tagged=None, dev="success", tag_runs=0, tags=(), hotfix="none", deployed=None):
        self.tagged, self.tag_runs = tagged, tag_runs
        self.ci = {"dev": dev, "claude/hotfix-1.3.0": hotfix}
        self.tags = list(tags) + (["v1.3.0"] if tagged else [])
        self.deployed = deployed  # 这个提交以前那次部署的状态
        self.writes = []

    def __call__(self, *args):
        if "-X" in args:
            self.writes.append(" ".join(args[3:]))
            return ""
        path = args[1]
        if "/git/matching-refs/tags/" in path:
            prefix = path.rsplit("/", 1)[1]
            return json.dumps([{"ref": f"refs/tags/{tag}"} for tag in self.tags if tag.startswith(prefix)])
        if path.endswith("/commits/v1.3.0"):
            return json.dumps({"sha": self.tagged})
        if "branch=v1.3.0" in path:
            return json.dumps({"total_count": self.tag_runs})
        if path.endswith("/deployments/7/statuses?per_page=100"):
            return json.dumps([{"state": self.deployed}, {"state": "in_progress"}])
        if "/deployments?" in path:
            assert f"environment=github-pages&sha={SHA}" in path
            return json.dumps([{"id": 7, "ref": "dev"}] if self.deployed else [])
        branch, _, rest = path.partition("branch=")[2].partition("&")
        assert rest.startswith(f"head_sha={SHA}"), path
        result = self.ci[branch]  # 问别的分支就是 KeyError
        status = "completed" if result else "in_progress"
        runs = [] if result == "none" else [{"conclusion": result, "status": status}]
        return json.dumps({"workflow_runs": runs})


TAG = f"repos/o/r/git/refs -f ref=refs/tags/v1.3.0 -f sha={SHA}"
START = "repos/o/r/actions/workflows/ci.yml/dispatches -f ref=v1.3.0"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "whiteboard").mkdir()
    (tmp_path / "whiteboard" / "__init__.py").write_text('__version__ = "1.3.0"\n', "utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## 1.3.0 (2026-12-23)\n\n### Added\n", "utf-8")
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d" / "README.md").write_text("x", "utf-8")
    monkeypatch.setenv("GITHUB_SHA", SHA)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return tmp_path


def test_a_tested_commit_is_tagged_and_its_release_started(repo):
    github = GitHub()
    assert release_tag.main(repo, github) == 0
    assert github.writes == [TAG, START]


def test_a_prerelease_of_the_same_version_does_not_count_as_released(repo):
    github = GitHub(tags=["v1.3.0-rc.1"])
    assert release_tag.main(repo, github) == 0
    assert github.writes == [TAG, START]


@pytest.mark.parametrize("dev", ["failure", "cancelled", None, "none"])
def test_a_commit_that_is_not_green_on_dev_is_not_tagged(repo, dev, capsys):
    github = GitHub(dev=dev)
    assert release_tag.main(repo, github) == 1
    assert github.writes == []
    assert "::error::" in capsys.readouterr().out


@pytest.mark.parametrize("state, released", [("success", False), ("inactive", False), ("failure", True)])
def test_a_commit_whose_update_was_deployed_before_is_not_tagged(repo, state, released, capsys):
    """1.3.3 和候选 alpha 是同一个提交：Pages 报部署成功，网站没有换，更新没发出去。"""
    github = GitHub(deployed=state)
    assert (release_tag.main(repo, github) == 0) is released
    assert github.writes == ([TAG, START] if released else [])
    assert ("已经部署过" in capsys.readouterr().out) is not released


def test_a_hotfix_tested_on_its_own_branch_is_released(repo):
    github = GitHub(dev="none", hotfix="success")
    assert release_tag.main(repo, github) == 0
    assert github.writes == [TAG, START]


@pytest.mark.parametrize("hotfix", ["failure", "cancelled", None])
def test_a_hotfix_that_is_not_green_is_not_tagged(repo, hotfix):
    github = GitHub(dev="none", hotfix=hotfix)
    assert release_tag.main(repo, github) == 1
    assert github.writes == []


def test_a_version_released_from_another_commit_is_refused(repo, capsys):
    github = GitHub(tagged=OTHER)
    assert release_tag.main(repo, github) == 1
    assert github.writes == []
    assert "改版本号" in capsys.readouterr().out


def test_running_again_starts_the_release_only_if_it_never_started(repo):
    never = GitHub(tagged=SHA, tag_runs=0)
    assert release_tag.main(repo, never) == 0
    assert never.writes == [START]
    started = GitHub(tagged=SHA, tag_runs=1)
    assert release_tag.main(repo, started) == 0
    assert started.writes == []


def test_files_that_are_not_ready_stop_the_release(repo):
    github = GitHub()
    (repo / "changelog.d" / "late.md").write_text("### Fixed\n\n- Sync: X.\n", "utf-8")
    assert release_tag.main(repo, github) == 1
    (repo / "changelog.d" / "late.md").unlink()
    (repo / "CHANGELOG.md").write_text("## 1.3.0 (unreleased)\n", "utf-8")
    assert release_tag.main(repo, github) == 1
    (repo / "CHANGELOG.md").write_text("## 1.3.0-rc.1 (2026-12-23)\n", "utf-8")
    (repo / "whiteboard" / "__init__.py").write_text('__version__ = "1.3.0-rc.1"\n', "utf-8")
    assert release_tag.main(repo, github) == 1
    assert github.writes == []


def test_a_failing_request_is_reported_and_nothing_is_tagged(repo, capsys):
    def broken(*args):
        raise RuntimeError("gh api 失败：HTTP 500")

    assert release_tag.main(repo, broken) == 1
    assert "HTTP 500" in capsys.readouterr().out
