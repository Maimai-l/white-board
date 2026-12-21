# 合作记忆（给 agent 看）

CLAUDE.md 写的是长期规则；这里记用户给的规则、踩过的坑、手上没做完的事。上下文压缩或新开会话之后，靠这份文件接上。
学到一条、踩到一个坑、留下一件没做完的事，当场写进来，和那次改动一起提交；过时的直接删。

**写法：** 只写规则和事实本身。不写用户原话，不写「用户 某日」这类出处和日期（git blame 里有），不写经过和感想。

## 接力顺序

1. CLAUDE.md
2. 本文件
3. `docs/backlog/README.md`（每条需求的状态）和[白板需求池](https://claude.ai/artifact/SDGbJjVwBENjJ2mmUJVRuK)的「新需求」
4. 反馈门铃 `Maimai-l/ops-exchange#1`（永不合并，backlog 030）：`add_repo` 接上 ops-exchange、
   `subscribe_pr_activity` 订阅它，再看有没有新的反馈评论。
5. 开着的 PR：`gh api "repos/Maimai-l/white-board/pulls?state=open" --jq '.[] | "\(.number) \(.title)"'`
6. dev 最近一次运行和 appcast 最上面的版本：
   `gh api "repos/Maimai-l/white-board/actions/runs?branch=dev&per_page=1" --jq '.workflow_runs[0] | "\(.display_title) \(.conclusion)"'`，
   `curl -s https://maimai-l.github.io/white-board/appcast.xml | grep -o "shortVersionString>[^<]*" | head -1`

## 规则

**工具和权限**
- 不用 ask_claudecode 这个 MCP。
- 不用远程控制接用户的电脑：不调 request_computer_folder，不建议用户开 Remote Control。
- Mac 测试机（连接器 Mac_Exec，mac-server，macOS 14.5，Apple 芯片，8 GB）：只在 `~/projects/whiteboard` 里工作，
  不动别的目录；Write 传文件、Bash 跑命令、Screenshot 看界面，Playwright 的 WebKit 已装；测完停掉自己启动的进程。
  调用超过 60 秒会超时，长命令一律 `run_in_background`，再用 TaskOutput（wait 不超过 50）查。
  虚拟环境是 `.venv`（uv 建的 Python 3.12，`uv` 在 `~/.local/bin`）。这台机器直连 PyPI、GitHub 只有几十 KB/s，
  下载一律用国内镜像：`uv pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple --require-hashes -r requirements-test.lock`
  （镜像里是同样的文件，哈希照样对得上），浏览器用 `PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright`。
  用来看只有 Mac 上才看得到的东西（系统字体、导出、Mac 窗口），仍要真机（用户的 iPad）才能确认的写进发版检查表。
  端到端测试在这台机器上用 Chromium 跑（`.venv/bin/python -m pytest tests/e2e/...`）：Playwright 1.65 给 macOS 14 的
  WebKit（2251）能启动、开不了页面，会一直卡住。改了导出、字体、文字的，合并前在这台机器上跑一遍 test_text_export。
- alpha 自己发，不用问：CI 绿了就合进 dev，确认 alpha 发出去，再告诉用户版本号和要在真机上看什么。
- 测试审校（bug 重放和独立审校，docs/design/test-audit.zh-CN.md）只在发正式版前和用户要求时跑。

**汇报**
- 中文，先说结论。发了 alpha 一定给版本号和真机上要试什么。用户说「紧急」的先做。
- 用户问进度、问问题时，先回答，再接着干活。
- 需求池「最近的修复和改动」：每个有用户能察觉改动的 alpha 在表最上面加一行（版本、改了什么、怎么试、状态），
  对话里顺手修的也算；同时更新「已转入 backlog」表的状态。只改文档的 alpha 不加。

**产品和设计**
- 先想产品再想做法：给谁用、什么场景、现在怎么凑合、做到什么样算好、第一版做什么不做什么，和用户对齐后再谈实现。
- 改界面先出设计稿，确认后再写，做完拿截图对照。设计稿照应用自己的样子画，不用账号里的 ENDFIELD 设计系统。
- 界面照苹果的惯例，拿不准时照系统设置和自带应用。不加设计稿里没有的装饰（按钮背后的圆底、彩色圆点），
  不在两个地方设置同一样东西，弹窗不互相遮住。
- 控件不用解释就看得懂：不用单个汉字、缩写当按钮；字号显示图标和数字；悬停显示名称和快捷键。
- 设计先列难例再画：花背景和深色页面、扫描件、极端缩放、输入法组字、两台设备同时改、撤销、手抖拖出的怪尺寸。
  用真实材料验证，不用挑过的干净示范。两种交互的区别并排画之前、过程中、之后。一次交出完整规则。
- 靠「认」的功能先拿真实样例量乱认的比例再决定做不做；宁可漏认，不可乱认，并且给开关。
- 拿不准的交互两种都做、用开关比较（用户只有一台设备），定下来后删掉没选上的那种和开关。
- 需求有几种做法时先让用户选方向，细节自己定，在汇报里说明。
- 能连白板的不只是 iPad：管所有设备的地方写「其他设备」。
- 总设置（白板库里）和白板设置面板并存，常改的几项两边都有。
- 每台设备自己的开关：Mac 在白板设置的「这台 Mac」，触摸设备在「更多」，iPad 在笔具盘「…」；只在用得上的白板上出现。
- Mac 界面字和系统一样：只写 system-ui，13 号常规体，不加粗，不点名苹方。Linux 截图的字体不能用来判断，要真机截图。
- Mac 窗口照表单惯例：对话框后面变暗处能拖窗口，点暗处不关对话框。
- iPad 上 Pencil 只用来写字，界面控件只认手指和鼠标。
- iPad 顶上一行（返回、右上角那组）笔具盘不进：ui.js 量出下沿交给 pkpicker 的 setTopRow，按钮永远不给笔具盘让位。
- 文字框打字时没有框，只有光标，编辑完才显示框。
- 外壳更新不问用户：Mac 有新外壳就直接交给 TrollStore 装，每份构建只自动装一次，没装上才提示。
  手动更新在连接状态面板的「iPad App」一组。需要用户手动做一次才生效的东西，要在 Mac 端兜底或核实做了。

**测试**
- 每个新功能、每个 bug 都有黑盒测试；一个按钮出现在几处，每处都测。
- 同步的测试看屏幕上画没画出来，不只看数据。
- 合并前确认 e2e 三份在 PR 最新提交上都是 success。
- 本地全套 e2e 要 30–40 分钟：改完先推到 CI（三份并行几分钟），本地只重跑失败的；跑全套时不要切换代码（stash）。
- 只量一次的性能测试会误报，量几次取中位数。

## 踩过的坑

- **dev 上的运行没有通知**：合并后盯那次运行（`actions/runs?head_sha=<合并提交>&branch=dev`），失败只表现为「一直没出新版本」。
- **GitHub Pages 部署**：刚上传的包要过一会儿才出现在列表里，ci.yml 等不过滤的列表、失败重试。
- **macOS 构建机排不上**（「not acquired by Runner」或排 15 分钟被取消）：不是代码问题，`rerun-failed-jobs`。
- **测命中、按住时长要用真输入**：`support.FIRE` / `draw` 直接往 `#stage` 发事件，测不出盖在上面的界面截走输入；
  用 `finger_tap`、`finger_hold`、`finger_drag`、`touch_frames`（CDP 真触摸）和 `pencil_stroke`（CDP 真笔）。
- **iPad 会丢手指的 pointerup**：`input.js` 的 `dropStaleTouches` 清幽灵手指，别删。
- **Pencil 抬起后 0.5 秒内的手指算手掌**（`PALM_GRACE`）：测试里先等 `!whiteboard.input.penActive()`。
- **展开复制笔画（`{...stroke}`）会带上缓存的轮廓**（`_pts` `_path` `_bbox`）：新笔画去掉 `_` 开头的字段（`dropCache`）。
- **`#ui > *` 开了 `pointer-events: auto`**：不该接输入的覆盖层写 `#ui > .xxx { pointer-events: none }`。
- **`node.append(null)` 会插入文字「null」**（`el()` 会跳过 null）：可能为空的先判断。
- **送进 perfect-freehand 的点不能抽稀**，它输出的轮廓也不能抽稀（是贝塞尔控制点）。
- **resize 事件不可靠**（台前调度、分屏、转屏）：画布大小用 ResizeObserver 量，落笔时再核对。
- **文档板测试别只用整数尺寸的纸**：A4 是 595.28 × 841.89；画布要原样通过 inksync 的两位小数清洗（`doc_canvas` 取整）。
- **Pillow 的 `ImageDraw.polygon` 按 even-odd 填充**：要 nonzero 交给 pdfium 画（inkraster.py）。
- **CI 的浏览器测试在容器里跑**：环境变量只有列出来的才进得去，给 pytest 的设置用命令行参数。
- **`page.wait_for_function` 不等 Promise**：等一个同步能读到的条件（例如 `!whiteboard.viewAnim`）。
- **导出的字和屏幕用同一个字体**：Linux 上 Chrome 把 `sans-serif` 当 Arial（Liberation Sans），textpdf 照 Chrome 找；Mac 上都是苹方。
- **苹方是按 CID 编号的 CFF**：截子集后 CID 和字形序号对不上，pdfium（导出 PNG、Chrome 打开 PDF）拿 CID 当字形序号，
  画错字或不画；Quartz（预览）是对的。`_renumber_cids` 把子集重新编号。Linux CI 没有这种字体，
  测试里用 fontTools 现造一份（test_textpdf 的 `_cid_keyed_font`）。只在 Linux 上测过的导出，要在测试 Mac 上再跑一遍。
- **测试 Mac 上第一次起服务可能被系统防火墙拦一下**（新装的 Python 第一次监听端口），test_runner 的 mDNS 用例会超时一次，再跑就过。
- **比字的像素留一个像素余地**：Skia 和 pdfium 各自取整（`test_text_export.py` 的 `missed`）。
- **iPad 上先有的文字不显示（未解决）**：用户 iPad 是 iPadOS 15.6；Chromium、WebKit 都画得出来。日志已补
  （`hub.open` 记收到几笔几个文字框，`[诊断]` 带设备，页面自查报「载入白板后有文字框没画出来」），等真机重现看日志。
- **日志要能回答哪台、哪天、收到什么**，新加的排查记录要有测试证明真写进了日志。
- **关掉文字工具不走换工具**：输入层的接管还在，`onDown` 先看 `this.active`。
- **`hidden` 会被 CSS 的 display 盖掉**（`.icon-btn`、`.tf-btn`、`.pk-el`）：用 `style.display = "none"`。
- **笔具盘那份实现靠自己的画布关面板**，画布被摘掉了，点白板关面板由 pkpicker.js 的 window pointerdown 接；
  它的 `applyState` 只改给了的字段。
- **iPad 随手写挂在 WKContentView 上**（推断，待真机确认）：外壳收 `scribbleOn` / `scribbleOff` 摘下、挂回。
- **contenteditable 末尾垫的换行不是字**：Chromium 是多一个 `\n`，WebKit 是最后一个 span 里的 `<br>`；readEditor 去掉，open 时垫回。
- **两个页面的测试里，后面那个 Chromium 不跑动画帧**：要等动画的先 `bring_to_front()`。
- **真手指落在 `#stage` 里面的画布上**：用 `stage.contains(target)`。
- **提交说明只能写英文**，推之前跑 `make checks`（含 ruff format --check）；不能 force push。
- **外壳是不是旧的**，看 `ipad/` 的改动和日志 User-Agent 里的构建号对应哪次 CI，不看日期。
- **性能先量再改，量主线程**：`tools/pan_bench.py`。拖动卡的大头是整张 2 倍屏画布每帧都变，手势中用 CSS 挪画布、停下再补。
  模拟只能比前后，真机感觉看诊断面板「画布 整屏 / 挪图层 / 补边」。
- **WebKit 能在容器里跑**：`python3 -m playwright install webkit && python3 -m playwright install-deps webkit`，再 `make webkit`。
- **WebKit 截屏可能早一帧**：先等两帧 rAF；等「停下」要连着两帧视野不变；要停在哪就松手前停住 160 ms。
- **要别的设备在某个时刻发来一笔**：在那台页面里用 setTimeout 排好事件（test_pan_render 的 LATER_STROKE）。
- **Mac 顶栏下的选项条（`#props`）**：面板、缩放菜单碰到它就从它下沿开（`placePanel`、showMenu 的 `avoid`），
  消息条在它下面（`--strip-bottom`）；导出调范围时和工具一起藏起来。
- **e2e 的分片按 `tests/e2e/durations.json` 分**：新加测试文件要补进去，缺三个以上 `make fast` 会失败。

## 手上没做完的事

- Mac 界面重新设计（backlog 025）：原型 https://claude.ai/artifact/TtFvMWJjLxX3XCedScLiWj ，
  画面 https://claude.ai/artifact/J5creKwDbtwGtYeFdu1Zm1 。分五步，第一步（顶栏）已合进 dev；下一步是选择工具和文字。
  原型的 `#review=0&w=1280&h=800&theme=light&state=pen` 这类地址能直接渲染每个状态，用来对照截图。
- 反馈和日志（backlog 030）：设计稿 https://claude.ai/artifact/TCvGRdJyYVjzBHWPxdGS1s 等用户确认；App 不存令牌，
  用 Mac 上已登录的 `git` / `gh` 推到 ops-exchange 的 `whiteboard-feedback` 分支并在 #1 上评论。
- 在 PDF、图片页上粘贴图片、能调位置，照 Canva 的操作：还没写 backlog，排在反馈之后。
- iPad 尺寸的导出对话框：要先出设计稿。
- iPad 拖动、翻页、缩放卡（backlog 028）：等用户真机感觉；还卡就做「画布比屏幕大一圈」。
- 认 PDF 填写线（backlog 024）：先做原型量准确率，要用户提供真实的作业或讲义 PDF。
- 等用户在真机上确认的（发版检查表里有对应条目）：文字输入和随手写、Mac 导出 PDF 里的字体（日志 `textpdf.font_chain`）、
  白板库点一下打开、长按加空白页、页码滑条、双指缩放方向、导入对话框后面拖窗口、页间空隙写不上、套索、
  导出和屏幕对得上、跳到其他设备在看的地方、空白页删得掉、iPad 半屏笔迹位置、白板库的返回按钮、
  手指选中文字框、笔具盘不挡顶上一行、手动更新外壳、iPad 拖动性能、Mac 新顶栏。
