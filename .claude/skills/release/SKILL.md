---
name: release
description: 发正式版（stable）：冻结、重放、审校、在测试机上过发版检查表、收更新日志、更新 stable、确认发布。用户说要发正式版时用。
---

# 发正式版

1. **冻结。** 这一版要做的都在 `dev` 上，`dev` 最新提交全绿。之后只合修 bug 的。
2. **测试审校。** `make replay` 每条都要「抓住」；另找没参与开发的 agent 按 `docs/design/test-audit.zh-CN.md` 独立审一遍，
   审出来的当 bug 修。
3. **发一个 alpha 当候选**（`/ship`），在测试 Mac 上装打包好的应用，过一遍 `docs/release-checklist.zh-CN.md`：
   能测的都自己测，每条记下结果和证据。包括从上一个正式版升级、旧数据打开。
   需要真 iPad 的，列成一张短清单给用户，说明哪些没有验证；他没空测也说清楚风险，由他决定发不发。
4. **收更新日志。** `make changelog`，再照 `docs/changelog-style.md` 第 6 节的清单通读：重复的合并，
   只在开发中途出现过、上一个正式版没有的 bug 不写进 Fixed。标题改成 `## X.Y.Z (YYYY-MM-DD)`（UTC）。
5. `README` 两份、`docs/` 的用户文档和实际界面对一遍。
6. 等 `dev` 最新提交的 CI 全绿，再把 `stable` 快进到它：`git push origin origin/dev:refs/heads/stable`。
   **这一推就是公开发布**：`release-tag.yml` 核对之后打 `vX.Y.Z` 标签，并在标签上启动 `ci.yml` 发布，不用自己推标签。
   云端会话的自动权限检查可能拦下这一推：把别的都做完，最后再发一次这条命令，用户的界面上会出现批准按钮。
   更新日志的日期写实际推的那天（UTC），隔了夜要先改。
   它红了就是核对没过（日志里写着原因），什么都没发；改好后重跑。
7. **确认发出去了**：标签上的那次运行全绿，GitHub Release 有 `.zip` 和 `.ipa`、说明是这一节，appcast 里有不带
   `sparkle:channel` 的这个版本。在测试 Mac 上从上一个正式版实际更新一次。
8. `dev` 上把 `whiteboard/__init__.py` 改成下一个版本号，CHANGELOG 加新的 `(unreleased)` 一节。
9. 需求池和 backlog 里这一版的条目改成「完成」。
