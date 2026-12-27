---
name: release
description: 发正式版（stable）：冻结、重放、审校、在测试机上过发版检查表、收更新日志、更新 stable、确认发布。用户说要发正式版时用。
---

# 发正式版

1. **冻结。** 这一版要做的都在 `dev` 上，`dev` 最新提交全绿。之后只合修 bug 的。
2. **测试审校。** `make replay` 每条都要「抓住」；另找没参与开发的 agent 按 `docs/design/test-audit.zh-CN.md` 独立审一遍，
   审出来的当 bug 修。
3. **发一个 alpha 当候选**（`/ship`），再拿它和上一个正式版在 GitHub 的 Mac 上比（两个地址都是 `.zip`：alpha 的在 appcast 的 `enclosure` 里，
   正式版的在 GitHub Release 里）。三次运行可以一起启动，都要通过，下载产物把截图看一遍：

   ```bash
   W=repos/Maimai-l/white-board/actions/workflows; NEW=<候选 .zip>; OLD=<上一个正式版 .zip>
   gh api -X POST $W/test-audit.yml/dispatches -f ref=dev -f "inputs[new_app]=$NEW" -f "inputs[old_app]=$OLD" -f 'inputs[channel]=alpha'
   gh api -X POST $W/ipad-offline.yml/dispatches -f ref=dev -f 'inputs[system]=old' -f "inputs[new_app]=$NEW" -f "inputs[old_app]=$OLD"
   gh api -X POST $W/test-audit.yml/dispatches -f ref=dev
   ```

   第一次在真的 Mac 窗口里两版各走一遍、从旧版真的更新到候选版；第二次在 iPadOS 15 上比新旧系统、比两版、走一遍离线；
   第三次是第 2 步的重放。再过一遍 `docs/release-checklist.zh-CN.md`：
   能测的都自己测，每条记下结果和证据。包括从上一个正式版升级、旧数据打开。
   两版所有不一样的地方都列在运行的输出里，并排图在 `diff/`：每处都要对得上这一版的更新日志，对不上的就是问题，查清楚再发；
   这一版改过的界面，截图里没有的要另外打开看。没做这一步不发。
   再拿这个安装包跑一遍浏览器测试：`python tools/packaged_tests.py <Whiteboard.app> --shard 1/3`，三份可以同时跑，约 10 分钟；
   先对源代码跑一次同样的文件，两边都失败的不是安装包的问题。
   需要真 iPad 的，列成一张短清单给用户，说明哪些没有验证；他没空测也说清楚风险，由他决定发不发。
4. **收更新日志。** `make changelog`，再照 `docs/changelog-style.md` 第 6 节的清单通读：重复的合并，
   只在开发中途出现过、上一个正式版没有的 bug 不写进 Fixed。标题改成 `## X.Y.Z (YYYY-MM-DD)`（UTC）。
5. `README` 两份、`docs/` 的用户文档和实际界面对一遍。
6. 要发的提交不能是发过 alpha 的那个（Pages 对同一个提交只部署一次，设计文档第 3.3 节），第 4 步写日期的提交放在候选之后就行。
   等 `dev` 最新提交的 CI 全绿，再把 `stable` 快进到它：`git push origin origin/dev:refs/heads/stable`。
   **这一推就是公开发布**：`release-tag.yml` 核对之后打 `vX.Y.Z` 标签，并在标签上启动 `ci.yml` 发布，不用自己推标签。
   云端会话的自动权限检查可能拦下这一推：把别的都做完，最后再发一次这条命令，用户的界面上会出现批准按钮。
   更新日志的日期写实际推的那天（UTC），隔了夜要先改。
   要等很久才能推时，把要发的那个提交留在 `claude/release-X.Y.Z` 上（合进 `dev`，之后从它推 `stable`），`dev` 就能接着合下一版的；
   日期在那个分支上改，改完再合进 `dev`。
   它红了就是核对没过（日志里写着原因），什么都没发；改好后重跑。
7. **确认发出去了**（运行全绿还不算，要看线上的 appcast）：标签上的那次运行全绿，GitHub Release 有 `.zip` 和 `.ipa`、说明是这一节，appcast 里有不带
   `sparkle:channel` 的这个版本。再启动一次上面的第一种检查，两个地址都换成正式版的、`inputs[channel]=stable`：从上一个正式版实际更新一次。
8. `dev` 上把 `whiteboard/__init__.py` 改成下一个版本号，CHANGELOG 加新的 `(unreleased)` 一节。
9. 需求池和 backlog 里这一版的条目改成「完成」。

## 热修复

正式版里有必须马上修的问题，`dev` 上又有没准备好发的改动时：

1. 从 `origin/stable` 拉 `claude/hotfix-X.Y.Z`（X.Y.Z 是新版本号），只放这一处修复、它的测试、版本号和写好日期的更新日志。
   提交说明写 `[ci: all]`。修复照 `/fix-bug` 做，在用户用的那种系统上试过。
2. CI 全绿后把 `stable` 快进到它（上面第 6 步的规则一样），按第 7 步确认发出去了。
3. 开 PR 把这个分支合进 `dev`：不合的话，下一次 `stable` 就快进不了。`dev` 的版本号改成再下一个。
