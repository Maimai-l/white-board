---
name: ship
description: 把做好的工作分支合进 dev，需要时发一个 alpha，确认真的发出去，再回写需求池。分支上的活做完、或者攒够一批要发 alpha 时用。
---

# 合并和发 alpha

`R=repos/Maimai-l/white-board`，GitHub 只用 `gh api`。

## 合并（每个分支都做）

1. 把最新的 `origin/dev` 合进分支，推上去，后台跑 `tools/github/wait-ci.sh <提交号>` 等 CI 全绿（打包的机器排不上时它会重跑）。
   `checks completed` 要是 success：它对照计划核对，该跑的 job 没跑、被取消或失败了都是红的
   （CI 按整个分支和 `dev` 的分叉点比，后来只推文档也照样跑该跑的）。红了就修，不跳过、不放宽测试。
2. 看一遍 diff。改了同步、存储、导出、更新这几处的，另找一个没参与的 agent 审（只给它代码，不给结论）。
   最多审两轮；只有会丢数据、功能不能用的才拦合并，其余记进 backlog。
3. `tools/github/merge-pr.sh <分支短名> <标题> <PR 正文文件> <合并说明文件>` 开 PR 到 `dev` 并合并（merge，不 squash；
   云端会话里直接调 `merges` 接口会被代理拒绝）。CI 没全绿它不合并。
   它还把每个界面的截图和 `dev` 的比，有变化就停下，说出并排图在哪：**挨张看过**，是有意的，在 PR 正文里写一行
   `` - `截图名`：为什么变 ``（名字可以带 `*`），不是有意的就修。想早点看，CI 跑完后自己跑 `tools/github/compare-screens.sh`。
  合并的提交说明**默认不带** `[alpha]`。
   几条做完的分支要一条条合时叠起来：第二条并入第一条，一起等 CI，依次合并，不用每合一条就重跑。
4. 盯合并后 `dev` 上的那次运行（`tools/github/wait-ci.sh <合并提交号>`），那里失败没有人会收到通知。

## 发 alpha（攒一批再发）

什么时候发：一组相关的改动都合进来了，或者有用户在等的修复。不要每合一次就发一次，只改文档的不发。

1. **先自己测。** 从 `dev` 跑起来，把这一批改动逐条试过，截图。只有 Mac 或 iPad 上才有的，用 GitHub 的 Mac 上的检查
   （`docs/agent/pitfalls/devices.zh-CN.md` 开头）。
   测出问题走 `/fix-bug`，不带着问题发。
2. 最后一个合并的提交说明正文里写 `[alpha]`，`dev` 的那次运行就会跑全部 job、打包并发布。
3. 确认发出去了：那次运行的 `updates` 是 success，并且
   `curl -s https://maimai-l.github.io/white-board/appcast.xml | grep -o "shortVersionString>[^<]*" | head -1` 是这次的版本。
   macOS 机器排不上就 `rerun-failed-jobs`。
4. 需求池「最近的修复和改动」表最上面加行：版本、改了什么、怎么测的、状态。写明在哪里测过。
5. 告诉用户版本号、改了什么、自己测了什么。只有他的 iPad 才能看的合并成一张清单，最多三条。
