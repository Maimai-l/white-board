# 踩过的坑：iPad 外壳和测试 Mac

- **测试 Mac 上第一次起服务可能被系统防火墙拦一下**（新装的 Python 第一次监听端口），test_runner 的 mDNS 用例会超时一次，再跑就过。
- **iPad 随手写挂在 WKContentView 上**（推断，待真机确认）：外壳收 `scribbleOn` / `scribbleOff` 摘下、挂回。
- **外壳是不是旧的**，看 `ipad/` 的改动和日志 User-Agent 里的构建号对应哪次 CI，不看日期。
- **在测试 Mac 上测真正的 Mac 窗口**用 `tools/mac_window.py`：事件直接交给应用自己的窗口，不要「辅助功能」权限。
  源码另开一份工作树（`~/projects/whiteboard/.wt/`），依赖从 `requirements.lock` 装进单独的虚拟环境，`HOME` 指到别处，
  不碰这台机器上已有的配置和白板。`uv` 在 `/opt/homebrew/bin`。不要去列「下载」「桌面」这些文件夹，系统会弹权限框挡住屏幕。
- **`tools/mac_window.py` 里的鼠标事件不完整**：窗口不在最前时，网页拖动中读到的 `buttons` 是 0，悬停的移动事件也收不到。
  测选择工具的拖动要在页面里补上 `buttons`，悬停从页面里发事件；这两样以浏览器测试为准。
