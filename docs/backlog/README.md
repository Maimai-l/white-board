# Backlog

需求的来源是[白板需求池](https://claude.ai/artifact/SDGbJjVwBENjJ2mmUJVRuK)；和用户对齐之后整理成这里的一个文件，
做的时候以这里为准。规则见仓库根目录的 CLAUDE.md。

## 格式

文件名 `NNN-短名.md`，编号只增不减。每个文件：

```markdown
# 标题

状态：待办 | 进行中 | 完成 | 暂缓　　优先：1　　来源：需求池 / 流程改进

## 为什么
## 要做什么（已和用户对齐的决定写在这里）
## 验收：黑盒测试
## 不做
## 进展（日期、提交、遗留问题）
```

完成后状态改成「完成」，进展里写上合并的提交；同时回写需求池里的状态。

## 状态和顺序

状态只写在每个文件里，这里不另抄一张表（几个分支同时改同一张表总是冲突）。看没做完的有哪些：

```bash
make backlog
```

状态那一行可以加「优先：1」这样的数字，小的先做，例如 `状态：进行中　　优先：1　　来源：需求池`。

## 已完成

| 事项 | 合并 |
| --- | --- |
| 拆分 `tests/test_browser.py` 为 `tests/e2e/` | `66e0d7c` |
| 模块化 CI（`ci.yml`、plan、make 目标、失败截图） | 本分支，见 docs/design/ci-and-updates.zh-CN.md |
| Sparkle 增量更新（alpha / stable 通道、发布演练） | 本分支 |
| CLAUDE.md 与 backlog | 本分支 |
