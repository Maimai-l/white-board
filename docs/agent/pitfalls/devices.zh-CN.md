# 踩过的坑：iPad 外壳和测试 Mac

- **测试 Mac 上第一次起服务可能被系统防火墙拦一下**（新装的 Python 第一次监听端口），test_runner 的 mDNS 用例会超时一次，再跑就过。
- **iPad 随手写挂在 WKContentView 上**（推断，待真机确认）：外壳收 `scribbleOn` / `scribbleOff` 摘下、挂回。
- **外壳是不是旧的**，看 `ipad/` 的改动和日志 User-Agent 里的构建号对应哪次 CI，不看日期。
- **在测试 Mac 上测真正的 Mac 窗口**用 `tools/mac_window.py`：事件直接交给应用自己的窗口，不要「辅助功能」权限。
  源码另开一份工作树（`~/projects/whiteboard/.wt/`），依赖从 `requirements.lock` 装进单独的虚拟环境，`HOME` 指到别处，
  不碰这台机器上已有的配置和白板。`uv` 在 `/opt/homebrew/bin`。不要去列「下载」「桌面」这些文件夹，
  也不要用 `osascript` 调「System Events」：系统会弹权限框挡住屏幕，命令也一直不返回。
- **`tools/mac_window.py` 里的鼠标事件不完整**：窗口不在最前时，网页拖动中读到的 `buttons` 是 0，悬停的移动事件也收不到。
  测选择工具的拖动要在页面里补上 `buttons`，悬停从页面里发事件；这两样以浏览器测试为准。
- **对方没有回音时，WKWebView 关掉连接后 `onclose` 可能一直不来**（实测 150 秒）：不能靠它判断断线，要自己计时。
- **Chromium 里刚取消的图片请求，马上用同一个地址再取，会接到作废的请求上**，永远没有结果：换一个地址再取。
- **服务端不能等一台设备收完**：它睡着时 `send_json` 会等到心跳断开（最多半分钟），等它的是别的设备的消息循环。
  发送都走 `Hub.send`，它最多等一秒。
- **红绿灯和标题栏那层归系统管**：换深浅外观、改窗口标题、改窗口大小都会把它们放回默认位置，有时就在我们摆的过程中。
  摆放都走 `titlebar.keep_traffic_lights`；改这里要在真窗口里把这几种情况都试一遍。
- **测试 Mac 上 Playwright 的 WebKit 打开页面就卡住**（mac14 的旧构建，2026-12-22）：那里只跑 Chromium，WebKit 看 CI；
  要看 Mac 应用里的行为就用 `tools/mac_window.py` 开真窗口。macOS 没有 `timeout`，限时用 `perl -e 'alarm N; exec @ARGV' 命令`。
- **在测试 Mac 上试打包好的应用**（升级、候选版）：放在 `~/projects/whiteboard/.wt/rel/`，用
  `HOME=<独立目录> CFFIXED_USER_HOME=<同一个目录> <包>/Contents/MacOS/Whiteboard --port 8931 --no-bonjour --no-mdns` 起，
  不碰 `/Applications` 和这台机器的配置；内容用 Playwright 的 Chromium 连它的端口读写。应用放在 git 仓库里面时，
  `/api/info` 的 `build` 会显示仓库的分支名，不是应用的版本，以「关于白板」或 Info.plist 为准。
- **在测试 Mac 上试 1.2.0 自带的更新**：配置里 `auto_update` 设成 true，启动后它自己下载，日志出现「更新包已就绪」。对话框里的按钮点不到，
  就取 `v1.2.0:whiteboard/updater.py` 里的 `SWAP_SCRIPT`，参数照应用给的（进程号、解出来的包、现在的包、0）运行，再停掉应用。
  最后一个参数不要给 1：重新打开的应用不带独立的 `HOME`，会用这台机器自己的配置。
- **测试 Mac 有时连不上 github.com 的 git**（2026-12-23，`git fetch` 75 秒超时，`api.github.com` 正常）：
  源码改从 `https://codeload.github.com/Maimai-l/white-board/tar.gz/refs/heads/<分支>` 下载，解到 `.wt/` 里。
- **命令行程序里 `MTLCreateSystemDefaultDevice()` 返回 nil**：没有连上 CoreGraphics，调一次 `CGMainDisplayID()` 就有了。
- **往 `ipad/` 里加任何文件都会让用户的外壳更新一次**：指纹是整个目录的 git tree。和外壳无关的东西放在别处。
