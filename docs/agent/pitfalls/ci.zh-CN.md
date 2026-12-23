# 踩过的坑：CI、发布和提交

- **dev 上的运行没有通知**：合并后盯那次运行（`actions/runs?head_sha=<合并提交>&branch=dev`），失败只表现为「一直没出新版本」。
- **GitHub Pages 部署**：刚上传的包要过一会儿才出现在列表里，ci.yml 等不过滤的列表、失败重试。
- **macOS 构建机排不上**（「not acquired by Runner」或排 15 分钟被取消）：不是代码问题，`rerun-failed-jobs`。
- **CI 的浏览器测试在容器里跑**：环境变量只有列出来的才进得去，给 pytest 的设置用命令行参数。
- **提交说明只能写英文**，推之前跑 `make checks`（含 ruff format --check）；不能 force push。
- **e2e 的分片按 `tests/e2e/durations.json` 分**：新加测试文件要补进去，缺三个以上 `make fast` 会失败。
