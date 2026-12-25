#!/bin/bash
# 开 PR 到 dev 并合并：tools/github/merge-pr.sh <claude/ 后面的分支名> <标题> <PR 正文文件> <合并说明文件>
# CI 不是全绿、合并后的内容和 CI 测过的不一样，都不合并。
# 不靠 set -e：有的 agent 环境里它不起作用，2026-12-23 有一次没全绿就合了
set -u
R=repos/Maimai-l/white-board; branch=$1; title=$2; body=$3; message=$4
die() { echo "没有合并：$1"; exit 1; }
[ -s "$body" ] && [ -s "$message" ] || die "PR 正文或合并说明是空的"
git fetch -q origin || die "取不到代码"
sha=$(git rev-parse --verify -q "origin/claude/$branch") || die "没有分支 claude/$branch"
# 几条分支叠在一起依次合并时，后面的不用再并一次 dev：内容相同就算测过
[ "$(git merge-tree --write-tree origin/dev "$sha")" = "$(git rev-parse "$sha^{tree}")" ] || die "先并入最新的 dev，推上去重新跑 CI"
jobs=$(gh api "$R/commits/$sha/check-runs?per_page=100&filter=latest" --jq '.check_runs[]|"\(.name)=\(.conclusion // .status)"' | sort -u) || die "查不到 CI"
grep -qx "checks completed=success" <<<"$jobs" || die "CI 不是全绿：$(paste -sd' ' <<<"$jobs")"
number=$(gh api -X POST "$R/pulls" -f title="$title" -f head="claude/$branch" -f base=dev -F body=@"$body" --jq .number) || die "开不了 PR"
sleep 5
gh api -X PUT "$R/pulls/$number/merge" -f merge_method=merge -f sha="$sha" -F commit_message=@"$message" \
  -f commit_title="Merge pull request #$number from Maimai-l/claude/$branch" --jq '"\(.merged) \(.sha)"' || die "PR $number 合并失败"
echo "PR $number"
