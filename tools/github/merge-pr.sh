#!/bin/bash
# 开 PR 到 dev 并合并：tools/github/merge-pr.sh <claude/ 后面的分支名> <标题> <PR 正文文件> <合并说明文件>
# CI 不是全绿、合并后的内容和 CI 测过的不一样、有界面变了而 PR 正文里没说明，都不合并。
# 不靠 set -e：有的 agent 环境里它不起作用，2026-12-23 有一次没全绿就合了
set -u
R=repos/Maimai-l/white-board; branch=$1; title=$2; body=$3; message=$4
die() { echo "没有合并：$1"; exit 1; }
[ -s "$body" ] && [ -s "$message" ] || die "PR 正文或合并说明是空的"
git fetch -q origin || die "取不到代码"
sha=$(git rev-parse --verify -q "origin/claude/$branch") || die "没有分支 claude/$branch"
# 几条分支叠在一起依次合并时，后面的不用再并一次 dev：内容相同就算测过
[ "$(git merge-tree --write-tree origin/dev "$sha")" = "$(git rev-parse "$sha^{tree}")" ] || die "先并入最新的 dev，推上去重新跑 CI"
jobs=$(gh api "$R/commits/$sha/check-runs?per_page=100&filter=latest" --jq '.check_runs[]|select(.name|IN("replay","core","app")|not)|"\(.name)=\(.conclusion // .status)"' | sort -u) || die "查不到 CI"
# 同一个提交可能有两次运行，其中一次全部跳过也是绿的：有一个 job 没跑完或没过就不算
grep -qx "checks completed=success" <<<"$jobs" && ! grep -vqE "=(success|skipped)$" <<<"$jobs" || die "CI 不是全绿：$(paste -sd' ' <<<"$jobs")"
# 跑过浏览器测试的，界面截图要和 dev 的比过。dev 上还没有这个工具时（第一次合进去）没有旧截图可比
if grep -qx "e2e (1/3)=success" <<<"$jobs" && git cat-file -e origin/dev:tools/compare_screens.py 2>/dev/null; then
  out="${TMPDIR:-/tmp}/screens-$branch"
  bash "$(dirname "$0")/compare-screens.sh" "$sha" "$out" "$body" ||
    die "界面有变化没说明，或者没法比：把 $out/sheet-*.png 挨张看过，每处在 PR 正文里写一行 - \`截图名\`：为什么变"
fi
number=$(gh api -X POST "$R/pulls" -f title="$title" -f head="claude/$branch" -f base=dev -F body=@"$body" --jq .number) || die "开不了 PR"
sleep 5
gh api -X PUT "$R/pulls/$number/merge" -f merge_method=merge -f sha="$sha" -F commit_message=@"$message" \
  -f commit_title="Merge pull request #$number from Maimai-l/claude/$branch" --jq '"\(.merged) \(.sha)"' || die "PR $number 合并失败"
echo "PR $number"
