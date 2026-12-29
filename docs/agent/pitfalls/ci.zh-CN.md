# 踩过的坑：CI、发布和提交

- **dev 上的运行没有通知**：合并后盯那次运行（`actions/runs?head_sha=<合并提交>&branch=dev`），失败只表现为「一直没出新版本」。
- **看 `checks completed` 这一个，不要看「没有红的」**：GitHub 把 skipped 当成通过。它对照计划核对，该跑的没跑就是红的。
- **工作分支按整个分支的改动挑 job**：和 `origin/dev` 的分叉点比，后来只推文档也会再跑一遍代码的测试。攒着一起推能省时间。
  提交说明里的 `[ci: unit]` 能少跑，但按改动该跑的没跑全，`checks completed` 就是红的，合并前要推一个不带它的提交。
- **在脚本里不要靠 `set -e` 拦住合并**：有的 agent 环境里它不起作用，前面的检查没过，后面照样合并。每一步写 `|| exit 1`，
  合并用 `tools/github/merge-pr.sh`。
- **GitHub Pages 部署**：刚上传的包要过一会儿才出现在列表里，ci.yml 等不过滤的列表、失败重试。
- **同一个提交第二次部署到 Pages，报成功却不换内容**：1.3.3 用的就是发过候选 alpha 的提交，运行全绿、Release 也有了，
  线上还是旧的 appcast。现在部署后会核对线上；补救是在 `dev` 的新提交上手动运行 `ci.yml`，`republish` 填那次运行的编号。
- **macOS 构建机排不上**（「not acquired by Runner」或排 15 分钟被取消）：不是代码问题，`rerun-failed-jobs`。
  2026-12-27 到 29 量过：等满 15 分钟被 GitHub 取消的 36 个，其中 12 个等的时候我们自己一个 Mac 任务都没有在跑，缺的是 GitHub 的机器。
  所以少用：不发布的合并不开 `window`，「原生画布原型」的安装包只手动编，「iPad 离线」合进 `dev` 不再跑。几处小改动合成一条分支一起过。
  重跑还排不上就在测试 Mac 上打包验证：`bash ~/projects/whiteboard/.wt/pack-test.sh <工作树名>`（不带 iPad 外壳和 Sparkle，
  改了这两样的不能这样代替）。
- **CI 的浏览器测试在容器里跑**：环境变量只有列出来的才进得去，给 pytest 的设置用命令行参数。
- **提交说明只能写英文**，推之前跑 `make checks`（含 ruff format --check）；不能 force push。
  中途推送的提交也查，标题里的 `[skip ci]` 和「(work in progress)」都算进 72 个字符：`[skip ci]` 写在正文里。
  035 第 3 步有三个标题超了，推上去就改不了，只能另开一条分支。
- **e2e 的分片按 `tests/e2e/durations.json` 分**：新加测试文件要补进去，缺三个以上 `make fast` 会失败。
  重算用 CI 的数据，不用本机跑：从 `dev` 最近一次运行下载 `e2e-report-1` 到 `-3`，解压到 `reports/`，再 `make e2e-durations`。
- **云端会话推不了标签**：`git push origin vX.Y.Z` 得到 403，git 最后还打印「Everything up-to-date」，看着像成功。
  2026-09-27、10-24、12-23 都碰到过，没有能打开它的设置。正式版的标签由 `release-tag.yml` 打（更新 `stable` 即可），用户 2026-12-23 同意的。
- **不要在 GitHub 网页上建 Release 来打标签**：CI 的 `gh release create` 会因为 Release 已经存在而失败。
- **工作流里不写 `命令 | head`**：GitHub 的 `shell: bash` 带 `pipefail`，head 先退出时前面的命令收到 SIGPIPE，整步以 141 失败，
  而且只在输出多的时候才出现。1.3.1 的第一个候选就停在这里（一批 192 个提交）。用命令自己的 `-n`。
- **界面截图每次要画得一样**（合并前和 `dev` 逐张比，`tools/compare_screens.py`）。时间、端口、二维码、诊断数字在
  `tests/e2e/ui_check.py` 的 `STEADY` 里换成固定的；新加会变的东西也加在那里。同一份代码画两遍有差别时先查是什么在动，
  别先放宽比较的规则：第一次画两遍有 156 处差别，都是画面没停稳或者内容每次不同。
  本机画两遍一样还不够，要拿两次 CI 的图再比一次：容器的主机名每次随机（现在固定成 `whiteboard-ci`）；
  行高乘出来是半个像素时（13px × 1.5），叠着的几条消息在不同机器上会差一个像素，行高写成整数像素。
- **`rerun-failed-jobs` 返回成功，运行却可能永远不开始**：状态是 `queued`、`run_attempt` 没有加一、没有新的 job，取消和再重跑都被拒绝（409、403）。
  几分钟后 `run_attempt` 还没变就不等了，用工作流的 `dispatches` 在同一个分支上新开一次（2026-12-27 白等了一个多小时）。
- **截图对比里出现「昨天」「本周」**：旧的那次截图跨过了 UTC 午夜。看 `dev` 那次 e2e 的起止时间，对得上就在 PR 正文里说明，不是界面变了。
- **测试里别用 `python -m http.server`**：它启动时反查主机名，GitHub 的 macOS 机器上几十秒都不应答。用 `socketserver.ThreadingTCPServer`，
  并且先等到它应答再让 App 去打开（`tools/ipad_offline/check.sh`）。
- **候选版的检查用 `dev` 启动，不要用等着合并的分支**：结果记在那个提交上，它没过（两版界面有差别就算没过）时，
  `merge-pr.sh` 会当成 CI 没过，不让合并。1.3.9 就这样多跑了一轮。
