# 踩过的坑：写测试

- **测命中、按住时长要用真输入**：`support.FIRE` / `draw` 直接往 `#stage` 发事件，测不出盖在上面的界面截走输入；
  用 `finger_tap`、`finger_hold`、`finger_drag`、`touch_frames`（CDP 真触摸）和 `pencil_stroke`（CDP 真笔）。
- **Pencil 抬起后 0.5 秒内的手指算手掌**（`PALM_GRACE`）：测试里先等 `!__t.palmGuarded()`。
- **文档板测试别只用整数尺寸的纸**：A4 是 595.28 × 841.89；画布要原样通过 inksync 的两位小数清洗（`doc_canvas` 取整）。
- **`page.wait_for_function` 不等 Promise**：等一个同步能读到的条件（例如 `__t.viewStill()`）。
- **比字的像素留一个像素余地**：Skia 和 pdfium 各自取整（`test_text_export.py` 的 `missed`）。
- **日志要能回答哪台、哪天、收到什么**，新加的排查记录要有测试证明真写进了日志。
- **两个页面的测试里，后面那个 Chromium 不跑动画帧**：要等动画的先 `bring_to_front()`。
- **WebKit 能在容器里跑**：`python3 -m playwright install webkit && python3 -m playwright install-deps webkit`，再 `make webkit`。
- **`page.clock.pause_at` 收的数字是秒**，页面里的 `Date.now()` 是毫秒，要除以 1000：给错了时间一下跳到几万年后，
  定时器全到点，测试照样绿。装了假时钟的页面里 `performance.getEntriesByType` 也是空的。
- **WebKit 截屏可能早一帧**：先等两帧 rAF；等「停下」要连着两帧视野不变；要停在哪就松手前停住 160 ms。
- **要别的设备在某个时刻发来一笔**：在那台页面里用 setTimeout 排好事件（test_pan_render 的 LATER_STROKE）。
- **CI 上的字有次像素抗锯齿**：黑字左边有一溜橙色的点。截图数颜色时认准确的颜色，别用小字和固定的像素数。
- **新加菜单、面板、对话框、页面，要摆出来查一遍**：`test_ui_states.py`（平常内容）、`test_ui_hard.py`（很长的名字、很多项）、
  `test_ui_pages.py`（单独的页面和少见的状态）打开它再 `check`，然后登记到 `tests/e2e/ui_surfaces.json`。
  没登记的 `tests/test_ui_surfaces.py`（`make fast`）会红；`check` 会核对登记的东西那时真的在屏幕上。
  规则在 `tests/e2e/ui_check.js`，每条在 `test_ui_check.py` 里有一个摆坏的例子，加规则时一起加。
- **摆状态时先确认摆出来的是它**：背景菜单那一步在最小窗口里一直右键到别的东西上，截图里没有那个菜单，测试照样绿。
- **等名单到齐，等最后那一个出现，不数个数**：`test_mac_library_states` 等「文件夹有 10 个」，前面的步骤多建了一个，
  第 9 章没到就右键了；打开着的菜单不会补上后来的，等 30 秒也没有。
- **深色默认只在 `mac-min`、`ipad` 这类尺寸查**（省时间），要存深色截图设 `WB_DARK_SHOTS=1`。
- **机器忙时一张截图会截到画到一半的一帧**：用 `tests/e2e/screen.py` 的 `shot`，它截到连着两张一样为止。
- **页面冻住（断网、Mac 睡着）时 Playwright 截图会卡在等字体**：这类用例看文字，别截图。
- **要在 WebKit 上也跑的用例，上面加 `@pytest.mark.webkit`**（整个文件都要就写 `pytestmark = pytest.mark.webkit`）。
- **Mac 上 `End` 键只滚动，不移动光标**：CI 是 Linux，看不出来。要把光标放到末尾，按 `ControlOrMeta+A` 再按 `ArrowRight`。
- **测试里按系统的快捷键用 `ControlOrMeta`**：全选、多选点击在 Mac 上是 ⌘，写死 `Control` 时 CI 过、测试 Mac 上失败。
- **截图脚本里的触摸设备要用 `role=ipad`**（安卓平板也是，和 `open_touch` 一样）：Playwright 的 `has_touch` 只给一个触点，
  `touchDevice` 要两个以上；写成别的 role 画出来的是 Mac 外框，逐像素比就比错了对象。
- **`context.set_offline(True)` 不会马上切断已经连上的 WebSocket**：之后写的还送得出去，测的就不是断线。用 `support.go_offline`
  （另外 `whiteboard.net.ws.close()`，再等 `net.status === 'offline'`）；要测「回执都到了之后才断」，断之前先 `support.wait_delivered`。
- **白板库里打开一块白板要双击**；iPad 重新打开时把内容居中，要在截图上找墨迹就画在屏幕正中。
- **断线有两种，都要测**：`go_offline` 是页面马上知道；`gate.freeze()` 是网断了页面还不知道，约 10 秒里写的都进了旧连接。
  还有一种是旧连接里的数据在重连之后才到：`gate.strand()`、`gate.deliver_stranded()`。
- **页面代码能在 node 里成批跑**：`tests/fault/` 几百轮随机的断线、重发几分钟就跑完，比开浏览器快得多；改了 `net.js`、`pad.js`
  的同步先跑它：`WB_FAULT_ROUNDS=300 python -m pytest tests/fault/test_page_sessions.py`。
- **macOS 上绑定了却没在听的端口不会拒绝连接，是默默丢掉**（Linux 会拒绝）：要模拟「应用退出」就得把端口真的放掉（`gate.py` 的 `refuse`）。
- **测笔具盘的悬停要先把指针移到远处**：圆只在指针离开过之后才认悬停，一上来就指在旁边，范围写多大测试都过。
  旁边那一点也要量清楚：真的落在旧范围里，才分得出新旧。
- **e2e 不直接写 `whiteboard.*`**：先看页面显示和发出的请求，看不到的走 `tests/e2e/probe.js` 的 `__t`，没有合适的函数就按用意加一个。
  `tests/test_page_internals.py` 按文件计数，清单 `tests/e2e/page_internals.json` 只减不增；
  合并时清单冲突，两边都收下再 `python3 tools/page_internals.py --write`，看一眼变大的是哪几个。
- **读一个不存在的字段，断言永远成立**：`whiteboard.input.tool != "text"` 比的是 `undefined`，一直绿。写完把应用改坏跑一次。
- **改坏试验没抓住，先看改的地方对不对**：应用常有第二道判断或另一条路补上（组字时不同步有两处，断流时有看门狗）。
  页面上真的坏了而测试还绿，才是测试漏了。
- **几个 agent 同机跑 pytest，共用 `/tmp/pytest-of-root`**，别人一清理就满屏 `could not create numbered dir`。
  各自设 `TMPDIR`；别用 `PYTEST_ADDOPTS=--basetemp`，它会传进 `test_bug_replay.py` 里嵌套的 pytest，让它们全红。
- **同一个会话的 agent 共用一个 scratchpad 目录**：两个 agent 都写 `mutate.py`，后写的盖掉先写的，跑出来的是别人的脚本。
  临时文件放进自己起名的子目录。
- **服务端随时会再发一份真的设备名单**（页面报一次视口就发），用例里塞进去的假名单会被它盖掉。`__t.devicesSeen` 已经挡住后来的。
- **`tests/test_runner.py` 用固定的 8499 端口**：同一台机器上两个工作树同时跑 `make fast` 会撞上，
  两边都停在 77% 左右一直不动（2026-12-23）。停掉自己的，等对方跑完再来。
- **真窗口里看深色不用改系统设置**：启动参数加 `-AppleInterfaceStyle Dark`（只影响读设置的地方），
  再在建窗口之前 `NSApplication.setAppearance_` 成 `NSAppearanceNameDarkAqua`。从窗口出现起每几毫秒截一次自己的窗口，
  看正中的颜色怎么变，有没有闪白一看就知道。
- **量「不随白板数变慢」这类开销用 `time.process_time()`**：钟表时间里有等磁盘写完的时间，CI 共享机器的磁盘一慢，
  取中位数也会误报（2026-12-23，五次的中位数 133 ms，本机不到 1 ms）。
- **`net.js` 会接住 `onMessage` 里的异常**：在 node 里跑页面代码时，页面抛了错测试照样往下走，要自己记下来再报
  （`tests/fault/page_device.mjs` 的 `wrong`）。
- **跳过的测试退出码也是 0**：CI 里浏览器测试和 bug 重放跑在 Playwright 的 Python 镜像里，那里 PATH 上没有 node，
  用 node 的测试全部跳过，重放报成「放过」。要 node 的测试用 `tests/node_here.py` 的 `node_path()`（没有就用 Playwright 自带的）；
  有测试跳过的重放现在算「坏了」。
- **`tests/fault/` 的步骤里只有 `burst` 的先后由服务端定**，同一串步骤有时抓得住、有时抓不住；固定的步骤写成一台一台 `send`。
- **服务端和页面各有一道的修复，只撤掉一道时端到端测试还是绿的**：重放要撤掉两边共用的那一步，或者用不带页面的测试
  （`tools/replays/offline-ink-wrong-page*.py`）。
- **测试里提交的反馈不会真的发到 GitHub**：`tests/conftest.py` 把 `WHITEBOARD_GH` 设成空串，当作没装 `gh`。要测发送用
  `tests/fake_github.py`；自己写脚本起应用时也要设它，否则会用这台机器登录着的 `gh` 往真的仓库推。
- **真的 `gh` 能连到假的 GitHub**：`--hostname github.localhost` 时它走 `http`，再用 `http_proxy` 指到本机的假服务，
  不用证书；配置目录用 `GH_CONFIG_DIR` 隔开（`tests/test_ghsend.py`）。
- **调试接口的 `Storage.overrideQuotaForOrigin` 拦不住 IndexedDB**（Chromium 159，普通和持久的上下文都试过，配额 1 MB 时写进 16 MB 照样成功）：
  要测存不下，在页面里数写进去的字节、超过就 `transaction.abort()`（`tests/e2e/test_feedback_ui.py` 的 `ALMOST_FULL`）。
- **Playwright 的 WebKit 不拦手势之外的拷贝**：点按之后等 6 秒再 `execCommand("copy")` 照样成功，Chromium 会拒绝。
  真的 WKWebView（macOS 14.5）连一次本机请求之后都拒绝：和拷贝有关的要在测试 Mac 的真窗口里试。
- **在截图上量字用 `screen.py` 的 `is_letter`，比高矮只比大写字母。** CI 的字体和本地不一样：细笔画是浅灰、小字的竖笔画带彩色边，
  只认黑的会把一个「字」数成两行、把 8 像素高的 H 量成 1；g 往下伸多长也随字体变。改这类测试前，先拿 CI 的失败截图验证量法。
  `is_letter` 也认深一点的灰：样例里不是字的线画到 0.8 那么浅（0.7 的点压成图片后会掉到 170 以下）；翻过页要等右边的页码滑块淡出再截图，
  只等不透明度是 0 不够：刚开始淡入时也是 0，要连 `data-state` 是 `hidden` 一起等。
- **重连、回执的先后用 `tests/e2e/wire.py` 摆**：它拦住页面的 WebSocket，某一种消息先攒着，测试说放才放。它只在测试等页面时转发，
  等条件要用 `wait_for_function` 这类。「这一帧还没画」用 `test_reconnect.py` 的 `FREEZE` 换掉 `requestAnimationFrame`，
  这时 `wait_for_function` 要给 `polling`，默认按帧等会一直等下去。
- **数动画的个数测不出退场**：进场动画走完了还算在 `getAnimations()` 里（退场规则带着 `forwards`），退场根本没放，测试照样绿。
  把动画拨到末尾，看还看不看得见（`test_motion.py` 的 `leftovers`）。
- **应用里按几十毫秒判的窗口（外壳断流 50 毫秒），测「没超」的那一边要在一次 `evaluate` 里做完，这期间把 `performance.now` 停住**
  （`test_shell_input.py` 的 `AT_ONCE`）：每次 `evaluate` 是一趟往返，机器忙时一趟就超了。
- **文件在磁盘上变了，不等于 Hub 存完了**：保存线程先换文件，再告诉事件循环；接着要放掉、重读白板的，等 `runtime.saving` 变回 None。
- **`poll_page` 等不到时返回 None，不报错**：前面要写 `assert`，不然条件没成立也往下走。
- **PDF 里的字和打出来的字比高矮，要给字体留余地**：界面字体随机器变，大写 H 是字号的 0.65 到 0.73 倍。
  本机用 `FONTCONFIG_FILE` 指到一份换成 FreeSerif 的配置再跑一遍，就知道会不会误报。
- **「前后一样」的对比，样例要包含操作之后的状态。** 034 第 12 条的后端样例只有规整的笔画，对比显示一样，其实漏存了像素橡皮
  留在文字框上的遮罩（读进来时会丢，只在内存和刚写的文件里有）；是浏览器那份跑了一遍擦、撤销、清空，比发出的消息才发现的。
  样例要从操作里来：先在页面上擦、挪、撤销，再比存盘的文件和发出的消息。
- **HEIC 在 CI 上不会真的解**：Linux 没有 `sips`，测试里是一个假的脚本，只验证怎么调用、失败怎么说。2026-12-25 在测试 Mac 上
  把八种方向的 JPEG 转成 HEIC 再读，方向和尺寸都对；iPhone 实拍的还没试。改了 `_from_heic` 要在 Mac 上再试一遍。
- **不用只有 Chromium 才有的功能（CDP 限速等）写标了 webkit 的用例。** 要慢的网就在服务端前面放一段读得慢的转发
  （`test_pictures.py` 的 `slow_network`）；上传的东西要比系统的发送缓冲区（4 MB）大得多，不然浏览器一下就报全部传出。
- **假的本地接口要像真的那样晚到。** pywebview 自己决定什么时候把 `window.pywebview` 交给页面（测试 Mac 上是打开后 120～160 ms），
  可能比界面建好早，也可能晚。页面以前只在建界面时看一眼（`app.js` 的 `native: !!nativeApi()`），靠的是界面建得慢：7b9672b 让附属模块提前下载，
  界面从 220 ms 提早到 150 ms 建好，1.3.3 的 Mac 窗口就每次都把自己当成电脑上的浏览器（设置里少了二维码、权限、存储位置）。
  测试在载入之前就放好了接口，所以一直是绿的。
  Mac 窗口的测试一律用 `support.py` 的 `native_window`（或 `as_native`），不再各写一份假接口：它像真的那样晚到，每次调用记在
  `window.__asked`，`tests/test_native_stub.py` 拿它的键、方法名、参数个数和真的 `NativeApi` 核对。同一页有两种样子的（Mac 应用里、电脑浏览器里），两种都要摆进 `test_ui_states.py`。
- **造的样例按自己想的样子错，不按真人的样子错。** 形状识别的门槛按造的笔画定，造的几乎全对，拿公开的真人笔画一量，三角、圆只有八成，
  一笔写的 x 一半变成三角形（037，2026-12-25）。先找许可证允许的真实数据，分成调的和验收的两份；造新的样例时先量真人的比例
  （起头短多少、边鼓多少），在旧代码上确认造出来的和真人的一样会错。
- **到行首、行尾用 `support.py` 的 `LINE_START`、`LINE_END`**，不写 `Home`、`End`：macOS 的浏览器里这两个键不移动光标，
  CI 在 Linux 上看不出来，在测试 Mac 上跑才失败。
- **在 Linux 的 Chromium 里真的粘贴要按 `Control+v`**，`Meta+v` 只有页面自己的 keydown 收得到，不会有 `paste` 事件。往系统剪贴板里放图片：
  `grant_permissions(["clipboard-read", "clipboard-write"])` 之后 `navigator.clipboard.write`（`test_place_pictures.py` 的 `copy_outside`）。
  WebKit 不让，那几条只在 Chromium 上跑，别的用例用 `paste_event`。
- **重放中途被打断，改坏的源码会留在工作区**：`make replay` 停掉或者超时以后先看 `git status`，再接着改。
- **页面里出了错，浏览器测试就不通过**（`conftest.py` 的 `no_page_errors`）：没人捕获的异常、没人接的 Promise、应用自己用 `console.error`
  报的（中文的；浏览器自己报的断网、404 不算）。以前只看最后的画面，Mac 页面每次打开都报「没有图标」也没有人知道。
  故意让页面出错的用例写 `@pytest.mark.page_errors("错误里的一段文字")`，只写这条用例弄出来的那种。
- **写好的步骤只走得到想到过的地方**，所以另有 `make explore`（`tools/explore/`）：Bombadil 随机操作界面，Schemathesis 按路由表发异常请求，
  `messages.py` 把合格的同步消息随机改坏。加了接口或操作，在 `api.py` 的 `BODIES`、`messages.py` 的 `BODIES` 里写上合格的样子，
  不写的只试得到最外面一层检查。找到的问题照 bug 修：写固定的测试，不靠随机再碰到一次。
- **推送前跑一遍不开浏览器的全部测试**（`make fast`，放后台），不要只挑「有关的」：`test_no_silent_catch`、`test_ui_text` 这类扫全部源码的，
  新写的几行就能让它们红，等 CI 说出来要多花一轮。
- **两帧之间的那一下**：画面已经该挪、还没画的时候又来一件事，随机撞上的机会很小。把 `requestAnimationFrame` 攒住，
  让那件事到了再放行，就每次都能撞上；先等已经排上的那一帧画完，不然它会落在后面的动作之后
  （`test_pan_render.py` 的 `HOLD_FRAMES`）。加了重放要在本机跑一次 `tools/bug_replay.py <id>`，那次它一开始就没抓住。
