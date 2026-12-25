#!/usr/bin/env python3
"""stable 更新之后打 vX.Y.Z 标签，并在标签上启动 ci.yml（.github/workflows/release-tag.yml 调用）。

打标签之前核对五件事，有一件不对就失败，什么都不改：

- 版本号是正式版的写法（X.Y.Z）；
- CHANGELOG.md 里这个版本的一节写了日期，changelog.d/ 里没有没收的条目；
- 这个提交在 dev 上的那次 ci.yml 是全绿的；热修复直接从 stable 拉分支，认 claude/hotfix-X.Y.Z 上的那次；
- 这个版本的标签还没有指向别的提交（也就是忘了改版本号）；
- 这个提交没有部署过更新（发过 alpha）：GitHub Pages 对同一个提交的第二次部署报成功却不换内容，1.3.3 因此没发出去。

标签已经指向这个提交时不再打；它的 ci.yml 没启动过才补启动，所以失败后可以直接重跑。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))
import changelog  # noqa: E402
import ci_plan  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = "ci.yml"


def problems(version: str, text: str, leftover: Sequence[str]) -> List[str]:
    """仓库里的文件还不能发版的原因；空列表表示可以。"""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return [f"版本号 {version} 不是正式版的写法 X.Y.Z"]
    found = []
    if not re.search(rf"^## {re.escape(version)} \(\d{{4}}-\d{{2}}-\d{{2}}\)$", text, re.M):
        found.append(f"CHANGELOG.md 里没有写了日期的 {version} 一节")
    if leftover:
        found.append(f"还没收进 CHANGELOG.md：{', '.join(leftover)}")
    return found


def gh(*args: str) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} 失败：{(result.stderr or result.stdout).strip()}")
    return result.stdout


def release(version: str, sha: str, repo: str, call: Callable[..., str] = gh) -> str:
    """打标签并启动 ci.yml，返回做了什么。不能发时抛 RuntimeError。"""
    tag = f"v{version}"
    # 按前缀列出，没有时是空列表：不用从 404 里猜「没有」还是「请求失败」
    refs = json.loads(call("api", f"repos/{repo}/git/matching-refs/tags/{tag}"))
    exists = any(ref["ref"] == f"refs/tags/{tag}" for ref in refs)
    runs = f"repos/{repo}/actions/workflows/{WORKFLOW}/runs"
    if exists:
        # 带说明的标签指向标签对象，按提交查才是它最终指向的提交
        tagged = json.loads(call("api", f"repos/{repo}/commits/{tag}"))["sha"]
        if tagged != sha:
            raise RuntimeError(f"{tag} 已经指向 {tagged[:7]}，不是 {sha[:7]}：先在 dev 上改版本号")
        if json.loads(call("api", f"{runs}?branch={tag}&per_page=1"))["total_count"]:
            return f"{tag} 已经打过，{WORKFLOW} 也启动过，不重复"
    else:
        states = {}
        for branch in ("dev", f"claude/hotfix-{version}"):
            tested = json.loads(call("api", f"{runs}?branch={branch}&head_sha={sha}&per_page=1"))["workflow_runs"]
            states[branch] = tested[0]["conclusion"] or tested[0]["status"] if tested else "没有运行"
        if "success" not in states.values():
            seen = "，".join(f"{branch}：{state}" for branch, state in states.items())
            raise RuntimeError(f"{sha[:7]} 的 {WORKFLOW} 不是全绿（{seen}）：等它通过再重跑这一步")
        deployments = f"repos/{repo}/deployments"
        for deployment in json.loads(call("api", f"{deployments}?environment=github-pages&sha={sha}&per_page=100")):
            statuses = json.loads(call("api", f"{deployments}/{deployment['id']}/statuses?per_page=100"))
            if any(status["state"] in ("success", "inactive") for status in statuses):
                raise RuntimeError(
                    f"{sha[:7]} 已经部署过更新（{deployment['ref']}），再部署一次 Pages 不会换内容："
                    "在它后面加一个提交（例如写好日期的更新日志）再发"
                )
        call("api", "-X", "POST", f"repos/{repo}/git/refs", "-f", f"ref=refs/tags/{tag}", "-f", f"sha={sha}")
    call("api", "-X", "POST", f"repos/{repo}/actions/workflows/{WORKFLOW}/dispatches", "-f", f"ref={tag}")
    return f"{tag} → {sha[:7]}，已在标签上启动 {WORKFLOW}"


def main(root: Path = ROOT, call: Optional[Callable[..., str]] = None) -> int:
    version = ci_plan.source_version(root)
    leftover = [path.name for path in changelog.fragments(root)]
    found = problems(version, (root / "CHANGELOG.md").read_text("utf-8"), leftover)
    if not found:
        try:
            done = release(version, os.environ["GITHUB_SHA"], os.environ["GITHUB_REPOSITORY"], call or gh)
        except RuntimeError as exc:
            found = [str(exc)]
    for problem in found:
        print(f"::error::没有发版：{problem}")
    if found:
        return 1
    print(done)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write(f"{done}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
