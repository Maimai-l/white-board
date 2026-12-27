#!/bin/bash
# 等一个提交的 CI 跑完，打印每个 job 的结果：tools/github/wait-ci.sh <完整的提交号>
# GitHub 没有空闲的 macOS 机器时 package、window、offline（发布时是 updates）会被取消，只剩它们没过就重跑，最多 7 次。放在后台跑。
# 分支上推了更新的提交就不重跑旧的。只看 ci.yml 和 ipad-offline.yml（offline）的 job：replay（test-audit.yml）、core 和 app（native-canvas.yml）不看。
set -u
R=repos/Maimai-l/white-board; sha=$1; tries=0
jobs_of() { gh api "$R/commits/$sha/check-runs?per_page=100&filter=latest" --jq '.check_runs[]|select(.name|IN("replay","core","app")|not)|"\(.name)=\(.conclusion // .status)"' | sort -u; }
# 两个分支指向同一个提交时有两次运行，一次可能全部跳过、很快就绿：每个 job 都有了结果才算，不只看「checks completed」
running() { grep -qE "=(queued|in_progress|waiting|pending|requested)$" <<<"$jobs"; }
sleep 40
for _ in $(seq 1 350); do
  jobs=$(jobs_of)
  if running; then sleep 20; continue; fi
  offline=$(grep -x "offline=cancelled" <<<"$jobs")
  if [ -z "$offline" ] && ! grep -qE "^checks completed=(failure|cancelled)$" <<<"$jobs" && grep -qx "checks completed=success" <<<"$jobs"; then break; fi
  if [ -n "$offline" ] || grep -qE "^checks completed=(failure|cancelled)$" <<<"$jobs"; then
    bad=$(grep -vE "=(success|skipped)$|^(package|updates|window|offline)=cancelled$|^checks completed=" <<<"$jobs")
    if [ -n "$bad" ] || [ $tries -ge 7 ] || ! grep -qxE "(package|updates|window|offline)=cancelled" <<<"$jobs"; then break; fi
    tries=$((tries + 1))
    # 每个工作流最近的一次运行里没过的
    read -r branch runs < <(gh api "$R/actions/runs?head_sha=$sha&event=push&per_page=20" --jq '[.workflow_runs|map(select(.name=="CI" or .name=="iPad 离线"))|group_by(.name)[]|max_by(.id)|select(.conclusion=="failure" or .conclusion=="cancelled")]|"\(.[0].head_branch) \(map(.id|tostring)|join(" "))"')
    # 分支上已经有更新的提交：重跑旧的会把新的那次取消（同一个分支一次只跑一个）
    newest=$(git ls-remote origin "refs/heads/$branch" | cut -f1)
    if [ "$branch" != dev ] && [ "$newest" != "$sha" ]; then echo "$branch 上已经有更新的提交 $newest，不再等"; break; fi
    for run in $runs; do gh api -X POST "$R/actions/runs/$run/rerun-failed-jobs" >/dev/null || echo "重跑不了 $run"; done
    sleep 60
  fi
  sleep 20
done
echo "$sha 重跑 $tries 次"; echo "$jobs"
! grep -vqE "=(success|skipped)$" <<<"$jobs" && grep -qx "checks completed=success" <<<"$jobs"
