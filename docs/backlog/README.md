# Backlog

需求的来源是[白板需求池](https://claude.ai/artifact/SDGbJjVwBENjJ2mmUJVRuK)；和用户对齐之后整理成这里的一个文件，
做的时候以这里为准。规则见仓库根目录的 CLAUDE.md。

## 格式

文件名 `NNN-短名.md`，编号只增不减。每个文件：

```markdown
# 标题

状态：待办 | 进行中 | 完成 | 暂缓　　来源：需求池 / 流程改进

## 为什么
## 要做什么（已和用户对齐的决定写在这里）
## 验收：黑盒测试
## 不做
## 进展（日期、提交、遗留问题）
```

完成后状态改成「完成」，进展里写上合并的提交；同时回写需求池里的状态。

## 顺序

越靠上越先做。

| # | 事项 | 状态 |
| --- | --- | --- |
| [030](030-feedback-and-logs.md) | 一键拷贝日志、App 里提交需求（门铃 PR，agent 订阅） | 门铃已装好，App 端待做 |
| [028](028-ipad-pan-performance.md) | iPad 拖动、翻页、缩放卡：手势中用 CSS 挪画布，停下再补画 | 已发 alpha，等真机验证 |
| [029](029-test-audit-1218.md) | 测试审校 12-18 查出来的问题：测试看数据不看屏幕 | 一部分已改 |
| [026](026-user-report-1217.md) | 用户 12-17 的一批反馈：前往、删字、尺子、笔具盘、随手写 | 已发 alpha，等真机验证 |
| [027](027-offline-and-remote-sync.md) | iPad 离线使用、远距离协作、多设备测试 | 待设计，先问用户 |
| [023](023-text-editing.md) | 文字输入与编辑（Mac + iPad） | 已发 alpha，等真机验证 |
| [024](024-form-field-detection.md) | 认出 PDF 上的填写线和表格 | 先做原型 |
| [025](025-mac-ui-excalidraw.md) | Mac 端界面向 Excalidraw 看齐 | 照新设计稿分五步，第一步做好 |
| [022](022-device-jump.md) | 跳到其他设备在看的地方 | 完成 |
| [021](021-canvas-size-split-view.md) | 分屏、台前调度里笔迹落不到笔尖底下 | 完成 |
| [020](020-blank-page-delete.md) | 文档板上的空白页删不掉 | 完成 |
| [019](019-export-matches-screen.md) | 导出的 PDF、PNG 和屏幕上的笔迹对得上 | 完成 |
| [018](018-library-back.md) | 白板库顶上的返回按钮 | 完成 |
| [017](017-lasso.md) | 套索工具 | 完成 |
| [016](016-ink-on-pages.md) | 文档白板上只能写在页上 | 完成 |
| [015](015-page-scrubber.md) | 文档白板右侧的页码滑条（快速翻页） | 完成 |
| [014](014-import-pages.md) | 导入 PDF 时选页、文档白板里加空白页 | 完成 |
| [012](012-window-titlebar.md) | Mac 窗口：红绿灯和顶栏一行，点顶栏窗口不再往下跳 | 完成 |
| [013](013-app-settings.md) | 白板库左下角的设置 | 完成 |
| [001](001-export-redesign.md) | 导出重做：清晰、自动分页、选页、打印式对话框 | 完成 |
| [011](011-ui-redesign.md) | 前端重新设计：白板库、编辑界面、面板、回收站 | 完成 |
| [010](010-export-v2.md) | 导出第二版：整张导出、从零画页框、从上往下分页、导出白板文件 | 完成 |
| [002](002-shape-recognition-lines.md) | 形状识别（第一版：直线） | 完成 |
| [003](003-ruler.md) | 尺子（iPad） | 完成 |
| [004](004-macos-runner-queue.md) | CI：macOS 机器排队 5–10 分钟 | 完成 |
| [005](005-lint-and-format.md) | 统一格式化（ruff format） | 完成 |
| [006](006-dependency-lock.md) | 依赖锁定 | 完成 |
| [007](007-condition-waits.md) | 测试里的固定等待改成等条件 | 完成 |
| [008](008-swallowed-errors.md) | 被吞掉的错误补日志 | 完成 |
| [009](009-aoci-index-trial.md) | AOCI-CODE 索引试验 | 暂缓 |

## 已完成

| 事项 | 合并 |
| --- | --- |
| 拆分 `tests/test_browser.py` 为 `tests/e2e/` | `66e0d7c` |
| 模块化 CI（`ci.yml`、plan、make 目标、失败截图） | 本分支，见 docs/design/ci-and-updates.zh-CN.md |
| Sparkle 增量更新（alpha / stable 通道、发布演练） | 本分支 |
| CLAUDE.md 与 backlog | 本分支 |
