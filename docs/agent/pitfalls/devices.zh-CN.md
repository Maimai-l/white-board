# 踩过的坑：iPad 外壳和测试 Mac

- **测试 Mac 上第一次起服务可能被系统防火墙拦一下**（新装的 Python 第一次监听端口），test_runner 的 mDNS 用例会超时一次，再跑就过。
- **iPad 随手写挂在 WKContentView 上**（推断，待真机确认）：外壳收 `scribbleOn` / `scribbleOff` 摘下、挂回。
- **外壳是不是旧的**，看 `ipad/` 的改动和日志 User-Agent 里的构建号对应哪次 CI，不看日期。
