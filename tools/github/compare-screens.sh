#!/bin/bash
# 一个提交的界面和 dev 的比：tools/github/compare-screens.sh <完整的提交号> <输出目录> [<PR 正文文件>]
# 两边都用 CI 画的截图（同样的机器、同样的字体）。返回值和 compare_screens.py 一样；拿不到截图也算没法比（2）。
set -u
R=repos/Maimai-l/white-board; sha=$1; out=$2; claims=${3:-}
mkdir -p "$out"

# 取一个提交的截图放进目录：几份都要有。同一个提交跑过几次的，用最近一次
shots_of() {
  local commit=$1 folder=$2 run ids id
  for run in $(gh api "$R/actions/runs?head_sha=$commit&per_page=20" --jq '.workflow_runs[]|select(.name=="CI")|.id'); do
    ids=$(gh api "$R/actions/runs/$run/artifacts?per_page=100" --jq '.artifacts[]|select((.name|startswith("screens-")) and (.expired|not))|.id')
    [ -n "$ids" ] || continue
    rm -rf "$folder"; mkdir -p "$folder"
    for id in $ids; do
      gh api "$R/actions/artifacts/$id/zip" >"$out/part.zip" && unzip -qo "$out/part.zip" -d "$folder" || return 1
    done
    rm -f "$out/part.zip"
    return 0
  done
  return 1
}

shots_of "$sha" "$out/new" || { echo "$sha 没有界面截图，没法比"; exit 2; }
# 旧的：从分叉点往前找第一个有截图的提交。合并提交自己的运行可能还没跑完，合进来的那个分支内容相同，也行
base=$(git merge-base origin/dev "$sha")
[ "$base" = "$sha" ] && base=$(git rev-parse "$sha^")
for commit in $(git rev-list --first-parent -n 15 "$base"); do
  for one in "$commit" $(git rev-parse -q --verify "$commit^2"); do
    [ "$(git rev-parse "$one^{tree}")" = "$(git rev-parse "$commit^{tree}")" ] || continue
    if shots_of "$one" "$out/old"; then
      echo "旧的取自 $(git log -1 --format='%h %s' "$commit")"
      python3 "$(dirname "$0")/../compare_screens.py" "$out/old" "$out/new" "$out" ${claims:+"$claims"}
      exit
    fi
  done
done
echo "dev 最近 15 个提交都没有界面截图，没法比"; exit 2
