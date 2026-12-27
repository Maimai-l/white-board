# 拆开耦合，让很多条线同时做

状态：进行中（第一批已随 1.3.1 发布；第 13 条做了 pdfium 的部分；接着做第 9 条）　　优先：2　　来源：用户 2026-12-23

## 用户原话

- 我现在的额度根本用不完，我想同时开很多个线程，重点不在改的多和少，看系统的如何解耦，健壮性。

## 为什么现在不能直接开很多条

- **热点文件**：最近 146 个提交里，`app.css` 改了 28 次、`app.js` 22 次、`ui.js` 18 次，还经常一起改。
- **合并要排队**：规则要求合并前并入最新 dev 重跑。e2e 约 1020 秒，分三份各约 340 秒（按 durations.json 估），
  10 条线逐个合，光 e2e 就约 1 小时。
- **工作分支可能假绿**：`tools/ci_plan.py:261` 只比较这次推送，先推代码再推文档，最后只跑 checks。
- **测试绑着内部实现**：e2e 里约 939 处直接读页面的 `whiteboard.*`，一拆就大片变红。

## 目标：七条接缝

每条接缝先写契约和契约测试，再动两边的实现。契约定了以后，两边可以各做各的。

| 接缝 | 两边 | 契约里要写死的 |
| --- | --- | --- |
| 同步内核 | 内容和历史 / 连接、权限、跟随 | `open、apply、ops_since、snapshot、edit_meta、replace、flush` 加 changed、saved、failed 事件；只传值，不给活对象；同一个 `cid` 只生效一次；整条接受或整条拒绝；已收到和已存盘分开 |
| 存储 | 白板库 / 其他所有人 | 独占目录锁；`commit(id, 内容, 期望版本)` 一次写完文件和索引，版本不符两份都留；不露路径；失败必须返回 |
| 画布 | 输入和绘制 / 界面和工具 | 视口只由画布写；命中、快照、取色是接口；拖动用 `preview(ids, 变换)`，不直接改数据 |
| 工具和叠层 | 工具状态 / 工具栏、笔具盘、对话框 | 工具状态只有一份（现在四份）；谁在最上面、谁收按键由一处决定 |
| 内容种类 | 笔迹、文字、以后的图片 / 屏幕、存盘、套索、导出 | 前后端各一张登记表：校验、编码、外框、变换、命中、画、导出 |
| 文档进程 | 读 PDF 和导出 / 服务端 | 输入一份任务，输出文件和进度；超时、超内存、取消都是结束进程 |
| 信任 | 本机、已配对、陌生 / 所有路由 | 只有 `authenticate(request)` 一个入口；凭设备的密钥，不凭地址 |

## 分三批

### 占用中（开发会话）

| 线 | 文件 |
| --- | --- |
| 031 翻 PDF | `layers.js`、`renderer.js`、`whiteboard/docs.py` |
| 离线改文字丢字，接着修 033 的 A1、A2、A3 | 核心 `hub.py`、`pad.js`、`net.js`、`text-tool.js`、`whiteboard/hub.py` |

A1 到 A3 平时就会碰到，和离线丢字改的是同一批文件，所以接在后面修，不等第二批。

### 第一批：互不重叠，可以马上同时开

| 线 | 做什么 | 独占的文件 | 算完 |
| --- | --- | --- | --- |
| 1 流程 | CI 一律和 dev 的分叉点比，该跑的没跑就红；bug 重放改成一条一个文件；WebKit 用例改用标记 | `tools/ci_plan.py`、`ci.yml`、`Makefile`、`tools/bug_replay.py` 和这几样的测试 | 先推代码后推文档仍跑全；76 条重放一条不少；两条分支各加一条重放不冲突 |
| 2 存储 | 033 的 A4 到 A7、A14 | 核心 `storage.py`、`packages/inksync/tests/test_storage.py` | 每条有先失败的测试；写到一半被杀只会是旧版或新版 |
| 3 启动 | 备份不算进启动时限，按时间留并带上 PDF 原件；启动失败有窗口说明；换目录后处处用新的服务（A15、B6） | `app.py`、`runner.py`、`backup.py`、`run.py`、`tests/test_runner.py` | 备份恢复到空目录，普通板和文档板都打得开 |
| 4 导出 | 033 的 B2；JS、Python、以后的原生共用一份笔迹轮廓标准样例 | `inkpdf.py`、`inkraster.py`、`freehand.py`、`tests/test_outline_parity.py` | 边界不规范的 PDF 导出和屏幕一致；任一边改了常数测试就红 |
| 5 路由 | `server.py` 拆成页面、外壳、应用、诊断、文档、导出，行为不变 | `whiteboard/server.py`、新的 `whiteboard/routes/` | 路由表不变，现有测试不改就过 |
| 6 契约测试 | 同步内核和存储的契约测试；随机断线、乱序、重发；杀进程、磁盘满 | 只新增：`tests/contract/`、`tests/fault/` | 故意改坏能抓住；发现的问题写进 033，不顺手改 |
| 7 内核原型 | 032 的 Rust 内核，合文字用 yrs | 只新增：`kernel/` | 在 Mac 的 Python 和 iPad 外壳里都调得起来；和第 6 条用同一套契约 |

第 1 条先合。第 6、7 条只加新文件，不挤别人。

### 第二批：第一批、031、离线丢字合进 dev 之后

| 线 | 做什么 | 独占的文件 | 等谁 |
| --- | --- | --- | --- |
| 8 测试接口 | 测试读内部状态都改走 `probe.js`；先改引用最多的 5 个文件，加一个只减不增的计数 | `tests/e2e/probe.js`、`support.py`、`test_eraser`、`test_text`、`test_shell_input`、`test_gallery`、`test_canvas` | 1 |
| 9 界面骨架 | `app.css` 按原顺序切开；附属模块坏了不拖垮整个应用；工具状态和叠层各收成一份（A12 的页面部分、B3、C1、C2） | `app.css`、`index.html`、`app.js`、`ui.js`、`pkpicker.js`、`ui-dialogs.js`、`ui-menu.js`、`ui-export.js`、`ui-import.js` | 1、8 |
| 10 前端引擎 | 连接状态只有一处写；进行中的一笔有完整的开始、结束、作废（A11、B4、C3、C4） | `net.js`、`cache.js`、`pad.js`、`input.js`、`input-gesture.js` | 离线丢字 |
| 11 服务端同步 | A8、A9、A10、A13、A16，改成同步内核的接口 | 核心 `hub.py`、核心 `server.py`、`whiteboard/hub.py`、`whiteboard/store.py` | 2、6、离线丢字 |
| 12 内容种类 | 笔迹和文字登记成表，行为不变（B5） | 核心 `models.py`、`storage.py`、`codec.py`、`stroke.js`、`selection.js`、`boardstate.js`、`inkpdf.py`、`inkraster.py` | 2、4 |
| 13 文档进程 | B1、C5，读 PDF 和导出放进单独的进程，能取消 | 新的 `docworker.py`、`docs.py`、`export.py`、`routes/docs.py`、`routes/export.py` | 5、031；取消按钮等设计稿 |

第 9 条自己分成几步，每步合一次，步与步之间别人才能碰界面文件：

| 步 | 做什么 | 动的文件 | 算完 |
| --- | --- | --- | --- |
| 9.1 样式切开，附属模块隔开（B3） | `app.css` 按原来的顺序切成 14 个文件；附属模块由 `parts.js` 载入，坏了只少那一块 | `css/`、`index.html`、新的 `parts.js`、`app.js`、`ui.js`，`pkpicker.js`、`ui-touch.js`、`text-tool.js` 各几行 | 登记的界面状态切开前后逐像素一样；附属模块回 500 或抛错时，照样能写、同步、刷新后还在；载入不变慢 |
| 9.2 工具状态收成一份（C1） | 现在四份：`ui.tool`、`pad.tool`、笔具盘自己的 `current` 和 `tools`、存在本机的那份。新的 `tools-state.js` 存唯一一份，改了通知；工具栏、笔具盘、选项条、快捷键、长按编辑文字都只改它、只听它。`toolBroken` 也归它 | 新的 `tools-state.js`、`ui.js`、`pkpicker.js`、`app.js`、`mac-strip.js`；先把 `test_picker` 改成走 `probe.js` | C1 的两种情况有先失败的黑盒测试和重放；随机换工具的测试里，工具栏、笔具盘显示的和写出来的始终一样 |
| 9.3 叠层收成一份（C2） | 新的 `overlays.js`：谁在最上面、谁收按键、Esc 关哪个、点外面算不算，都由它决定。先换菜单、弹出框、面板、确认框（现在各自在 window 的捕获阶段听，靠 `menuOpen()`、`dialogOpen()` 互相让） | 新的 `overlays.js`、`ui-menu.js`、`ui-dialogs.js`、`ui-settings.js`、`ui.js`、`app.js` 的 `bindKeys` | 现有测试不改就过；两层叠着时按键只归上面那层，每一对都测 |
| 9.4 对话框和白板库接上叠层 | 导出、导入、调整页框、白板库、只读查看应用白板、笔具盘的弹层也交给 `overlays.js`，删掉 `dialogOpen()`、`menuOpen()` 这些互相问的函数 | `ui-export.js`、`ui-import.js`、`ui-boards.js`、`pkpicker.js`、`app.js` | C2 有先失败的黑盒测试和重放：iPad 外接键盘开着任何一层时，⌘Z、E 都不动白板；window 上只剩一处听按键（单元测试查） |

- 顺序就是上面的顺序。9.3 和 9.4 分开，是因为 `ui-boards.js` 改动大，中间留个空当给别的线。
- A12（同一浏览器两个标签页）已经在 `claude/refresh-keeps-ink` 修好，页面部分没有剩下的，只确认 `tests/e2e/test_refresh.py` 一直过。
- 030（反馈和日志）、035（粘贴图片）的界面部分插在 9.2 和 9.3 之间最合适：那时工具状态已经定了，叠层还没动。

### 第三批：功能和大改

| 线 | 主要文件 | 等谁 |
| --- | --- | --- |
| 粘贴图片 | 新的图片模块、登记表里加一行 | 12，设计稿 |
| 白板库和设置独立成模块 | `ui-boards.js`、`ui-settings.js`、`dragsort.js` | 9 |
| 套索和文字解耦 | `lasso.js`、`text-tool.js`、`text-format.js`、`mac-hover.js`、`mac-strip.js` | 9 |
| 画布接口，原生画布原型 | `renderer.js`、`viewport.js`、`page-scrubber.js`、`recorder.js`、新的 Swift 文件 | 10，套索和文字解耦 |
| 换上 Rust 内核 | 同步内核接缝以下 | 7、11 |
| 配对和信任 | 新的 `trust.py`、`pairing.py`，`config.py`、核心 `guard.py`、`policy.py` | 5，设计稿 |
| iPad 外壳 | `ipad/`、`shell.js`、`ipadshell.py`、核心 `netinfo.py` | 设备标识的格式先和配对定好 |

**接入 Rust 内核之前**，这几件必须做完（原型里故意没做，其余没解决的在 `kernel/README.zh-CN.md`）：

- [x] **合并后的字可能超过 20000 个。** 规则已定：合起来超过照样收下、存盘、显示，读和校验的上限是 200000 字，
  只有打字时按 20000 拦（`claude/lost-ink`，docs/protocol.zh-CN.md「合并文字框」）。内核照这个规则做。
- [x] **`layers`（加的页、插入的页）是整个一个字段。** 两台离线时各加一页，只留下一台的。改成了一页一页地合，
  每页有自己的编号，笔迹跟着页走（`kernel/src/pages.rs`，测试 `kernel/tests/pages.rs`）：
  - 原件的页编号就是原件页码，每台都一样，不会增删。插入的页有随机编号，记着「插在哪一页后面」和大小，和笔迹一样能删、
    能合：两台插在同一页后面，两页都在，后插的在前，每台排得一样。
  - 笔迹记「哪一页」和页内的位置，和点列是同一个字段（挪动时一起变）。交给网页和写 `.wbz` 时才换成整块的坐标，所以插页、
    删页不动任何一笔，也不会和别人正在挪的那笔冲突。
  - 一台删了空白页，另一台不知道、又在上面写了：页回来，写的也在。和「一边擦掉、一边挪动」同一条规则。
  - 页的位置（间距 24、按最宽的一页居中）由内核算，和 `models.doc_layers` 用同一份样例核对。插删页是内核的 `edit_pages`，
    网页照旧重取整块。不是文档板的没有页，位置照原样存。
- [x] **插删页的时候，另一台网页照旧版面发来的笔迹。** 快照里有版面的名字（`layout`，列着看得见的插入页），操作带着它
  （同名字段）就照那份版面认出写在哪一页的哪里，不用另外存以前的版面，也没有「最近 40 次」的限制。和应用现在的不同：写在已经
  删掉的一页上时页回来，和两台设备之间一样，不落到下一页。接入时由服务端把名字放进 `epoch`，收到操作时填进去；
  名字每张插入页 8 个字符，`epoch` 现在的上限 128 个字符要跟着放宽。
- [x] **存盘是整块重写。** 5 万笔一次 0.4 秒、7 MB。改成只追加新的改动，隔一阵整理一次，写到一半断电也读得回来（`kernel/src/disk.rs`）。
- [x] **拿对方缺的要从头扫一遍。** 5 万笔里找一笔约 1 ms，每次同步都要扫。加了按时间排的索引，约 0.03 ms。
- [x] **契约后来加的要求，内核没跟上**（12 条不过）：分组和锁定、很远的坐标、改名和整块换掉马上存盘。
- [x] **应用后来加的内容**：图片（035）、文字框的行距 `lh`、不认识的种类原样留着（`models.sanitize_unknown`）、
  半个表情换成「�」（`kernel/src/things.rs`，测试 `kernel/tests/things.rs`）。图片和不认识的种类存法一样：位置单独合，
  其余的当成一整份合，所以一台挪动、另一台裁剪时两样都在。收什么、不收什么和应用随机对比过，只有一处不同：
  笔迹带着坏的遮罩时应用只丢遮罩，内核整笔不收。
- [x] **不打开的白板也要读进来才知道有哪些改动。** 现在每一段的头里都写着，`have` 只看文件头；`changes_for` 只读对方真的
  缺内容的那几块，挑完就放掉。

030（反馈和日志）要改 `ui-settings.js`、`pkpicker.js`、`ui.js`，插在第 9 条的两步之间做。

## 并行规则

- 改现有代码的线，第 1 条合之前最多 4 条，合之后最多 8 条；只加新文件的不算。界面文件同时只给一条线。
- 一个文件同一时间只属于一条线。要改别人的文件，写进自己的 backlog 让那条线改，或等它合完。
- 攒 3 到 4 条已经绿的，并进一个 `claude/batch-*` 跑一次全量，再合进 dev；红了就拆开找。
- 拆分和修 bug 分开提交：拆分的提交行为不变，现有测试不改就过。
- 测试 Mac 一次只给一条线，优先测合好的那一批。`durations.json`、memory、发版检查表只由主会话改。
- 出现下面任何一种就停下重排，不硬推：同一个文件两条线都要改；一条线两天没合；合完 dev 变红。

## 怎样算做好

- 033 的 A、B 两组全部修完，脚本的结果都符合「应该」。
- 加一种新内容（图片），除了它自己的文件，前后端各只加一行登记。
- 换掉存储或同步的实现，契约测试不改就能跑。
- 一次重构碰到的 e2e 测试少于 5 个文件。
- 8 条线同时开时，从做完到合进 dev 不超过半天。

## 不做

- 换前端框架、加打包工具、把 Python 服务端整个重写。
- 为了拆而拆：没有第二个使用者、也不是热点的文件不动。

## 进展

- 2026-12-23：七个只读审查的结论合成这份方案。文件归属是从审查和 git 历史得来的，开线时再核对一次。
- 2026-12-23：第 1 条（[PR 85](https://github.com/Maimai-l/white-board/pull/85)）和第 6 条
  （[PR 88](https://github.com/Maimai-l/white-board/pull/88)）合进 `dev`；031 也合了（PR 87），第 5 条随即开工。
  第 2 条做完，独立审查出 12 条，10 条合并前修，2 条要改 `hub.py`，等 `claude/lost-ink`。第 4 条做完在审，另开一条修 B7、B8。
  第 3、7 条开发中。契约测试新找出 A17 到 A23、C6 到 C8，归哪一条写在 033。
- 2026-12-23：第 5 条做完（`claude/split-routes`）。`server.py` 从 1071 行变成 98 行，只剩组装；接口在 `whiteboard/routes/` 的
  `pages`、`shell`、`apps`、`diagnostics`、`docs`、`export` 里，权限在 `access`，共用的键和日志在 `common`。
  路由表和每个接口要的权限写死在 `tests/test_routes.py`，加接口时跟着改；谁能引用谁也在那里查。
  给第 13 条留的边界：
  - 接口里读 PDF、渲染、导出的只有 `routes/docs.py` 和 `routes/export.py`；封面也走 `routes/docs.py` 的 `doc_thumb`。
    上传和暂存时读 PDF 的是 `whiteboard/store.py` 的 `prepare_doc`、`stage_doc`（调 `docs.probe`），这两处不在路由里，要另外换。
  - 渲染的名额 `RENDER_KEY`、字号缓存 `TEXT_SIZE_KEY` 只在 `routes/docs.py` 里建、里面用；导出不占名额，和拆之前一样。
  - 从访达打开文件（`open_local_file`、`stage_local_file`）和上传共用 `_create_doc`，所以也在 `routes/docs.py`；
    `runner.py`、`app.py` 照旧从 `whiteboard.server` 导入。
  「信任」那条接缝：路由只问 `routes/access.py` 的 `granted`、`require`，换判断办法时换 `server.py` 装进去的那个函数。
- 2026-12-23：第 5 条合了（[PR 92](https://github.com/Maimai-l/white-board/pull/92)）。第 4 条的 B2 合了（[PR 90](https://github.com/Maimai-l/white-board/pull/90)），B7、B8 在 `claude/pdf-content-state`
  返工，批注盖住笔迹在 `claude/export-over-annotations`。第 2 条复核过，补完三处小的就合；第 3 条审查没过，返工中。
  两条合完才能发版：第 2 条让第二个实例起不来，说明原因的窗口在第 3 条里。
  036 合了，界面文件空出来，第一批合完就开第 9 条。
- 2026-12-23：第 8 条做完（`claude/test-probe`）。五个文件、`support.py`、`screen.py` 里直接写 `whiteboard.*` 的地方从 411 处
  降到 0，整个 `tests/e2e` 从 944 处降到 533 处。
  约定写在 `tests/e2e/probe.js` 开头：先看页面显示和发出的请求，看不到的才走 `__t`；函数按用例想知道什么起名，只返回值，
  不把应用的对象交出去。应用内部换了写法，只改这一个文件。
  计数在 `tests/test_page_internals.py`（`make fast`），清单是 `tests/e2e/page_internals.json`：多一处就红，少了要改小
  （`python3 tools/page_internals.py --write`）；`python3 tools/page_internals.py <文件名>` 列出是哪几行。
  给第 9 条：动到哪个字段，先改 `probe.js`；还直接读内部的文件看清单，最多的是 `test_picker`、`test_doc_pages`、`test_mac_select`，
  拆到笔具盘、翻页、选项条之前，把对应的文件照样改过来。
- 2026-12-23：第 7 条除了 iPad 都做完（`claude/kernel-prototype`，只在 `kernel/` 里，没有接进应用）。库从 Loro 换成 yrs，理由和两边的数字在
  `kernel/README.zh-CN.md`。同步内核和文字框的契约测试 80 条全过，包括现在的实现还没做到的。在测试 Mac 上编译、测试过；
  iPad 和 xcframework 没有做，等接进应用时用 CI 的 macOS 机器。接入前的四件事列在「第三批」下面。
- 2026-12-23：第一批除 `claude/lost-ink` 外都合了。合了的：第 2 条（PR 94）、第 3 条（PR 103）、第 4 条的 B7、B8（PR 99）和批注（PR 102）、
  第 7 条（PR 101）、第 8 条（PR 97），另有 036、038、字号菜单重叠（PR 98）、表情的粗体（PR 100）。
  在做的，都算 1.3.1：
  - `claude/lost-ink`：独立审查退回，修回执丢失加重启后文字重复、`stale` 丢笔迹。合了以后做存储收尾（R4 重读、R9、R11、
    `take_copies` 通知、文件不在时改名返回失败）、A20、A21，和剩下的界面用词（`app.js`、`text-tool.js`、`ShellViewController.swift`、
    `ui-boards.js`）。
  - `claude/refresh-keeps-ink`：断线时写完马上刷新会丢字，两个标签页、换题瞬间、插删页后的撤销。接在 `lost-ink` 后面。
  - `claude/partial-form-export`：独立审查退回，修共用资源删多了、删漏了。
  - `claude/backup-space`：备份的空间算少了，提示的数字偏小。
  - `claude/ui-state-coverage`：把所有菜单、面板、对话框摆进显示检查；合了以后开第 9 条。
  做完就进 1.3.1、不为它推迟的：`claude/export-many-links`（B21）、`claude/emoji-export`（B19）。
  `claude/native-canvas-prototype` 是给用户在 iPad 上比较的原型，不进应用。
- 2026-12-23：1.3.1 的几条都做完了：`lost-ink`、`refresh-keeps-ink`、`partial-form-export`、`export-many-links`、`byte-names` 合成一个 PR
  进 `dev`（一条接一条叠着做的），`backup-space`、`ui-state-coverage`、`emoji-export` 早一步合了。
  发版后做：存储收尾、剩下的界面用词、第 9 条、B16 到 B18、B20 和 033「进展」里记着没修的，然后第二批。
- 2026-12-24：第 13 条做了 pdfium 的部分（`claude/pdfium-process`，033 的 B1）。读原件、画页面、量字号、把笔迹画成图、
  现画表单域的外观、核对导出的页，全在子进程里做：`docworker.py` 是子进程，`docproc.py` 是应用这边（开、限时、限内存、重开、
  记住老是失败的页）。坏 PDF 不再拖垮应用，应用自己的进程里不加载 pdfium。
  画得慢的正常图纸、闲着时没了的子进程、高清晰度才放不下的扫描件都不算坏文件，规则写在 `docproc.py` 开头和 `docs/protocol.zh-CN.md`。
  「取消」在接口里已经有了：`docproc.call(…, cancel=threading.Event())`，响了就结束子进程。服务端停下时 `docproc.close()` 之后不再接新的，换存储目录重开时 `reopen()`。
  还剩下的：
  - 整个导出流程（pypdf 写 PDF、拼压缩包、图片原件）搬进子进程：`docworker.OPS` 里加一个函数，笔迹和选项当参数，
    写到调用方给的路径，每页 `task.at`、`task.give` 报进度。现在导出 PDF 时应用自己的进程仍要用 pypdf 读原件，
    它是纯 Python，坏文件只会抛错或者慢，不会带走应用。
  - 取消按钮：等设计稿。导出对话框关掉时，现在服务端会继续做完。
  - C5（照片的 EXIF 方向、透明 PNG 变黑底）没有动。
- 2026-12-24：第 9.1 步做完（`claude/ui-skeleton-1`）。`app.css` 切成 `css/` 下 14 个文件，顺序写死在 `tests/test_styles.py`。
  核心和附属的界线写在 `tests/test_parts.py` 的 `CORE`：核心的文件不能 import 附属模块，要用就走 `parts.js` 的 `part()`、`build()`。
  附属的是白板库、设置、触摸设备的外框、笔具盘、Mac 选项条、套索、文字、描边、页码滑条、尺子、导出、导入、录制。
  给后面几步：新加的 `tools-state.js`、`overlays.js` 是核心，加进 `CORE`；加附属模块时在 `parts.js` 登记，并加进
  `tests/e2e/test_broken_parts.py` 的清单。没包住的：附属模块建好之后、点开时才抛的错，只记日志，那一下没有反应。
  首次打开的请求从 57 个变成 71 个。模拟局域网（每个请求 8 ms、50 Mbit/s）时，界面建好的中位数慢了 10 到 40 ms（原来 360 到 500 ms），
  多出来的是样式的请求；本机直连量不出变慢。真机上觉得慢的话，把样式并成更少的文件。
- 2026-12-24：第 9.2 步做完（`claude/tool-state`）。`tools-state.js` 存唯一一份：手里的工具、每支笔的颜色和粗细、哪种橡皮、文字工具
  开没开、哪些工具用不了，存取本机的那份也归它。`ui.tool`、笔具盘的 `current` / `tools` / `textTool` / `_lastSync`、`ui.textToolOn`、
  `ui.brokenTools` 都没有了（笔具盘的字段换成直接读写它的）。`pad.tool` 是推给手写板的，只有 `app.js` 的 `followTools` 写；
  inksync 的接口没有动。`mac-strip.js` 里没有工具状态，不用改。
  没有收进来的：文字下一个新框的字号和颜色（`text-tool.js`），套索、文字工具自己的 `active`（由 `followTools` 摆），
  尺子开没开（笔具盘的 `rulerOn` 和 `ruler.js` 各一份，不属于工具）。
- 2026-12-24：第 9.3 步做完（`claude/overlays`）。`overlays.js` 是一个栈：菜单、弹出框、面板、对话框（确认框、只读提示、030 的提交窗口、
  放大的截图、登录窗口，都走 `present`）打开时 `openOverlay` 登记，window 上只有它听按键、按下和失焦。最上面是看起来在最上面的那个：
  照样式里的 z-index 排，一样时后开的在上（触摸设备的面板是 6，画在对话框 3 上面，所以 Esc 先关面板）。
  按键变了的：面板、菜单、颜色面板开着时，E、⌘Z、⌫ 不再落到后面的白板上；9.2 里「颜色面板开着按 E 就换工具并关面板」改成先关面板才换。
- 2026-12-24：第 9.4 步做完（`claude/overlays-library`），第 9 条到此做完。导出、导入、调整页框、白板库、新建白板的面板、只读查看应用白板、
  笔具盘的弹层都交给 `overlays.js`；`dialogOpen()`、`menuOpen()`、`coverOverlays()` 删掉了。window 上听按键的只剩两处：
  `overlays.js`，和 `app.js` 里白板自己的快捷键（有任何一层开着时都不收），`tests/test_overlay_rules.py` 查。
  - 一层自己的快捷键写在登记时的 `keys` 里（白板库的 ⌘N、⌘F、回车，导入的回车，调整页框的 ⌘+ ⌘− ⌘0）；要照样传到后面的写在 `through` 里
    （调整页框和只读查看时按住空格拖动）。白板库被广播整个重画时 `node` 用 getter 跟着换，登记的还是同一层。
  - 按键变了的：调整页框时按 Esc 等于「完成」（以前没反应）；笔具盘的弹层开着时按 E、⌘Z 没反应，先按 Esc 或点外面关上
    （9.2 里是换工具并关掉它，那几行没有别的情况会走到，一起删了）。
- 2026-12-25：第 12 条做完（`claude/content-kinds`）。三张表：`inksync/kinds.py`（校验、存盘的字段和文件版本）、
  `whiteboard/contentkinds.py`（导出 PDF、PNG；登记一次连同前一张一起登记）、`inksync/web/kinds.js`（外框、画、缩放、橡皮、发送的字段）。
  加一种新内容：前后端各写它自己的文件，再各登记一行；`tests/stamp_kind.py`、`.js` 是只在测试里登记的一种，照着它加。
  「属于哪个组」「是否锁定」以后加在两边的 `COMMON` 里。规矩和不认识的种类怎么处理写在 docs/format.zh-CN.md「内容种类」。
  - 修了两个原有的问题：像素橡皮会给文字框记遮罩，后来挪到字下面的笔迹被挖掉一道；不认识的种类读进来就变成钢笔、字段全丢。
  - 没改的：合并同一个框里的字（`textmerge`）、日志里数文字框、套索和文字工具里「单独选中一个文字框」的界面逻辑，只和文字有关。
  - 给 035：图片要画在笔迹下面，现在各种内容都按 `n` 从小到大画，这个次序还要定；图片文件的上传、存放和备份不归登记表。
  - 独立审查又找出几处，同一天修了：旧页面的缓存缺字段，新页面接着用会存成钢笔；清空后撤销的消息太大送不到；擦不掉的内容带着遮罩；
    分页照 `w` 外扩、停不下来；解除过只读的白板过两分钟又锁上。
