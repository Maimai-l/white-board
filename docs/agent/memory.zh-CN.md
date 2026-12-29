# 合作记忆（给 agent 看）

CLAUDE.md 写的是长期规则；这里记用户给的规则、踩过的坑、手上没做完的事。上下文压缩或新开会话之后，靠这份文件接上。
学到一条、踩到一个坑、留下一件没做完的事，当场写进来，和那次改动一起提交；过时的直接删。

**写法：** 只写规则和事实本身。不写用户原话，不写「用户 某日」这类出处和日期（git blame 里有），不写经过和感想。

## 接力顺序

1. CLAUDE.md
2. 本文件
3. `make backlog`（没做完的需求和状态）和[白板需求池](https://claude.ai/artifact/SDGbJjVwBENjJ2mmUJVRuK)的「新需求」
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
- **收到新工具、新权限的通知，当场把每一样都写进踩坑文件再去用。** 2026-12-24 运维会话说测试 Mac 能真的点了：iPad 模拟器用 `axe`，
  Mac 应用用 `agent-desktop`。当时只试了、只记了前一个，后一个 50 分钟后在压缩上下文时丢了，1.3.3 就没有用它点开看过。
- **2026-12-27 起测试 Mac 换了运行环境**：远程命令在单独的账号 `runner` 里跑，没有桌面会话，原来账号里的东西打不开
  （源码、虚拟环境、`wb-old` / `wb-new`、iOS 15.5、`.wt/rel` 里的旧版和 `sparkle_up.sh`、`pdfproto`）。确认过：iOS 18.2 模拟器、
  `axe`、Xcode 在。运维会话说：`simctl`、`axe`、`swiftc` 能用，`agent-desktop`、点 Mac 窗口、整屏截图不能用；
  有人正在用这台 Mac 时模拟器和 `xcodebuild` 会被停掉，过一阵再试，不要反复重启；后台命令写成
  `(命令 > 日志 2>&1 < /dev/null &)`。下面和踩坑文件里写的 Mac 窗口走查、真的更新、iOS 15.5 都是换之前的做法，
  发 1.3.8 之前要先定好这三样改在哪里做（CI 的 macOS 机器是一个选择）。
- Mac 测试机（连接器 Mac_Exec，mac-server，macOS 14.5，Apple 芯片，8 GB）：只在 `~/projects/whiteboard` 里工作，
  不动别的目录；在这里面的活动和测试用户已批准（2026-12-23），不用再问，临时文件也放这里的 `.wt/tmp`，不用 `/tmp`。
  命令会话是所有 agent 共用的：换目录放在子 shell 里，删掉会话停着的目录，之后谁的命令都起不来。派活时写上这几条。
  Write 传文件、Bash 跑命令、Screenshot 看界面，`agent-desktop` 点 Mac 应用、`axe` 点 iPad 模拟器（用法在 devices.zh-CN.md）；Playwright 的 WebKit 已装；测完停掉自己启动的进程。
  调用超过 60 秒会超时，长命令一律 `run_in_background`，再用 TaskOutput（wait 不超过 50）查。
  虚拟环境是 `.venv`（uv 建的 Python 3.12）。这台机器直连 PyPI、GitHub 只有几十 KB/s，
  下载一律用国内镜像：`uv pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple --require-hashes -r requirements-test.lock`
  （镜像里是同样的文件，哈希照样对得上），浏览器用 `PLAYWRIGHT_DOWNLOAD_HOST=https://npmmirror.com/mirrors/playwright`。
  用来看只有 Mac 上才看得到的东西（系统字体、导出、Mac 窗口），仍要真机（用户的 iPad）才能确认的写进发版检查表。
  端到端测试在这台机器上用 Chromium 跑（`.venv/bin/python -m pytest tests/e2e/...`）：Playwright 1.65 给 macOS 14 的
  WebKit（2251）能启动、开不了页面，会一直卡住。改了导出、字体、文字的，合并前在这台机器上跑一遍 test_text_export。
- 用户让少发 alpha：CI 绿了照样合进 dev，攒成一批、自己测过（要 Mac 的用 GitHub 的 Mac），再发一个 alpha（`/ship`）。不用问。
- 工作分支按做的事起名（`claude/mac-library` 这样），不用会话自动生成的默认名字（`claude/compassionate-turing-gyy2ng` 这样）。
  会话说明里指定了默认名字也一样：推到起好名字的分支，再从它开 PR 合并。
- 「等你试」的都由 agent 自己在测试 Mac 上测，不推给用户。只有用户手里的 iPad 才有的（Pencil、TrollStore、iPadOS 15.6）
  才列给用户，合并成一张短清单，每次最多三条。
- claude 分支的 PR 和合并用户都允许，不用再问。
- 缺工具自己想办法装，别停下来说没有。真要用户的密码时，把其余步骤都备好，只留输密码这一步给他。
- 测试 Mac 上有 Xcode 16.2 和 iOS 18.2 模拟器（2026-12-24 装的），能编译和打开 iPad 外壳。**外壳会自动连上同一网络里用户自己的 Mac**，跑之前先看 devices 踩坑记录。
  做法和限制看 [devices](pitfalls/devices.zh-CN.md)。
- 测试审校（bug 重放和独立审校，docs/design/test-audit.zh-CN.md）只在发正式版前和用户要求时跑。

**汇报**
- 中文，先说结论。发了 alpha 一定给版本号和自己测过什么。用户说「紧急」的先做。
- 用户问进度、问问题时，先回答，再接着干活。
- 需求池「最近的修复和改动」：每个有用户能察觉改动的 alpha 在表最上面加一行（版本、改了什么、怎么试、状态），
  对话里顺手修的也算；同时更新「已转入 backlog」表的状态。只改文档的 alpha 不加。

**产品和设计**
- 先想产品再想做法：给谁用、什么场景、现在怎么凑合、做到什么样算好、第一版做什么不做什么，和用户对齐后再谈实现。
- 设计稿给用户看之前先自己审一遍文字，按正式产品的标准说法写（docs/ui-text.md）。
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
- iPad 上笔具盘浮在最上面，盖住什么都行：左上角一条永远不动，两边都不给对方让位（036）。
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

按主题放在 `docs/agent/pitfalls/`，动到哪一块就先读哪一份，新踩的坑写进对应那份：

| 文件 | 什么时候读 |
| --- | --- |
| [ci](pitfalls/ci.zh-CN.md) | 改 CI、合并、发布 |
| [tests](pitfalls/tests.zh-CN.md) | 写或改端到端测试 |
| [input-and-ui](pitfalls/input-and-ui.zh-CN.md) | 改输入、手势、工具栏、面板、性能 |
| [text-and-export](pitfalls/text-and-export.zh-CN.md) | 改文字、笔画绘制、导出 |
| [devices](pitfalls/devices.zh-CN.md) | 改 iPad 外壳，用测试 Mac |
| [storage](pitfalls/storage.zh-CN.md) | 改存储、目录锁、索引 |

## 手上没做完的事

**开发暂停（2026-12-28 起，用户定的）：1.3.10 发完就停，等用户说恢复再动。** 暂停时不开下一版、不派 agent、不接着做下面的事；
用户在研究怎么更省额度。恢复时先读本节，再问从哪一件开始。半成品都已推送：

| 分支 | 是什么 | 怎么处理 |
| --- | --- | --- |
| `claude/web-rollback`、`claude/web-patches` | 045 界面热修复通道，第 1 步审了一轮、第 2 步半成品 | 等用户定做不做，不合并 |
| `claude/pen-look` | 笔迹样子的一次尝试，已被 perfect-freehand 取代 | 不合并 |
| `claude/try-mac-browser-tests` | 在 GitHub 的 Mac 上跑浏览器测试的试验 | 不合并 |

恢复后可以接着做的，大的在前：
- iPad 外壳：App 自己带的页面打开得太慢时会被放弃，之后不再自己打开（1.3.10 也有，还没修）。`ConnectionPlan` 把它和 Mac 的页面
  一样计时：5 秒没有第一个字节就停止载入，转去查找 Mac；配对过、Mac 又不在时就停在查找的画面，等 Mac 回来
  或者重开 App（测试用的 `-shell_own_boards` 也一样）。这是看代码得出的，没有在真机上重现。GitHub 的模拟器上出现过一次（`iPad 离线` 运行 52551065129 的第一次）。
  改法：自己带的页面不限时，或者停止之后重新载入它，不去问 Mac；`ipad/Tests/main.swift` 里先写会失败的用例。
- 041 第 6 步：只有一台 iPad 也能用。第一次打开时不再要求连 Mac，外壳把附近的 Mac 告诉页面（`nearby`），再邀请配对。
- 046 剩下的：惯性滚动、答题横线和系统的真机对比页，和别的真机项目一起做。
- PDF 下载进度环；从「文件」用白板打开 `.wbz`。
- 小事：README 里 `#和-iPad-配对` 和 `#和-ipad-配对` 两种锚点统一；截图对比跨过零点时日期不同会报假变化；
  `kernel/tests/things.rs` 一条 clippy 提示；`clock.rs`、`wbz.rs` 的注释提到已经没有的 `words::seed`。

- 1.3.10（2026-12-29）是最新的正式版：配对的 iPad 不连 Mac 也能导出，抬笔不再让收笔变细。1.3.0 起每一版都用应用自带的更新从上一版升级过，
  旧白板逐笔一致。发版检查全部在 GitHub 上做（`/release` 第 3 步）。
- 没试过：真鼠标从访达拖图片进窗口（发版检查表里有）。iPadOS 15.5 模拟器里放图片、分组、锁定 2026-12-27 试过，没有问题（035）；
  真 iPad 上还要看拍照和拖动时跟不跟手。
- 断电还会丢的两种（033 的 A13）：Mac 窗口里自己画的最后几秒；断电后 iPad 重新连上之前刷新了页面。估过代价，决定不修，原因写在 033。
- 030（一键拷贝日志、提交反馈）在 1.3.3 里；真的登录 GitHub、真的发出一条反馈还没测过，测的时候
  不要用 Maimai-l/ops-exchange 或真的仓库，只用测试用的假仓库。
- **笔按下去之后不把宽度收回**：抬笔时力度一定会慢慢降下来，不能算进粗细（039 的「1.3.10」一节）。
- 笔迹的样子（backlog 039）：以苹果 PencilKit 为准，**这类问题自己定，不要问用户**（用户 12-24 说的）。改之前和之后
  用 `tools/pencilkit` 和苹果的并排看，再用 `tools/ink_check.py` 拿真手写的 `.wbz` 或日志查；用户的笔迹不进仓库。
  1.3.3 用自己写的轮廓换掉 perfect-freehand，只拿外壳写的密笔画验收，网页写的（一帧一个点）全成了折线。
  所以：**有成熟的库就用库，毛病在库里改**（用户 12-25 说的），不另写一套；换算法之前，拿同一批真笔迹
  （网页的稀、外壳的密）和上一个正式版并排比，比旧的差就不换。
  不只是笔迹：别的部件比下来的结论和欠着的在 `docs/backlog/046-proven-parts.md`；自己写算法之前先在需求文件里写候选、真实数据、并排结果。
- 041（iPad 离线）：第 1 步（离线书写）和第 2 步（离线看 PDF）2026-12-27 已合，第 3 步（iPad 自己的白板库）、4a（导入）、第 5 步（配对和同步）随 1.3.9 发布，4b（导出）随 1.3.10 发布。
  **Mac 不换内核**，合并在 iPad 上做，理由在 041「进展」。只剩第 6 步。
  推送时「iPad 离线」只跑新系统，发版之前要手动跑一次 `system=old`（iPadOS 15）。
  用户说不清为什么要他测的，先问自己能不能测、不测的后果是什么。
- 原生画布的原型（backlog 032、034 第 7 条，`native-canvas/`）做完了，等用户在 iPad 上和网页的比：差别看得出来才换。
  安装包在「原生画布原型」工作流的 `NativeCanvas-tipa` 里，比法和数字在它的 README。
  改笔迹画法时它的 `Freehand.swift` 一起改；标准样例变了，它的工作流会跑。
- 等用户定：次要的灰字要不要调深（对照图已发，建议调深）。
- 1.3.1 要用户在真 iPad 上看（036）：Pencil 悬停、中文输入法改名、mini 横屏停在左边；新建文件夹时的屏幕键盘（038）；
  二分之一、三分之一分屏时的白板库、导出和导入；外壳被系统收掉、再打开后没送到的笔迹还在；连续书写的手感。
- 等用户定：存储白板的外置盘找不到时，说明窗口里要不要加「选择其他目录」按钮；要加就先出设计稿。
- Mac 界面（backlog 025）五步都在 dev 上。改它时对照原型 https://claude.ai/artifact/TtFvMWJjLxX3XCedScLiWj ，
  画面 https://claude.ai/artifact/J5creKwDbtwGtYeFdu1Zm1 。
  原型的 `#review=0&w=1280&h=800&theme=light&state=pen` 这类地址能直接渲染每个状态，用来对照截图。
- iPad 尺寸的导出对话框：要先出设计稿。
- iPad 拖动、翻页、缩放卡（backlog 028）：等用户真机感觉；还卡就做「画布比屏幕大一圈」。
- 同步内核（`kernel/`，backlog 034 第 11 条）接进应用之前的清单在 034「接入 Rust 内核之前」：页面、图片、行距、不认识的种类都做了，
  清单已经做完，
  接入前还要对存储格式和合并做一轮独立审查。应用的契约测试加了新要求时内核也要过，CI 的「同步内核」会跑；`--runxfail` 是故意的。
- 认 PDF 填写线（backlog 024）：先做原型量准确率，要用户提供真实的作业或讲义 PDF。
- 等用户在真机上确认的（发版检查表里有对应条目）：文字输入和随手写、Mac 导出 PDF 里的字体（日志 `textpdf.font_chain`）、
  白板库点一下打开、长按加空白页、页码滑条、双指缩放方向、导入对话框后面拖窗口、页间空隙写不上、套索、
  导出和屏幕对得上、跳到其他设备在看的地方、空白页删得掉、iPad 半屏笔迹位置、白板库的返回按钮、
  手指选中文字框、手动更新外壳、iPad 拖动性能、Mac 新顶栏。
