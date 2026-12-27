# 踩过的坑：iPad 外壳和测试 Mac

- **要 Mac 的检查先用 GitHub 的 Mac，不依赖测试 Mac**（2026-12-27 起）。测试 Mac 换了运行环境，现在没有桌面会话：Mac 窗口、`agent-desktop`、
  整屏截图都不能用，原来装好的模拟器和旧版安装包也不在；有人正在用它时模拟器会被停掉。下面写着「测试 Mac」的做法，凡是要开窗口的都要等它恢复。
  GitHub 上有三样：`ipad-offline.yml`（外壳离线，`system=old` 是 iPadOS 15，另比两版安装包）、`test-audit.yml`（填了 `new_app` 就是两版真窗口
  和真的更新）、`ci.yml` 的 `window`（开发中的代码在真窗口里）。启动命令在 `.claude/skills/release/SKILL.md` 第 3 步。
  GitHub 的 Mac 排不上会被直接取消，等一会儿 `rerun-failed-jobs`。
- **测试 Mac 上第一次起服务可能被系统防火墙拦一下**（新装的 Python 第一次监听端口），test_runner 的 mDNS 用例会超时一次，再跑就过。
- **iPad 随手写挂在 WKContentView 上**（推断，待真机确认）：外壳收 `scribbleOn` / `scribbleOff` 摘下、挂回。
- **外壳是不是旧的**，看 `ipad/` 的改动和日志 User-Agent 里的构建号对应哪次 CI，不看日期。
- **在测试 Mac 上测真正的 Mac 窗口**用 `tools/mac_window.py`：事件直接交给应用自己的窗口，不要「辅助功能」权限。
  源码另开一份工作树（`~/projects/whiteboard/.wt/`），依赖从 `requirements.lock` 装进单独的虚拟环境，`HOME` 指到别处，
  不碰这台机器上已有的配置和白板。`uv` 在 `/opt/homebrew/bin`。不要去列「下载」「桌面」这些文件夹，
  也不要用 `osascript` 调「System Events」：系统会弹权限框挡住屏幕，命令也一直不返回。
- **Mac 应用用 `agent-desktop` 真的点**（测试 Mac 上已装好、已授权）：`agent-desktop list-windows` 找窗口编号，
  `find --window-id … --role button --name 设置 --exact` 得到编号，再 `click <编号>`；`snapshot` 读出窗口里的全部文字，
  `screenshot --window-id …` 截图。不注入脚本，不动鼠标。同名的窗口按 pid 分清，只点自己启动的那个。
  固定的走查是 `python3 tools/mac_app_walk.py <Whiteboard.app> <输出目录>`，**截图要自己看一遍**；
  再给一个旧版的 `Whiteboard.app` 就两版各走一遍，列出不一样的地方（要用装了 Pillow 和依赖的 `.venv/bin/python`）。
  1.3.3 发布前没有用它：点两下就能看到设置里少了二维码、权限和存储位置。
- **`tools/mac_window.py` 里的鼠标事件不完整**：窗口不在最前时，网页拖动中读到的 `buttons` 是 0，悬停的移动事件也收不到。
  测选择工具的拖动要在页面里补上 `buttons`，悬停从页面里发事件；这两样以浏览器测试为准。
- **对方没有回音时，WKWebView 关掉连接后 `onclose` 可能一直不来**（实测 150 秒）：不能靠它判断断线，要自己计时。
- **Chromium 里刚取消的图片请求，马上用同一个地址再取，会接到作废的请求上**，永远没有结果：换一个地址再取。
- **猜不出来的名字就是钥匙，广播出去等于谁都能取**：图片按名字取、不查权限，所以名字只能发给看得到那块白板的连接，
  日志里也只留前几位（`recentlog.redact`）。
- **服务端说「这张用不了」（422），页面就会扔掉自己那一份**：忙不过来、正要退出、磁盘满都不能说成这个。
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
- **从上一个正式版升级，用 `.wt/rel/up131.py <候选版.app> <输出目录>`**（开头的 `old` 指向上一个正式版的包）：在旧版里写白板、文档板、
  文字框、应用的白板和 iPad 离线的笔迹，换成候选版逐笔对照，再从升级前的备份恢复一次。对照的基准要等旧版重新打开以后再取：
  刚写完时内存里的坐标比存盘的精确；下划线开头的字段是页面自己算的，不比。
- **在测试 Mac 上试 1.2.0 自带的更新**：配置里 `auto_update` 设成 true，启动后它自己下载，日志出现「更新包已就绪」。对话框里的按钮点不到，
  就取 `v1.2.0:whiteboard/updater.py` 里的 `SWAP_SCRIPT`，参数照应用给的（进程号、解出来的包、现在的包、0）运行，再停掉应用。
  最后一个参数不要给 1：重新打开的应用不带独立的 `HOME`，会用这台机器自己的配置。
- **测试 Mac 有时连不上 github.com 的 git**（2026-12-23，`git fetch` 75 秒超时，`api.github.com` 正常）：
  源码改从 `https://codeload.github.com/Maimai-l/white-board/tar.gz/refs/heads/<分支>` 下载，解到 `.wt/` 里。
- **命令行程序里 `MTLCreateSystemDefaultDevice()` 返回 nil**：没有连上 CoreGraphics，调一次 `CGMainDisplayID()` 就有了。
- **往 `ipad/` 里加任何文件都会让用户的外壳更新一次**：指纹是整个目录的 git tree。和外壳无关的东西放在别处。
- **pywebview 的 `loaded` 不等于页面能用**：Mac 上它到的时候 `whiteboard` 可能还不存在（ReferenceError），也可能是上一个页面的。
  从 Python 往主窗口的页面里说话、问话都走 `whiteboard/page.py`（`Page.say`、`Page.ask`），它等页面准备好、有上限、消息不丢。
- **主窗口重新载入时地址不能变**：加了个参数，WKWebView 就把旧页面留在后退缓存里，新页面的 WebSocket 一直连不上，
  白板一直是空的。浏览器测试和假窗口都看不出来，改 `load_url` 要在测试 Mac 上开真窗口换一次存储目录。
- **exFAT（外置盘常见）**：没有硬链接也不能克隆（都报 45），`flock` 可以用；修改时间只精确到 10 毫秒；带扩展属性的文件
  （浏览器下载的 PDF）旁边多一个 `._x`，删 `x` 时它跟着消失，Python 3.12 的 `shutil.rmtree` 随后就停下。
  没有真盘时用磁盘映像试：`hdiutil create -size 200m -fs ExFAT d.dmg`。文件按簇占地方（大盘 128 KB），macOS 的 `statvfs`
  却只说 512：要写一个字节，再看 `st_blocks`。
- **按 Cmd+Q 时，`closing` 的处理函数一返回，进程就没了**：`NSApplication` 的 `terminate:` 直接 `exit()`，`webview.start()` 不会返回，
  后面的 `finally`、别的线程没做完的事都不执行。关窗口的红色按钮不是这样，只点它试不出来。退出前要做完的都放在
  `closing` 里，包括等别的线程（例如正在停的服务端）存完。
- **页面关掉的那一刻，WebKit 来不及写 IndexedDB**：`pagehide` 里发的请求、刚发几毫秒的事务都会丢，Chromium 显式 `commit()` 就存得下。
  非留不可的当场写进 `localStorage`（`cache.js` 的 `Journal.part`）。
- **服务端一个客户端编号只给最新的那条连接发广播**：编号要每个打开着的页面一个，不能一台设备一个。
- **要页面不经过 `pagehide` 就没了，在 Chromium 里打开 `chrome://crash`**（`test_refresh.py` 的 `leave_and_return`）；
  `Page.crash` 这条 CDP 命令一直等不到应答，会卡住测试。
- **在测试 Mac 上试 Sparkle 自带的更新**：`cd ~/projects/whiteboard/.wt/rel; bash sparkle_up.sh <alpha|stable> <目标构建号> <工作目录名>`，
  从 1.3.0 正式版开始，自动下载、退出后装上，再逐笔对照，约半分钟；`SRC=<别的 Whiteboard.app>` 换起点。
  Sparkle 的设置（上次检查时间、自动下载）由系统按用户保存，不随 `HOME` 走：同一台机器上一小时内（正式版一天内）不会检查第二次，
  正式版也不会自己下载。脚本用启动参数临时指定（`-SUAutomaticallyUpdate YES`、`-SULastCheckTime` 加 XML plist 写法的日期），
  应用会忽略不认识的参数。
- **在测试 Mac 上编译 iPad 外壳**（需求会话 2026-12-24 试过）：在 `~/projects/whiteboard/.wt/xcode` 里，xcodegen 在 `.wt/tmp/tools/xcodegen`。
  iOS 18.2 模拟器也装好了，带图标的真机版和模拟器版都能编译（工程 `WhiteboardShell.xcodeproj`，scheme `Whiteboard`）。
  没有签名，`ldid` 还没有装，所以能发给用户的安装包仍由 CI 打。模拟器第一次启动约两分半。
- **在模拟器里跑外壳，不能让它自己找 Mac**（2026-12-24 踩过）：它会找到同一网络里用户自己的 Mac，打开用户真实的白板。
  先在测试 Mac 上起自己的服务，启动外壳时用参数把地址和来源都定死，再打开：
  `xcrun simctl launch booted local.whiteboard.shell -mac.host 127.0.0.1 -mac.port <端口> -mac.source wbtest -shell_source wbtest`。
  来源不是 `whiteboard`，自己的服务没开时它也不会改连别的 Mac。这几个参数是照 `ShellSettings` 的键写的，还没有试过：
  第一次用时先看服务端日志，确认连进来的是自己这份，再点屏幕上的东西。万一打开了别人的白板，什么都不要点，马上关掉模拟器。
- **模拟器里的程序读不到 `~/projects` 下的文件**：测试数据要打进 App 里。
- **在测试 Mac 上用 cargo 下依赖常报 504**（配的是 rsproxy.cn）：给命令加 `--config` 临时换成清华的 crates.io-index，不改全局配置。
- **清理 `.wt/tmp` 时留着 `pdfproto`**：032 在 iPad 上导出 PDF 的原型，开工前要用。
- **测试 Mac 的 `/etc/hosts` 有一段有意屏蔽苹果更新服务器**，模拟器组件也从那里下。不要自己改它，也不要绕过；要放开先问用户。
- **从 Finder 打开的应用，`PATH` 只有 `/usr/bin:/bin:/usr/sbin:/sbin`**：找不到 Homebrew 装的 `gh`，也没有终端里配的代理。
  在终端里用 `open` 打开的会带着终端的环境，看不出这个问题；要试就用 `env -i HOME=$HOME USER=$USER /usr/bin/open -n <应用>`。
- **`gh auth status` 断网时也说令牌失效**，退出码和文字都一样：判断要不要登录，看真的请求得到的状态码（`whiteboard/ghsend.py`）。
- **用户的 iPad 是 iPadOS 15.6，CI 里的 WebKit 是最新的，样式在两边可能排得不一样**（「更多」菜单的图标在旧系统上撑到 300 点，
  新系统上是 20 点）。改了 iPad 界面，在测试 Mac 上跑 `bash tools/ipad_sim/check.sh ~/projects/whiteboard/.wt/rel/讲义.pdf <venv 的 python>`：
  iOS 15.5 和 18.2 的模拟器各走一遍，控件大小对不上就报错。**还要看一遍 `test-results/ipad-sim/sheet.png`**（每个界面左旧右新）：旧系统的搜索框里
  自带一个放大镜，和我们画的重复，比大小比不出来，看图才发现。
  后面再给两个安装包（候选、上一个正式版），就在 iOS 15.5 上各走一遍，列出截图里所有不一样的地方。
- **拿打包好的应用跑浏览器测试**用 `tools/packaged_tests.py`：每条测试启动一次应用。后台任务里起的进程默认不理 SIGINT，
  应用收不到退出，每条要多等 20 秒，所以启动前要把它恢复。带 `X-Forwarded-For` 头的请求当成局域网来的，没有「管理白板」权限。
  用 `~/projects/whiteboard/.venv` 的 python 跑（`.wt/venv` 没有 Playwright，会全部跳过，看着像通过），
  并设 `PLAYWRIGHT_BROWSERS_PATH=~/Library/Caches/ms-playwright`。
- **外壳用自定义协议加载页面**（041，用 `tools/ipad_probe` 试过）：请求体是 Blob 时协议处理那边收不到内容，要先转成 ArrayBuffer；
  iOS 15.5 上页面没写明 UTF-8 时，`import` 的脚本里中文会读坏；15.5 上 `didFinish` 可能早于模块脚本跑完，不能当成页面已就绪；
  `isPurgeable` 对 Caches 目录里的文件也回答「否」，不能用来判断会不会被系统清掉。
- **模拟器里能真的点**：测试 Mac 上装了 `axe`（`axe tap -x X -y Y --udid <设备号>`，单位是点；长按 `axe touch --down --up --delay 0.9`；
  手指写字 `axe draw x,y x,y …`，先打开「用手指绘图」）。iOS 15.5 上点按、长按、写字、弹键盘、粘贴都试过，能用；
  `xcrun simctl pbcopy`、`pbpaste` 在 15.5 上会超时，看剪贴板就点开一个输入框，按键盘左上角的粘贴。
  网页里的按钮按名字找不到，要截图认坐标。真按下去才放行的事（拷贝、弹键盘）用它试，不用脚本 `click()`。
- **`user-select: none` 的元素，iPadOS 15 的光标进不去**（2026-12-25）：`base.css` 对所有元素都关了，只有输入框自己开回来，
  里面的 `<span>`、`<b>` 还是关着的，存下来的字再打开就打不进去。新的 WebKit、Chromium 都没有这条限制，CI 看不出来；改编辑器以后要在
  iOS 15.5 的模拟器里打几个字。界面的字重是 500，Linux 的字体没有这一档，编辑中比存下来的粗也是在模拟器里才看出来的。
- **用 `axe type` 打字之前先看键盘是不是英文**：上次切到拼音会一直留着，空格和字母被输入法吃掉，看上去像丢字。
  双击用 `axe tap --count 2`；键盘左下角的按钮切语言、显示屏幕键盘。
- **iOS 15.5 模拟器怎么装的**：Xcode 16 的下载页不再列它，从苹果的 `com.apple.pkg.iPhoneSimulatorSDK15_5-15.5.1.1653527639.dmg`
  （devimages-cdn.apple.com，5.4 GB）里用 `pkgutil --expand-full` 解出 `Payload`，放到
  `~/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 15.5.simruntime`，不用管理员权限，Xcode 16.2 直接认得。
- **测试 Mac 上所有命令要是起不来，报 `Working directory does not exist`**：共用的会话停在一个被删掉的目录里（后台命令的 `cd` 也会带走它）。
  用写文件的工具在那个目录里写一个文件，目录就回来了，再 `cd ~/projects/whiteboard`。
- **`WKWebsiteDataStore` 列的名单里没有 `.local` 的主机**（iOS 15.5、18.2 都是，只列得出 127.0.0.1 这类）：要知道网页在哪些地址下存过东西，
  看 App 的 `Library/WebKit`，目录名（iOS 15）或 `origin` 文件（新系统）里有主机名和端口（`PageAddress.oldPages`）。
  用 127.0.0.1 测什么都对，换成真的 `.local` 才露出来：和主机名有关的都要用 `.local` 测一遍。
- **外壳自己带着页面（041）用 `tools/ipad_offline/check.sh` 查**：自己起服务，地址用启动参数写死，`-shell_no_browse YES`（只有调试构建认）
  不找局域网里的 Mac，第一步先验证它真的不找。
- **测试里停白板服务要发 SIGINT，不要直接 `kill`**：回执先回、每 3 秒才存盘，SIGTERM 会丢掉刚回执的几笔，看着像同步丢了笔迹。
  后台命令默认不理 SIGINT，要先装回去（写法见那个脚本的 `run=`）。
- **测试 Mac 上 `.wt/v132` 不是 1.3.2**，别的会话会把它换到别的提交：要旧版本就按标签另开一个 worktree，并看一眼 `__version__`。
- **外壳里打开的别的网页能请求 App 的自定义协议**：`WKURLSchemeHandler` 收得到 http 页面发来的 `no-cors` 请求（iOS 15.5 上试过，能往 Mac 上导入文件）。
  转发前要看 `mainDocumentURL` 和 `Origin`（`PageAddress.trusts`），不能只看地址。
- **Mac 睡着和 Mac 不在是两回事**：不在时连接马上失败，睡着时既不失败也不关，等它的请求一直没有结果。查的时候给自己起的服务发 `kill -STOP`，
  完了 `kill -CONT`。只试关掉服务的话，白板库打不开这种问题看不出来。
- **别的手写服务的库和白板同名**（`inksync:`，例如 `examples/qb-server`）：凡是按库名找数据的，先认出是不是白板（`ipad/Whiteboard/move.js` 的 `whose`）。
