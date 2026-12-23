---
name: fix-bug
description: 修用户报的 bug：先写会失败的黑盒测试，再修，再加进 bug 重放。用户说哪里不对、发来截图或日志、或测试机上测出问题时用。
---

# 修 bug

1. **重现。** 照用户的步骤操作，看屏幕。只在 Mac 上有的（字体、导出、窗口）到测试 Mac 上重现，
   做法见 `docs/agent/pitfalls/devices.zh-CN.md`。
2. **写测试，确认它失败**，而且失败的原因就是用户看到的那个现象。像用户一样操作：真的点、拖、打字，看画出来的东西。
   写法和坑见 `docs/agent/pitfalls/tests.zh-CN.md`。
3. **找到原因再改。** 能说清为什么会这样、为什么以前没发现。同样的写法别处还有没有，一起看。
4. **修**，测试通过，`make fast` 通过。
5. **加重放**：新建 `tools/replays/<id>.py`，写 `BUG`、`FILE`、`OLD`、`NEW`、`TESTS` 五项（格式见 `tools/bug_replay.py` 开头，
   别的文件不用动），跑 `make replay REPLAY=<id>`，撤掉修复时测试必须失败。
6. **更新日志**：`changelog.d/<分支短名>.md` 的 `### Fixed`，只写用户看到的现象。
7. 重现不出来的，不猜着改：补日志，日志要能回答哪台、什么时候、收到什么，并写测试证明日志真的会写出来；
   在 backlog 里记下还缺什么证据。

做完用 `/ship` 合并。
