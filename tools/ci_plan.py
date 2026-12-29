#!/usr/bin/env python3
"""CI 的决策点：这次运行跑哪些 job、版本号是什么、要不要发布更新。

规则见 docs/design/ci-and-updates.zh-CN.md 第 2.1 节。``plan()`` 是纯函数，
规则的白盒测试在 tests/test_ci_plan.py；``main()`` 只负责从 GitHub Actions 的
环境里收集输入，再把结果写进 $GITHUB_OUTPUT 和运行摘要。

本地看某次改动会跑什么：

    python tools/ci_plan.py --dry-run --changed whiteboard/app.py docs/sketch.md

ci.yml 最后的「checks completed」用 ``--verify`` 核对：该跑的 job 是不是都真的跑了、都通过了。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

ROOT = Path(__file__).resolve().parents[1]

JOBS = ("checks", "unit", "e2e", "webkit", "js", "inksync", "ipad", "window", "package", "extension")
ALL = frozenset(JOBS)

# 工作分支上改了应用代码只跑测试；打包演练只在改了打包相关的文件时跑（PACKAGING）。
# 发 alpha 和 tag 总是全部都跑，打包坏了在发 alpha 的那次运行里发现。
APP = {"unit", "e2e", "webkit"}
WEB = APP | {"js"}
PACKAGING = APP | {"package", "window"}
# 合进 dev 时只要动了代码，就把这些 job 全跑一遍：几个分支各自是绿的，合在一起不一定。
# 不带 window：GitHub 的 macOS 机器常常排不上，等满 15 分钟就被取消。真正的 Mac 窗口在改到它的分支上、
# 发 alpha 和打标签时开，没开过的不会发出去
MERGED = WEB | {"inksync", "extension"}

# 正式版的标签指向的提交，这些 job 已经在它的分支上通过了就不再跑一遍（``passed_jobs``）。checks 在标签上还要
# 多查一步更新日志，打包在 updates 里做，都照旧跑
REUSABLE = frozenset({"unit", "e2e", "webkit", "js", "inksync", "window", "extension"})
E2E_PARTS = 3  # ci.yml 里 e2e 分成几份
LOOK_BACK = 10  # 往前最多看几个提交

# 按顺序匹配，每个文件取第一条命中的规则。前缀以 / 结尾的是目录。
RULES: Sequence[tuple] = (
    # 单独的几套，不是 ci.yml 的 job：改了它们，自己会跑，这里不用跟着全跑
    (
        tuple(
            f".github/workflows/{name}.yml"
            for name in ("ipad-offline", "kernel", "native-canvas", "release-tag", "test-audit")
        ),
        {"unit"},
    ),
    # 改了 CI 自己：什么都要跑一遍，才知道新的 CI 是对的
    (
        (
            ".github/",
            "tools/ci_plan.py",
            "tools/ci_summary.py",
            "Makefile",
            "requirements-test.txt",
            "requirements-test.lock",
        ),
        ALL,
    ),
    (("ipad/",), {"ipad"}),
    # 内核编译进 iPad 外壳；它自己的测试在 kernel.yml 里
    (("kernel/src/", "kernel/include/", "kernel/Cargo.toml", "kernel/Cargo.lock"), {"ipad"}),
    (("kernel/",), set()),
    (("packages/inksync/inksync/web/",), WEB | {"inksync"}),
    (("packages/inksync/",), APP | {"inksync"}),
    (("whiteboard/web/",), WEB),
    # Mac 窗口、菜单、Sparkle、打包进应用的资源：这些改了，打出来的应用可能就起不来
    (
        (
            "run.py",
            "whiteboard/app.py",
            "whiteboard/appmenu.py",
            "whiteboard/titlebar.py",
            "whiteboard/sparkle.py",
            "whiteboard/resources.py",
            "whiteboard/ipadshell.py",
            "whiteboard/runner.py",
            "whiteboard/__init__.py",
        ),
        PACKAGING,
    ),
    (("whiteboard/",), APP),
    (("tests/js/",), {"js"}),
    (("tests/",), {"unit", "e2e", "webkit"}),
    (("packaging/", "requirements.txt", "requirements-package.txt", "requirements.lock"), {"unit", "package"}),
    (("extensions/",), {"extension", "e2e"}),
    (("examples/", "tools/"), {"unit"}),
    (("docs/",), set()),
)

# 不影响任何构建和测试的文件：只要 checks（CHANGELOG 的格式也在 checks 里查）
DOC_SUFFIXES = (".md", ".txt", ".command")
# ruff.toml 只影响 ruff check / ruff format --check，它们在 checks 里
DOC_FILES = {".gitignore", ".gitattributes", "LICENSE", "ruff.toml", ".git-blame-ignore-revs"}

# 合并到 dev 的提交说明里写 [alpha] 才打包并发布（CLAUDE.md「分支和发布」）
ALPHA_RE = re.compile(r"\[alpha\]", re.I)
FAILED = ("failure", "cancelled")  # GitHub 给 job 的结果：success、failure、cancelled、skipped
MESSAGE_RE = re.compile(r"\[ci:\s*([a-z0-9,\s]+)\]", re.I)


@dataclass
class Plan:
    jobs: Set[str]
    publish: str  # alpha | stable | republish | dry-run | none
    reasons: List[str] = field(default_factory=list)
    # 按改动该跑、却被提交说明里的 [ci: …] 排除掉的 job（只在工作分支上算）：--verify 会因此变红
    left_out: Set[str] = field(default_factory=set)

    def outputs(self) -> Dict[str, str]:
        out = {job: "true" if job in self.jobs else "false" for job in JOBS}
        out["publish"] = self.publish
        out["left_out"] = ",".join(job for job in JOBS if job in self.left_out)
        return out


def is_work_branch(event: str, ref: str) -> bool:
    """推到工作分支（不是 dev、stable，也不是标签或手动运行）。"""
    return event == "push" and ref.startswith("refs/heads/") and ref not in ("refs/heads/dev", "refs/heads/stable")


def jobs_for_file(path: str) -> Set[str]:
    """一个改动的文件需要哪些 job（不含总是要跑的 checks）。认不出的路径跑全部。"""
    if path in DOC_FILES or (path.endswith(DOC_SUFFIXES) and not path.startswith("requirements")):
        return set()
    for prefixes, jobs in RULES:
        for prefix in prefixes:
            if path == prefix or (prefix.endswith("/") and path.startswith(prefix)):
                return set(jobs)
    return set(ALL)


def jobs_for_files(files: Iterable[str], reasons: List[str]) -> Set[str]:
    """一组改动的文件需要哪些 job；``reasons`` 里记下每个 job 是哪个文件带进来的。"""
    jobs: Set[str] = set()
    for path in files:
        needed = jobs_for_file(path)
        if needed - jobs:
            reasons.append(f"`{path}` → {', '.join(sorted(needed - jobs))}")
        jobs |= needed
    return jobs


def with_implied(jobs: Set[str]) -> Set[str]:
    """补上总是要跑的 checks，和打包时要带的同版本 iPad 外壳。"""
    return jobs | {"checks"} | ({"ipad"} if "package" in jobs else set())


def parse_job_list(text: str) -> Optional[Set[str]]:
    """``"e2e, webkit"`` → {"e2e", "webkit"}；``"all"`` → 全部；空 → None。名字不认识就报错。"""
    names = {part.strip().lower() for part in text.split(",") if part.strip()}
    if not names:
        return None
    if "all" in names:
        return set(ALL)
    unknown = names - ALL
    if unknown:
        raise ValueError(f"不认识的 job：{', '.join(sorted(unknown))}（可选：{', '.join(JOBS)}, all）")
    return names


def passed_jobs(check_runs: Iterable[Mapping[str, Any]]) -> Set[str]:
    """一个提交上已经通过的 job，按 GitHub 的检查记录算：至少成功过一次，而且没有失败、取消、还在跑的。

    e2e 要三份都过才算。只认 GitHub Actions 自己写的记录，别的来源写的同名记录不算。
    """
    results: Dict[str, Set[str]] = {}
    for run in check_runs:
        if (run.get("app") or {}).get("slug") == "github-actions" and run.get("conclusion") != "skipped":
            results.setdefault(run["name"], set()).add(run.get("conclusion") or "running")
    good = {name for name, seen in results.items() if seen == {"success"}}
    if {f"e2e ({part}/{E2E_PARTS})" for part in range(1, E2E_PARTS + 1)} <= good:
        good.add("e2e")
    return good & REUSABLE


def tried_jobs(check_runs: Iterable[Mapping[str, Any]]) -> Set[str]:
    """一个提交上跑过的 job，不管结果（跳过的不算）。"""
    names = {
        "e2e" if run["name"].startswith("e2e (") else run["name"]
        for run in check_runs
        if (run.get("app") or {}).get("slug") == "github-actions" and run.get("conclusion") != "skipped"
    }
    return names & REUSABLE


def passed_before(commits: Iterable[str], runs_on, changed_since) -> Set[str]:
    """正式版的提交不用再跑的 job：它自己通过的，或者前面的提交通过、之后的改动和这个 job 无关的。

    发版前的最后一个提交往往只写更新日志，``dev`` 上它的测试都跳过了，通过的记录在前一个提交上。

    ``commits`` 从正式版的提交开始，由新到旧；``runs_on(提交)`` 是它的检查记录；``changed_since(提交)`` 是从它到
    正式版改了哪些文件，拿不到是 None。每个 job 只看离得最近的那次结果：近的没过，更早通过的不算。
    """
    passed: Set[str] = set()
    left = set(REUSABLE)
    for commit in commits:
        files = changed_since(commit)
        if files is None:
            break
        left -= jobs_for_files(files, [])
        if not left:
            break
        runs = list(runs_on(commit))
        passed |= passed_jobs(runs) & left
        left -= tried_jobs(runs)
    return passed


def plan(
    event: str,
    ref: str,
    changed: Optional[Iterable[str]],
    message: str = "",
    jobs_input: str = "",
    republish: str = "",
    passed: Iterable[str] = (),
) -> Plan:
    """决定跑哪些 job。``changed`` 为 None 表示拿不到改动列表（比如浅克隆里找不到分叉点）。

    ``passed`` 是已经通过、不用再跑的 job（``passed_before``），只有标签用它。
    """
    if republish.strip():
        # 那次运行已经过了完整门禁、签好了名，这里只把同样的内容再部署一遍
        if event != "workflow_dispatch" or ref != "refs/heads/dev" or not re.fullmatch(r"[0-9]+", republish.strip()):
            raise ValueError("republish 只能在 dev 上手动运行时用，填一次运行的编号")
        reasons = [f"手动运行：把运行 {republish.strip()} 的更新再部署一遍"]
        return Plan(jobs=with_implied(set()), publish="republish", reasons=reasons)
    reasons: List[str] = []
    left_out: Set[str] = set()
    is_tag = ref.startswith("refs/tags/v")
    is_dev = event == "push" and ref == "refs/heads/dev"
    is_alpha = is_dev and bool(ALPHA_RE.search(message or ""))

    if is_tag or is_alpha:
        jobs = set(ALL)
        reasons.append("tag：正式版要过完整门禁" if is_tag else "dev 上标了 [alpha]：要过完整门禁再发布")
    elif event == "workflow_dispatch" and parse_job_list(jobs_input or "all") is not None:
        jobs = parse_job_list(jobs_input or "all")
        reasons.append(f"手动运行：{jobs_input or 'all'}")
    elif MESSAGE_RE.search(message or ""):
        jobs = parse_job_list(MESSAGE_RE.search(message).group(1)) or set()
        reasons.append(f"提交说明指定：{MESSAGE_RE.search(message).group(0)}")
        if is_work_branch(event, ref):
            needed = set(ALL) if changed is None else jobs_for_files(changed, [])
            left_out = with_implied(needed) - with_implied(jobs)
    elif changed is None:
        jobs = set(ALL)
        reasons.append("拿不到改动列表：全部")
    else:
        files = list(changed)
        jobs = jobs_for_files(files, reasons)
        if not files:
            reasons.append("没有改动的文件")
        if is_dev and jobs:
            jobs |= MERGED
            reasons.append("dev：合在一起的代码再测一遍（没有标 [alpha]，不发布）")

    jobs = with_implied(jobs)

    if is_tag:
        done = jobs & set(passed) & REUSABLE
        jobs -= done
        if done:
            reasons.append(f"这份代码已经通过，不再跑一遍：{', '.join(sorted(done))}")
        # 预发布 tag（v1.3.0-rc.1）和以前一样不推给所有用户：只进 alpha 通道
        publish = "alpha" if "-" in ref else "stable"
    elif is_alpha:
        publish = "alpha"
    elif "package" in jobs:
        publish = "dry-run"
    else:
        publish = "none"
    return Plan(jobs=jobs, publish=publish, reasons=reasons, left_out=left_out)


def problems(needs: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """这次运行为什么不能算通过；空列表表示该跑的都跑了、都通过了。

    ``needs`` 是 ci.yml 里 ``toJSON(needs)``：每个 job 的 ``result``，和 plan 的 ``outputs``。
    GitHub 把 skipped 当成通过，所以「计划要跑、实际没跑」要在这里自己查。
    """
    decided = needs["plan"].get("outputs") or {}
    found = [f"{job} 的结果是 {info['result']}" for job, info in needs.items() if info["result"] in FAILED]
    if needs["plan"]["result"] != "success":
        return found or [f"plan 的结果是 {needs['plan']['result']}"]

    passed = {job for job, info in needs.items() if info["result"] == "success"}
    publishing = decided.get("publish") in ("alpha", "stable")
    # 打包时在同一台 macOS 机器上编译 iPad 外壳；发布时打包在 updates 里做
    stand_ins = {"ipad": {"package"} | ({"updates"} if publishing else set())}
    stand_ins["package"] = {"updates"} if publishing else set()
    for job in JOBS:
        wanted = decided.get(job)
        if wanted not in ("true", "false"):
            found.append(f"plan 没有说 {job} 要不要跑")
        elif wanted == "true" and not passed & ({job} | stand_ins.get(job, set())):
            if needs[job]["result"] not in FAILED:
                found.append(f"{job} 该跑却没跑（{needs[job]['result']}）")
    if (publishing or decided.get("publish") == "republish") and needs["updates"]["result"] == "skipped":
        found.append("updates 该发布却没跑（skipped）")
    if publishing and decided.get("channel") == "stable" and needs["release"]["result"] == "skipped":
        found.append("release 该跑却没跑（skipped）")
    if decided.get("left_out"):
        found.append(
            f"提交说明里的 [ci: …] 排除了按改动该跑的 {decided['left_out']}：推一个不带它的提交，或写 [ci: all]"
        )
    return found


# ---------------------------------------------------------------- 版本号


def source_version(root: Path = ROOT) -> str:
    text = (root / "whiteboard" / "__init__.py").read_text("utf-8")
    match = re.search(r'^__version__ = "([^"]+)"', text, re.M)
    if not match:
        raise SystemExit("whiteboard/__init__.py 里没有 __version__")
    return match.group(1)


def versions(ref: str, now: _dt.datetime, base: str) -> Dict[str, str]:
    """版本号（第 3.2 节）。build 是构建时间，Sparkle 只比它；version 是给人看的。"""
    build = now.strftime("%Y%m%d.%H%M%S")
    if ref.startswith("refs/tags/v"):
        version = ref[len("refs/tags/v") :]
        channel = "stable"
    else:
        version = f"{base.split('-', 1)[0]}-alpha.{build}"
        channel = "alpha"
    marketing = re.sub(r"[^0-9.].*$", "", version) or "0.0.0"
    return {"version": version, "marketing": marketing, "build": build, "channel": channel}


def pages_site(repository: str) -> str:
    """GitHub Pages 的地址：appcast 和更新包都放在这里。主机名用小写。"""
    owner, _, name = repository.partition("/")
    return f"https://{owner.lower()}.github.io/{name}"


# ---------------------------------------------------------------- 在 Actions 里运行


def git_changed(base: str, head: str, *options: str) -> Optional[List[str]]:
    if not base or set(base) == {"0"}:
        return None
    result = subprocess.run(
        ["git", "diff", "--name-only", *options, base, head], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"::warning::git diff {base} {head} 失败：{result.stderr.strip()}", file=sys.stderr)
        return None
    return [line for line in result.stdout.splitlines() if line]


def changed_files(event: str, ref: str, before: str, sha: str) -> Optional[List[str]]:
    """这次运行要按哪些文件挑 job；None 表示拿不到（plan 会跑全部）。

    工作分支上每次推送都和 dev 的分叉点比，也就是整个分支改了什么。只比这一次推送的话，先推代码、
    再推文档，后一次只跑 checks，前一次又被它取消，代码从来没测过却是绿的。
    """
    if is_work_branch(event, ref):
        # --no-renames：改名时两头的路径都要算，不然把代码挪进 docs/ 看着像只改了文档
        return git_changed(merge_base("origin/dev", sha), sha, "--no-renames")
    if (not before or set(before) == {"0"}) and ref.startswith("refs/heads/") and ref != "refs/heads/dev":
        before = merge_base("origin/dev", sha) or before
    return git_changed(before, sha)


def check_runs(repository: str, sha: str) -> List[Dict[str, Any]]:
    """这个提交上的检查记录；拿不到就返回空的（那就全部再跑一遍），并记一行警告。"""
    path = f"repos/{repository}/commits/{sha}/check-runs?per_page=100"
    try:
        result = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            raise ValueError(result.stderr.strip())
        found = json.loads(result.stdout)
        if found["total_count"] > len(found["check_runs"]):
            raise ValueError(f"有 {found['total_count']} 条记录，一页放不下")
        return found["check_runs"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        print(f"::warning::拿不到 {sha} 的检查记录，全部再跑一遍：{exc}", file=sys.stderr)
        return []


def lately(sha: str) -> List[str]:
    """``sha`` 和它前面的几个提交，由新到旧，合并提交只沿第一个父提交走。拿不到就只有它自己，并记一行警告。"""
    result = subprocess.run(
        ["git", "rev-list", "--first-parent", f"--max-count={LOOK_BACK}", sha], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"::warning::git rev-list {sha} 失败：{result.stderr.strip()}", file=sys.stderr)
        return [sha]
    return result.stdout.split()


def merge_base(a: str, b: str) -> str:
    """两个提交的分叉点；拿不到（例如没有 origin/dev）返回空串并记一行警告。"""
    result = subprocess.run(["git", "merge-base", a, b], cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"::warning::git merge-base {a} {b} 失败：{result.stderr.strip()}", file=sys.stderr)
        return ""
    return result.stdout.strip()


def summary(result: Plan, info: Dict[str, str]) -> str:
    lines = ["## 本次运行的计划", ""]
    lines.append("| job | 跑 |")
    lines.append("| --- | --- |")
    for job in JOBS:
        lines.append(f"| {job} | {'✓' if job in result.jobs else '—'} |")
    lines += ["", f"发布：**{result.publish}**　版本：`{info['version']}`（build `{info['build']}`）", ""]
    if result.reasons:
        lines += ["原因：", ""] + [f"- {reason}" for reason in result.reasons[:40]]
        if len(result.reasons) > 40:
            lines.append(f"- ……另外 {len(result.reasons) - 40} 条")
    if result.left_out:
        lines += [
            "",
            f"**按改动还该跑、被提交说明排除的：{', '.join(sorted(result.left_out))}**（checks completed 会是红的）",
        ]
    return "\n".join(lines) + "\n"


def verify(needs: Mapping[str, Mapping[str, Any]]) -> int:
    """ci.yml 的「checks completed」：有该跑没跑、没通过的就失败，并写明是哪几个。"""
    found = problems(needs)
    for problem in found:
        print(f"::error::{problem}")
    text = "\n".join(f"- {problem}" for problem in found) or "该跑的 job 都跑了，都通过了。"
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(f"## checks completed\n\n{text}\n")
    return 1 if found else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--dry-run", action="store_true", help="只打印，不写 GITHUB_OUTPUT")
    parser.add_argument("--changed", nargs="*", help="直接给出改动的文件（本地试规则用）")
    parser.add_argument("--verify", action="store_true", help="核对环境变量 NEEDS（toJSON(needs)）里的结果")
    args = parser.parse_args(argv)
    if args.verify:
        return verify(json.loads(os.environ["NEEDS"]))

    env = os.environ
    event = env.get("EVENT", "push")
    ref = env.get("REF", "refs/heads/local")
    if args.changed is not None:
        changed: Optional[List[str]] = args.changed
    elif event == "pull_request":
        changed = git_changed(env.get("BASE", ""), env.get("SHA", "HEAD"))
    else:
        changed = changed_files(event, ref, env.get("BEFORE", ""), env.get("SHA", "HEAD"))
    passed: Set[str] = set()
    if ref.startswith("refs/tags/v") and env.get("GITHUB_REPOSITORY"):
        sha = env.get("SHA", "")
        passed = passed_before(
            lately(sha),
            lambda commit: check_runs(env["GITHUB_REPOSITORY"], commit),
            lambda commit: [] if commit == sha else git_changed(commit, sha, "--no-renames"),
        )
    try:
        result = plan(
            event,
            ref,
            changed,
            env.get("MESSAGE", ""),
            env.get("JOBS_INPUT", ""),
            env.get("REPUBLISH", ""),
            passed,
        )
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    info = versions(ref, _dt.datetime.now(_dt.timezone.utc), source_version())
    info["site"] = pages_site(env.get("GITHUB_REPOSITORY", "owner/repo"))
    outputs = {**result.outputs(), **info}

    text = summary(result, info)
    if args.dry_run or not env.get("GITHUB_OUTPUT"):
        print(text)
        for key, value in outputs.items():
            print(f"{key}={value}")
        return 0
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        for key, value in outputs.items():
            handle.write(f"{key}={value}\n")
    if env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
