#!/usr/bin/env bash
# 取回 ci.yml 某次运行里签好名的 Pages 站点，准备再部署一遍（docs/design/ci-and-updates.zh-CN.md 第 3.3 节）。
# 用法：fetch_pages.sh <运行编号> <站点> <目录>。只在 ci.yml 的 updates 里用，要有 GH_TOKEN。
set -euo pipefail
run=$1 site=$2 folder=$3
[[ $run =~ ^[0-9]+$ ]] || { echo "::error::运行编号不对：$run"; exit 1; }
# github-pages-* 只有 updates 会上传，它要等所有测试都过、签名核对过
from="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$run" --jq '"\(.path) \(.head_branch)"')"
case "$from" in
  ".github/workflows/ci.yml dev" | ".github/workflows/ci.yml v"*) ;;
  *) echo "::error::运行 $run 不是 dev 或正式版标签上的 ci.yml：$from"; exit 1 ;;
esac
name="$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$run/artifacts?per_page=100" \
  --jq '[.artifacts[] | select((.name | startswith("github-pages-")) and (.expired | not))] | sort_by(.id) | last | .name // ""')"
[ -n "$name" ] || { echo "::error::运行 $run 里没有 Pages 包（只保留 1 天）"; exit 1; }
gh run download "$run" --repo "$GITHUB_REPOSITORY" --name "$name" --dir pages
mkdir -p "$folder"
tar -xf pages/artifact.tar -C "$folder"
python3 packaging/appcast.py ahead "$site" "$folder"
