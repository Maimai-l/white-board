"""tools/ci_plan.py：哪些改动跑哪些 job（docs/design/ci-and-updates.zh-CN.md 第 2.1 节）。"""

import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_plan", ROOT / "tools" / "ci_plan.py")
ci_plan = importlib.util.module_from_spec(spec)
sys.modules["ci_plan"] = ci_plan  # dataclass 要在 sys.modules 里找到所在的模块
spec.loader.exec_module(ci_plan)

ALL = set(ci_plan.JOBS)


def jobs(changed, event="push", ref="refs/heads/claude/x", message="", jobs_input=""):
    return ci_plan.plan(event, ref, changed, message, jobs_input).jobs


def test_docs_only_runs_just_the_checks():
    assert jobs(["docs/sketch.md", "README.zh-CN.md", "CHANGELOG.md", "GETTING-STARTED.txt"]) == {"checks"}


def test_python_app_code_runs_tests_without_packaging():
    # 打包演练在机器排队上最慢；工作分支上只有打包相关的改动才跑，dev 总是跑
    assert jobs(["whiteboard/server.py"]) == {"checks", "unit", "e2e", "webkit"}
    assert "package" not in jobs(["whiteboard/web/static/js/app.js", "packages/inksync/inksync/hub.py"])


def test_mac_window_and_bundled_resources_run_packaging():
    for path in ("run.py", "whiteboard/app.py", "whiteboard/sparkle.py", "whiteboard/resources.py"):
        assert jobs([path]) == {"checks", "unit", "e2e", "webkit", "window", "package", "ipad"}, path


def test_the_real_mac_window_is_opened_before_every_release():
    """1.3.3 的 Mac 窗口认不出自己，浏览器测试全绿：alpha 和正式版都要等真窗口看过才发。"""
    web = ["whiteboard/web/index.html"]
    assert "window" in ci_plan.plan("push", "refs/heads/dev", web, "Merge pull request #119\n\n[alpha]").jobs
    assert "window" in ci_plan.plan("push", "refs/tags/v1.3.4", web).jobs
    # 不发布的合并不开：macOS 机器常常排不上
    assert "window" not in ci_plan.plan("push", "refs/heads/dev", web, "Merge pull request #119").jobs
    workflow = (ROOT / ".github/workflows/ci.yml").read_text("utf-8")
    updates = workflow.split("\n  updates:\n")[1].split("runs-on:")[0]
    assert "window" in re.search(r"needs: \[(.*?)\]", updates).group(1).split(", ")
    package = (ROOT / ".github/actions/package/action.yml").read_text("utf-8")
    assert package.index("check_window.sh") < package.index("name: 压缩")


def test_dev_publishes_an_alpha_only_when_the_merge_asks_for_it():
    asked = ci_plan.plan("push", "refs/heads/dev", ["whiteboard/server.py"], "Merge pull request #9\n\n[alpha]")
    assert asked.jobs == ALL and asked.publish == "alpha"
    plain = ci_plan.plan("push", "refs/heads/dev", ["whiteboard/server.py"], "Merge pull request #9")
    assert plain.publish == "none"
    # 合在一起的代码照样全测，只是不占 macOS 机器
    assert plain.jobs == ALL - {"package", "ipad", "window"}


def test_an_alpha_marker_outside_dev_does_not_publish():
    result = ci_plan.plan("push", "refs/heads/claude/x", ["whiteboard/server.py"], "Try it [alpha]")
    assert result.publish == "none" and "package" not in result.jobs


def test_documents_merged_into_dev_run_only_the_checks():
    result = ci_plan.plan("push", "refs/heads/dev", ["docs/agent/memory.zh-CN.md", "changelog.d/x.md"])
    assert result.jobs == {"checks"} and result.publish == "none"


def test_packaging_changes_merged_into_dev_are_rehearsed():
    result = ci_plan.plan("push", "refs/heads/dev", ["packaging/whiteboard.spec"])
    assert result.jobs == ALL - {"window"} and result.publish == "dry-run"


def test_front_end_code_also_runs_the_js_tests():
    assert "js" in jobs(["whiteboard/web/static/js/app.js"])
    assert {"js", "inksync"} <= jobs(["packages/inksync/inksync/web/renderer.js"])


def test_inksync_python_runs_its_standalone_job():
    assert "inksync" in jobs(["packages/inksync/inksync/hub.py"])
    assert "js" not in jobs(["packages/inksync/inksync/hub.py"])


def test_js_tests_alone_do_not_open_a_browser():
    assert jobs(["tests/js/stroke.test.mjs"]) == {"checks", "js"}


def test_e2e_tests_run_without_packaging():
    assert jobs(["tests/e2e/test_sync.py"]) == {"checks", "unit", "e2e", "webkit"}


def test_ipad_shell_alone_compiles_only_the_shell():
    assert jobs(["ipad/Whiteboard/MacAddress.swift"]) == {"checks", "ipad"}


def test_the_kernel_is_built_into_the_ipad_shell():
    for path in ("kernel/src/host.rs", "kernel/include/whiteboard_kernel.h", "kernel/Cargo.lock"):
        assert jobs([path]) == {"checks", "ipad"}, path
    assert jobs(["kernel/tests/host.rs", "kernel/python/test_kernel.py"]) == {"checks"}


def test_the_separate_workflows_do_not_run_everything():
    """它们不是 ci.yml 的 job，改了自己会跑；清单和仓库里的文件一致。"""
    names = {path.name for path in (ROOT / ".github/workflows").glob("*.yml")} - {"ci.yml"}
    assert names
    for name in names:
        assert jobs([f".github/workflows/{name}"]) == {"checks", "unit"}, name


def test_packaging_always_brings_the_ipad_shell():
    assert {"package", "ipad"} <= jobs(["packaging/whiteboard.spec"])


def test_changing_ci_itself_runs_everything():
    assert jobs([".github/workflows/ci.yml"]) == ALL
    assert jobs(["tools/ci_plan.py"]) == ALL
    assert jobs(["Makefile"]) == ALL


def test_dependency_inputs_and_locks_run_what_installs_them():
    # 测试依赖装在每个测试 job 里；应用依赖进打包
    assert jobs(["requirements-test.txt", "requirements-test.lock"]) == ALL
    for path in ("requirements.txt", "requirements-package.txt", "requirements.lock"):
        assert {"unit", "package"} <= jobs([path]), path


def test_unknown_paths_run_everything():
    assert jobs(["something/new.cfg"]) == ALL


def test_new_branch_without_a_previous_commit_runs_everything():
    assert jobs(None) == ALL


def test_alphas_and_tags_always_run_everything():
    assert jobs(["docs/sketch.md"], ref="refs/heads/dev", message="[alpha]") == ALL
    assert jobs(["docs/sketch.md"], ref="refs/tags/v1.3.0") == ALL


def on_commit(**changed):
    """一个全绿的提交上的检查记录；``changed`` 改其中几条的结果，None 是还在跑。"""
    names = ["checks", "unit", "webkit", "js", "inksync", "window", "extension", "e2e (1/3)", "e2e (2/3)", "e2e (3/3)"]
    results = {**dict.fromkeys(names, "success"), "ipad": "skipped", "package": "success", **changed}
    return [{"name": name, "conclusion": end, "app": {"slug": "github-actions"}} for name, end in results.items()]


def test_a_release_does_not_repeat_the_tests_its_commit_has_passed():
    """1.3.3、1.3.4 的标签把刚通过的测试又跑了一遍，晚了 10 分钟以上。"""
    passed = ci_plan.passed_jobs(on_commit())
    released = ci_plan.plan("workflow_dispatch", "refs/tags/v1.3.6", None, passed=passed)
    assert released.jobs == {"checks", "package", "ipad"} and released.publish == "stable"
    assert "不再跑一遍" in "".join(released.reasons)
    # 省掉的 job 是「没有计划要跑」，不是「该跑没跑」
    ran = {"package": "skipped", "ipad": "skipped", "updates": "success", "release": "success"}
    report = needs({**released.outputs(), "channel": "stable"}, **ran)
    assert ci_plan.problems(report) == []


def test_only_what_really_passed_on_the_commit_is_not_repeated():
    everything = ci_plan.passed_jobs(on_commit())
    assert everything == {"unit", "e2e", "webkit", "js", "inksync", "window", "extension"}
    for part in ("failure", "cancelled", "skipped", None):
        assert ci_plan.passed_jobs(on_commit(**{"e2e (2/3)": part})) == everything - {"e2e"}, part
        assert ci_plan.passed_jobs(on_commit(webkit=part)) == everything - {"webkit"}, part
    # 同一个提交跑过两次，有一次没过
    assert "unit" not in ci_plan.passed_jobs(on_commit() + on_commit(unit="failure"))
    # 别的来源写的同名记录不算
    forged = [{**run, "app": {"slug": "someone-else"}} for run in on_commit()]
    assert ci_plan.passed_jobs(forged) == set() and ci_plan.passed_jobs([]) == set()


def passed_before(history, changed):
    """``history``：每个提交的检查记录，由新到旧；``changed``：从那个提交到正式版改了什么。"""
    return ci_plan.passed_before(range(len(history)), history.__getitem__, changed.__getitem__)


NOTES = ["CHANGELOG.md", "changelog.d/fix.md", "docs/agent/memory.zh-CN.md"]
SKIPPED = dict.fromkeys(["unit", "e2e (1/3)", "e2e (2/3)", "e2e (3/3)", "webkit", "js", "inksync", "window"], "skipped")


def test_release_notes_written_after_the_tests_do_not_repeat_them():
    """1.3.7 最后一个提交只写更新日志，它的测试在 dev 上跳过了，标签又花 21 分钟全部跑了一遍。"""
    everything = ci_plan.passed_jobs(on_commit())
    assert passed_before([on_commit(**SKIPPED, extension="skipped"), on_commit()], [[], NOTES]) == everything


def test_a_change_after_the_tests_repeats_the_tests_it_needs():
    notes = on_commit(**SKIPPED, extension="skipped")
    everything = ci_plan.passed_jobs(on_commit())
    script = "whiteboard/web/static/js/app.js"
    left = passed_before([notes, on_commit()], [[], [*NOTES, script]])
    assert left == everything - ci_plan.jobs_for_file(script) and "e2e" not in left
    assert passed_before([notes, on_commit()], [[], ["something/new.cfg"]]) == set()
    assert passed_before([notes, on_commit()], [[], None]) == set(), "不知道改了什么，就当成都要跑"


def test_a_newer_failure_outweighs_an_older_pass():
    everything = ci_plan.passed_jobs(on_commit())
    for end in ("failure", "cancelled", None):
        newest = on_commit(**{**SKIPPED, "e2e (2/3)": end, "webkit": end})
        assert passed_before([newest, on_commit()], [[], NOTES]) == everything - {"e2e", "webkit"}, end


def test_only_releases_reuse_earlier_results():
    passed = ci_plan.passed_jobs(on_commit())
    alpha = ci_plan.plan("push", "refs/heads/dev", ["whiteboard/server.py"], "Merge\n\n[alpha]", passed=passed)
    assert alpha.jobs == ALL


def test_a_release_runs_everything_when_the_records_cannot_be_read(monkeypatch, capsys, tmp_path):
    """GitHub 不回答、回答的不是记录、记录一页放不下：都照旧全部跑，并留一条警告。"""
    whole = json.dumps({"total_count": len(on_commit()), "check_runs": on_commit()})
    many = json.dumps({"total_count": 101, "check_runs": on_commit()})
    monkeypatch.setenv("REF", "refs/tags/v1.3.6")
    monkeypatch.setenv("EVENT", "workflow_dispatch")
    monkeypatch.setenv("SHA", "HEAD")
    monkeypatch.setenv("GITHUB_REPOSITORY", "someone/board")
    for answer, code, again in ((whole, 0, "false"), ("", 1, "true"), ("nonsense", 0, "true"), (many, 0, "true")):
        gh = tmp_path / "gh"
        (tmp_path / "answer").write_text(answer, "utf-8")
        gh.write_text(f'#!/bin/sh\ncat "{tmp_path}/answer"\nexit {code}\n', "utf-8")
        gh.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        assert ci_plan.main(["--dry-run", "--changed"]) == 0
        said = capsys.readouterr()
        assert f"unit={again}" in said.out.splitlines() and "checks=true" in said.out.splitlines()
        assert ("::warning::" in said.err) == (again == "true")


def test_commit_message_can_pick_jobs():
    assert jobs(["whiteboard/server.py"], message="Fix x\n\n[ci: e2e, js]") == {"checks", "e2e", "js"}
    assert jobs(["docs/a.md"], message="Docs [ci: all]") == ALL


def test_manual_run_picks_jobs():
    assert jobs([], event="workflow_dispatch", jobs_input="webkit") == {"checks", "webkit"}
    assert jobs([], event="workflow_dispatch", jobs_input="") == ALL


def test_unknown_job_names_are_rejected():
    with pytest.raises(ValueError, match="nope"):
        jobs([], event="workflow_dispatch", jobs_input="e2e,nope")


def test_publish_mode_follows_the_ref():
    assert ci_plan.plan("push", "refs/heads/dev", [], "[alpha]").publish == "alpha"
    assert ci_plan.plan("push", "refs/heads/dev", []).publish == "none"
    assert ci_plan.plan("push", "refs/tags/v1.3.0", []).publish == "stable"
    # 预发布 tag 只给 alpha 通道，正式版用户收不到
    assert ci_plan.plan("push", "refs/tags/v1.3.0-rc.1", []).publish == "alpha"
    assert ci_plan.plan("push", "refs/heads/claude/x", ["packaging/x.py"]).publish == "dry-run"
    assert ci_plan.plan("push", "refs/heads/claude/x", ["docs/a.md"]).publish == "none"
    # PR 打出来的包也只演练，不发布
    assert ci_plan.plan("pull_request", "refs/pull/3/merge", ["whiteboard/app.py"]).publish == "dry-run"


def test_a_release_started_by_hand_on_a_tag_is_a_full_release():
    """release-tag.yml 用 workflow_dispatch 在标签上启动 ci.yml：和推标签一样，跑全部并发正式版。"""
    result = ci_plan.plan("workflow_dispatch", "refs/tags/v1.3.0", None, "", "all")
    assert result.jobs == ALL and result.publish == "stable"


def test_reasons_name_the_file_that_pulled_a_job_in():
    result = ci_plan.plan("push", "refs/heads/claude/x", ["docs/a.md", "whiteboard/web/static/js/ui.js"])
    assert any("whiteboard/web/static/js/ui.js" in reason and "js" in reason for reason in result.reasons)


NOW = dt.datetime(2026, 11, 19, 15, 30, 12, tzinfo=dt.timezone.utc)


def test_alpha_version_carries_the_build_time():
    info = ci_plan.versions("refs/heads/dev", NOW, "1.3.0")
    assert info == {
        "version": "1.3.0-alpha.20261119.153012",
        "marketing": "1.3.0",
        "build": "20261119.153012",
        "channel": "alpha",
    }


def test_tag_version_is_the_tag():
    info = ci_plan.versions("refs/tags/v1.3.0-rc.1", NOW, "1.3.0")
    assert info["version"] == "1.3.0-rc.1"
    assert info["marketing"] == "1.3.0"
    assert info["channel"] == "stable"


def test_build_numbers_grow_with_time():
    """Sparkle 只比 CFBundleVersion：后构建的必须更大，按数字逐段比较。"""
    earlier = ci_plan.versions("refs/heads/dev", NOW, "1.3.0")["build"]
    later = ci_plan.versions("refs/heads/dev", NOW + dt.timedelta(seconds=1), "1.3.0")["build"]
    next_day = ci_plan.versions("refs/heads/dev", NOW + dt.timedelta(hours=9), "1.3.0")["build"]

    def key(build):
        return tuple(int(part) for part in build.split("."))

    assert key(earlier) < key(later) < key(next_day)


def test_source_version_reads_the_package():
    from whiteboard import __version__

    assert ci_plan.source_version() == __version__


def test_pages_site_uses_a_lowercase_host():
    assert ci_plan.pages_site("Maimai-l/white-board") == "https://maimai-l.github.io/white-board"


def test_lint_config_only_needs_checks():
    plan = ci_plan.plan("push", "refs/heads/claude/x", ["ruff.toml", ".git-blame-ignore-revs"])
    assert plan.jobs == {"checks"}


def test_first_push_of_a_branch_compares_with_dev(monkeypatch, capsys):
    """新分支第一次推送没有 before：和 dev 的分叉点比，而不是把全部 job 都跑一遍。"""
    calls = []
    monkeypatch.setattr(ci_plan, "merge_base", lambda a, b: "base123" if a == "origin/dev" else "")
    monkeypatch.setattr(
        ci_plan, "git_changed", lambda base, head, *options: calls.append(base) or ["whiteboard/server.py"]
    )
    monkeypatch.setenv("EVENT", "push")
    monkeypatch.setenv("REF", "refs/heads/claude/new")
    monkeypatch.setenv("BEFORE", "0" * 40)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert ci_plan.main([]) == 0
    assert calls == ["base123"]
    assert "package=false" in capsys.readouterr().out


# ---------------------------------------------------------------- 和哪个提交比


class Repo:
    """一个真的 git 仓库：origin/dev 停在分支分叉的地方，后面的提交都在工作分支上。"""

    def __init__(self, path):
        self.path = path
        self.git("init", "-q", "-b", "work")
        self.commit("README.md", "start")
        self.git("update-ref", "refs/remotes/origin/dev", "HEAD")

    def git(self, *args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", *identity, *args], cwd=self.path, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, name, text):
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, "utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"Change {name}")
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    return Repo(path)


@pytest.fixture
def ci(repo, monkeypatch, tmp_path):
    """照 ci.yml 的 plan job 跑一遍 main()，返回写进 $GITHUB_OUTPUT 的内容。"""

    def run(ref, before, sha, event="push", message="", root=repo.path):
        output = tmp_path / "output"
        output.write_text("", "utf-8")
        monkeypatch.setattr(ci_plan, "ROOT", root)
        for name, value in {"EVENT": event, "REF": ref, "BEFORE": before, "SHA": sha, "MESSAGE": message}.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("JOBS_INPUT", "")
        monkeypatch.setenv("GITHUB_OUTPUT", str(output))
        monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
        assert ci_plan.main([]) == 0
        return dict(line.split("=", 1) for line in output.read_text("utf-8").splitlines())

    return run


def planned(outputs):
    return {job for job in ALL if outputs[job] == "true"}


def test_pushing_documents_after_code_still_tests_the_code(repo, ci):
    code = repo.commit("whiteboard/server.py", "x = 1")
    first = ci("refs/heads/claude/x", "0" * 40, code)
    docs = repo.commit("docs/a.md", "words")
    second = ci("refs/heads/claude/x", code, docs)
    assert planned(first) == planned(second) == {"checks", "unit", "e2e", "webkit"}


def test_a_branch_that_took_in_dev_is_not_charged_for_what_dev_changed(repo, ci):
    docs = repo.commit("docs/a.md", "words")
    repo.git("switch", "-q", "-c", "dev", "origin/dev")
    repo.commit("ipad/App.swift", "let x = 1")
    repo.git("update-ref", "refs/remotes/origin/dev", "HEAD")
    repo.git("switch", "-q", "work")
    repo.git("merge", "-q", "--no-edit", "dev")
    assert planned(ci("refs/heads/claude/x", docs, repo.git("rev-parse", "HEAD"))) == {"checks"}


def test_moving_code_into_the_documents_still_tests_the_code(repo, ci):
    before = repo.commit("whiteboard/server.py", "x = 1\n" * 40)
    repo.git("update-ref", "refs/remotes/origin/dev", "HEAD")
    (repo.path / "docs").mkdir()
    repo.git("mv", "whiteboard/server.py", "docs/old-server.md")
    repo.git("commit", "-q", "-m", "Move it")
    assert "e2e" in planned(ci("refs/heads/claude/x", before, repo.git("rev-parse", "HEAD")))


def test_dev_still_compares_with_the_previous_push(repo, ci):
    code = repo.commit("whiteboard/server.py", "x = 1")
    docs = repo.commit("docs/a.md", "words")
    assert planned(ci("refs/heads/dev", code, docs)) == {"checks"}


def test_a_clone_too_shallow_to_reach_the_fork_runs_everything(repo, ci, tmp_path, capsys):
    before = repo.commit("docs/a.md", "words")
    head = repo.commit("docs/b.md", "words")
    shallow = tmp_path / "shallow"
    repo.git("clone", "-q", "--depth=2", "--branch=work", repo.path.as_uri(), str(shallow))
    # dev 的提交在，和分支之间的历史不在；这次推送的前后两个提交都在，只比它们会算成只改了文档
    repo.git("branch", "dev", "origin/dev")
    subprocess.run(
        ["git", "fetch", "-q", "--depth=1", "origin", "dev:refs/remotes/origin/dev"], cwd=shallow, check=True
    )
    assert planned(ci("refs/heads/claude/x", before, head, root=shallow)) == ALL
    assert "::warning::git merge-base" in capsys.readouterr().err


def test_without_origin_dev_everything_runs(repo, ci):
    before = repo.commit("docs/a.md", "words")
    head = repo.commit("docs/b.md", "words")
    repo.git("update-ref", "-d", "refs/remotes/origin/dev")
    assert planned(ci("refs/heads/claude/x", before, head)) == ALL


# ---------------------------------------------------------------- checks completed：该跑的都跑了


def needs(outputs, **results):
    """ci.yml 里 toJSON(needs) 的样子：计划要跑的都通过了，其余 skipped；``results`` 改掉其中几个。"""
    table = {job: {"result": "success" if outputs[job] == "true" else "skipped", "outputs": {}} for job in ALL}
    table["plan"] = {"result": "success", "outputs": outputs}
    table["updates"] = table["release"] = {"result": "skipped", "outputs": {}}
    for job, result in results.items():
        table[job] = {"result": result, "outputs": table[job]["outputs"]}
    return table


def outputs_of(ref, changed, message="", event="push"):
    return {**ci_plan.plan(event, ref, changed, message).outputs(), **ci_plan.versions(ref, NOW, "1.3.0")}


BRANCH = "refs/heads/claude/x"


def test_the_summary_passes_when_everything_planned_passed():
    assert ci_plan.problems(needs(outputs_of(BRANCH, ["docs/a.md"]))) == []
    assert ci_plan.problems(needs(outputs_of(BRANCH, ["whiteboard/server.py"]))) == []


@pytest.mark.parametrize("result", ["skipped", "cancelled", "failure"])
def test_a_planned_job_that_did_not_pass_turns_the_summary_red(result):
    found = ci_plan.problems(needs(outputs_of(BRANCH, ["whiteboard/server.py"]), e2e=result))
    assert len(found) == 1 and "e2e" in found[0] and result in found[0]


@pytest.mark.parametrize("result", ["cancelled", "failure"])
def test_a_plan_that_did_not_finish_turns_the_summary_red(result):
    nothing = {job: {"result": "skipped", "outputs": {}} for job in (*ALL, "updates", "release")}
    assert ci_plan.problems({**nothing, "plan": {"result": result, "outputs": {}}})
    # plan 自己绿了，却没有写出计划
    assert ci_plan.problems({**nothing, "plan": {"result": "success", "outputs": {}}})


def test_the_ipad_shell_counts_when_packaging_built_it():
    outputs = outputs_of(BRANCH, ["packaging/x.py"])
    assert ci_plan.problems(needs(outputs, ipad="skipped")) == []
    assert ci_plan.problems(needs(outputs, ipad="skipped", package="skipped"))
    assert ci_plan.problems(needs(outputs_of(BRANCH, ["ipad/App.swift"]), ipad="skipped"))


def test_alphas_and_releases_are_packaged_by_the_job_that_publishes():
    """和 2026-12-23 发 v1.3.0 的那次运行一样：package、ipad 都是 skipped，打包在 updates 里。"""
    alpha = outputs_of("refs/heads/dev", ["whiteboard/server.py"], "[alpha]")
    assert ci_plan.problems(needs(alpha, package="skipped", ipad="skipped", updates="success")) == []
    assert ci_plan.problems(needs(alpha, package="skipped", ipad="skipped"))
    tag = outputs_of("refs/tags/v1.3.0", None, event="workflow_dispatch")
    published = {"package": "skipped", "ipad": "skipped", "updates": "success"}
    assert ci_plan.problems(needs(tag, **published, release="success")) == []
    assert ci_plan.problems(needs(tag, **published))


def test_republishing_only_deploys_again_and_only_from_dev():
    result = ci_plan.plan("workflow_dispatch", "refs/heads/dev", None, "", "all", "51701515945")
    assert result.jobs == {"checks"} and result.publish == "republish"
    outputs = {**result.outputs(), **ci_plan.versions("refs/heads/dev", NOW, "1.3.0")}
    assert ci_plan.problems(needs(outputs, updates="success")) == []
    assert ci_plan.problems(needs(outputs))  # updates 没跑就是没发
    for event, ref, run in (
        ("workflow_dispatch", BRANCH, "1"),
        ("workflow_dispatch", "refs/tags/v1.3.0", "1"),
        ("push", "refs/heads/dev", "1"),
        ("workflow_dispatch", "refs/heads/dev", "1; rm"),
    ):
        with pytest.raises(ValueError):
            ci_plan.plan(event, ref, None, "", "all", run)


def test_a_commit_message_cannot_hide_the_jobs_the_branch_needs():
    result = ci_plan.plan("push", BRANCH, ["whiteboard/server.py"], "Try it [ci: unit]")
    assert result.jobs == {"checks", "unit"} and result.left_out == {"e2e", "webkit"}
    found = ci_plan.problems(needs(outputs_of(BRANCH, ["whiteboard/server.py"], "Try it [ci: unit]")))
    assert len(found) == 1 and "e2e,webkit" in found[0]
    # 拿不到改动列表时按「什么都该跑」算
    assert ci_plan.plan("push", BRANCH, None, "[ci: unit]").left_out == ALL - {"checks", "unit"}
    assert ci_plan.plan("push", BRANCH, ["whiteboard/server.py"], "[ci: all]").left_out == set()
    # 手动运行和 dev 上挑了什么就算什么，和以前一样
    assert ci_plan.plan("workflow_dispatch", BRANCH, None, "", "unit").left_out == set()
    assert ci_plan.plan("push", "refs/heads/dev", ["whiteboard/server.py"], "[ci: unit]").left_out == set()


def test_verify_exits_with_an_error_and_says_which_job(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    good = outputs_of(BRANCH, ["whiteboard/server.py"])
    monkeypatch.setenv("NEEDS", json.dumps(needs(good)))
    assert ci_plan.main(["--verify"]) == 0
    monkeypatch.setenv("NEEDS", json.dumps(needs(good, webkit="skipped")))
    assert ci_plan.main(["--verify"]) == 1
    assert "::error::webkit" in capsys.readouterr().out
    assert "webkit" in (tmp_path / "summary.md").read_text("utf-8")


def workflow_jobs():
    """ci.yml 里每个 job 的那一段文字。"""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  (\w+):\n", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_the_summary_job_waits_for_every_job_and_sees_the_whole_plan():
    blocks = workflow_jobs()
    waits = set(re.search(r"needs: \[([^\]]+)\]", blocks["completed"])[1].split(", "))
    assert waits == set(blocks) - {"completed"}
    assert "if: always()" in blocks["completed"] and "name: checks completed" in blocks["completed"]
    for key in outputs_of(BRANCH, ["docs/a.md"]):
        assert f"{key}: ${{{{ steps.plan.outputs.{key} }}}}" in blocks["plan"], key


def test_publishing_does_not_depend_on_the_summary_job():
    blocks = workflow_jobs()
    assert "completed" not in blocks["updates"] and "completed" not in blocks["release"]
