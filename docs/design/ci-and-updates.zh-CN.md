# 模块化 CI 与 Sparkle 增量更新

这份设计回答两件事：一次改动多快能得到可信的结果，以及合进 dev 的改动多快能装到 Mac 上。
目标是 agent 一天可以迭代很多轮，每一轮都有完整的门禁，并在一小时内自动装到 Mac 上。

## 1. 现状和问题

| 问题 | 证据 |
| --- | --- |
| 同一个提交跑三遍 | `2c62f30` 同时推到 `claude/*`、`dev`、`stable`，测试跑了三次（#181–#183） |
| 每次都等最慢的那组 | `pytest` 一个 job 装依赖 40 s、跑 2 分半，其他 job 早就结束 |
| 不能只跑一部分 | 只有「全跑」；改一行文档也装浏览器 |
| 失败看不到现场 | 没有运行摘要，失败没有截图 |
| 打包和测试脱节 | `build-macos.yml` 不等测试，打 tag 才发布 |
| 每次更新下整包 | 旧更新器从 GitHub Release 下 zip，约 90 MB；没有 tag 就没有更新 |

## 2. CI：一个 workflow，按需挑 job

`.github/workflows/ci.yml` 取代 `tests.yml`、`ipad-check.yml`、`build-macos.yml`。

```
工作分支：                              dev 和 tag：
            ┌─ checks                               ┌─ checks ────┐
            ├─ unit                                 ├─ unit ──────┤
            ├─ e2e ×3                               ├─ e2e ×3 ────┤
plan ───────┼─ webkit                  plan ────────┼─ webkit ────┼──► updates：打包 + 发布 ──► release（只有 tag）
            ├─ js                                   ├─ js ────────┤    （一台 macOS 机器）
            ├─ inksync                              ├─ inksync ───┤
            ├─ ipad（没打包时）                     └─ extension ─┘
            ├─ package：打包 + 演练发布
            └─ extension
```

两种情况最后都有一个 `checks completed`（第 2.4 节），看它一个就知道这次运行算不算通过。

### 2.1 plan：决定跑哪些 job

`tools/ci_plan.py` 是唯一的决策点，输入事件、改动的文件、提交说明和手动输入，输出每个 job 跑不跑。
它是纯函数，规则有白盒测试（`tests/test_ci_plan.py`）。

| 改动 | 跑的 job |
| --- | --- |
| 只改文档（`*.md`、`docs/**`、`*.txt`） | checks |
| `whiteboard/**/*.py` | checks、unit、e2e、webkit |
| `run.py` 和 Mac 窗口、菜单、Sparkle、打包进应用的资源（`whiteboard/` 下的 `app.py`、`appmenu.py`、`titlebar.py`、`sparkle.py`、`resources.py`、`ipadshell.py`、`runner.py`、`__init__.py`） | checks、unit、e2e、webkit、window、package |
| `whiteboard/web/**`、`packages/inksync/inksync/web/**` | checks、unit、e2e、webkit、js |
| `packages/inksync/**` | checks、unit、inksync、e2e、webkit |
| `tests/js/**` | checks、js |
| `tests/**`（其余） | checks、unit、e2e、webkit |
| `ipad/**` | checks、ipad |
| `packaging/**`、`requirements.txt`、`requirements-package.txt`、`requirements.lock` | checks、unit、package |
| `extensions/**` | checks、extension、e2e |
| `.github/workflows/` 下 `ci.yml` 以外的 | checks、unit（它们自己会跑） |
| 其余的 `.github/**`、`tools/ci_plan.py`、`Makefile`、`requirements-test.txt`、`requirements-test.lock` | 全部 |
| 认不出的路径 | 全部（宁可多跑） |

工作分支上改了应用代码不打包（2026-12-09 起）：打包 job 在 macOS 机器上，排队常常比测试本身还久，
而打包坏掉很少见。发 alpha 时总会打包，坏了在那次运行里发现，按红的 CI 处理。

「改动」指什么：

| 推到哪 | 和谁比 |
| --- | --- |
| 工作分支 | 和 `origin/dev` 的分叉点，也就是整个分支改了什么，每次推送都一样 |
| `dev` | 上一次推送 |

2026-12-23 之前工作分支只比这一次推送：先推代码再推文档，后一次只跑 checks，前一次又被它取消，代码没测过却是绿的。
代价是带着代码的分支每次推文档也要再跑一遍测试。找不到分叉点（浅克隆、没有 `origin/dev`）时跑全部，并留一条警告。

覆盖规则，优先级从高到低：

1. 推到 `dev` 的提交说明里有 `[alpha]`，或推 tag：全部，然后发布。alpha 和正式版都必须过完整门禁。预发布 tag 只发到 alpha 通道，和以前「预发布版不推给用户」一致。
   tag 指向的提交已经在 `dev` 或热修复分支上通过的 job 不再跑一遍（2026-12-25 起，`passed_jobs`）：按这个提交的检查记录逐个 job 看，
   有失败、取消、跳过、还在跑的照旧跑，记录拿不到就全部跑。checks 和打包总是跑：前者在 tag 上多查更新日志，后者打的是要发的那个包。
   发版前最后一个提交常常只写更新日志，它的测试在 `dev` 上跳过了，所以再往前最多看 10 个提交（2026-12-26 起，`passed_before`）：
   前面的提交通过、之后改的文件按下面第 4 条的规则用不着这个 job，就算通过；离得近的那次没过，更早通过的不算。
2. 手动运行时填的 `jobs`（如 `e2e,webkit` 或 `all`）。
3. 提交说明里的 `[ci: e2e,webkit]` 或 `[ci: all]`。
   工作分支上这样挑，按改动还该跑的 job 没跑全时，`checks completed` 是红的：可以先快快试一次，但不能当成通过。
4. 按改动的文件。拿不到改动列表，跑全部。
   推到 `dev`、没有标 `[alpha]` 的：只改文档的只跑 checks；动了代码的再加上所有不用 macOS 机器的 job
   （几个分支各自是绿的，合在一起不一定），不发布。

2026-12-22 起 alpha 不再每次合并都发：71 次合并里 13 次只改文档，也各发了一个没有变化的 alpha；
用户也试不过来。现在攒一批、在测试 Mac 上测过再发。

checks 总是跑。package 需要 iPad 外壳，所以 package 跑时 ipad 也跑。

### 2.2 job 的分工

| job | 内容 | 机器 |
| --- | --- | --- |
| checks | ruff 规则（只开语法错误、未定义名字这类真错误，以及吞掉异常的 S110、BLE001）和 `ruff format --check`+ CHANGELOG 和提交说明的检查 + 锁文件是不是最新的 | ubuntu |
| unit | `pytest tests --ignore=tests/e2e` | ubuntu |
| e2e | `pytest tests/e2e`（Chromium），按文件分成三份在三台机器上并行跑 | ubuntu ×3 |
| webkit | 带 `@pytest.mark.webkit` 的用例（主要流程）用 WebKit 再跑一遍 | ubuntu |
| js | `node --test tests/js` | ubuntu |
| inksync | 单独安装 inksync 再测，确认它不依赖白板应用 | ubuntu |
| ipad | 编译 iPad 外壳，打成 IPA（只在不打包时单独跑） | macos-26 |
| window | 从源代码打开真正的 Mac 窗口，点到设置，核对二维码、权限和存储位置都在（`packaging/check_window.sh`、`whiteboard/windowcheck.py`）。改到窗口的分支、发 alpha 和打标签时跑，没过不发布；不发布的合并不跑（省一台 macOS 机器） | macos-26 |
| package | 只在工作分支上：打包（`.github/actions/package`：编译 iPad 外壳、PyInstaller 打包、放入 Sparkle、签名、冒烟测试、压缩），接着演练发布 | macos-26 |
| extension | 打包浏览器插件 | ubuntu |
| updates | 只在 dev 和 tag 上，等其他 job 都过了：在同一台机器上打包（同一个 `.github/actions/package`），再生成 appcast 和增量包，发布到 GitHub Pages | macos-26 |
| release | 发 GitHub Release（只有 tag） | ubuntu |
| live | 发布之后等线上能更新到这个构建 | ubuntu |
| completed | 显示为 `checks completed`：该跑的 job 是不是都跑了、都通过了 | ubuntu |

### 2.3 触发、并发和缓存

- 触发：推送到 `dev` 和 `claude/**`、推 tag `v*`、手动。不监听 PR：PR 都来自本仓库的分支，push 那次运行已经覆盖，检查结果显示在 PR 上；两个都监听时同一个提交跑两遍，macOS 机器要排两份队。`stable` 只接收已经在 dev 通过的提交，不再单独跑测试。
- 正式版（2026-12-23 起）：`stable` 一更新，`.github/workflows/release-tag.yml` 就运行 `tools/release_tag.py`：核对版本号、更新日志和这个提交在 dev 上的 CI，打 `vX.Y.Z` 标签，再用 `workflow_dispatch` 在标签上启动 `ci.yml`，由它跑完整门禁并发布。之前标签要人推，而云端会话推不了标签，每次发版都卡在这一步。
  - 不直接在 `stable` 的推送上发布：`github-pages` 环境只允许 `dev` 和 `v*` 标签（第 4 节）。
  - 要手动启动 `ci.yml`：GitHub 规定用 `GITHUB_TOKEN` 推的标签不触发别的工作流，`workflow_dispatch` 除外。
  - 版本号忘了改、更新日志没收完、dev 上不是全绿、这个提交发过 alpha（第 3.3 节）时失败，不打标签。失败后可以直接重跑，不会重复发布。
  - 预发布 `vX.Y.Z-rc.N` 仍然靠推标签。
  - 热修复（2026-12-24 起）：正式版里有必须马上修的问题，而 `dev` 上还有没准备好发的改动时，从 `stable` 拉 `claude/hotfix-X.Y.Z`，只放这一处修复。`release_tag.py` 也认这个分支上全绿的那次运行（提交说明写 `[ci: all]`）；标签上只补跑还没通过的 job（第 2.1 节）。发完把这个分支合进 `dev`，下次 `stable` 仍然可以快进。
- 并发：工作分支上新的推送会取消正在跑的那次（`cancel-in-progress`）。tag 和 `dev` 不取消，`dev` 上每个提交各跑各的：
  以前会取消，2026-12-21 有个改动合并后被后面两次合并连着打断，37 分钟才发出去。发布到 Pages 的步骤用一个独立的并发组排队，不取消。
- 依赖和缓存：一律从锁文件安装（`pip install --require-hashes -r …lock`），缓存用 `setup-python` 的 pip 缓存，键是锁文件。测试装 `requirements-test.lock`（本地 `make deps` 和 CI 同一份），打包和发布装 `requirements.lock`（应用依赖 + PyInstaller + cryptography）。锁文件由 `make lock`（`tools/lock_deps.py`，`uv pip compile --universal --generate-hashes`）从 `requirements*.txt` 生成，一份锁覆盖 macOS arm64 和 Linux x86_64；第一行记着输入的指纹，输入改了没重新生成时 checks 失败（`tests/test_dependency_lock.py`）。package 把 `pip freeze` 写进运行摘要，同一个提交两次打包可以直接对比（docs/backlog/006）。
- 浏览器测试（e2e、webkit）在 `mcr.microsoft.com/playwright/python:v<版本>-noble` 容器里跑（`.github/actions/playwright`）：浏览器和系统依赖都在镜像里。GitHub 机器上 apt 只有 60–220 kB/s，WebKit 要装 126 MB 系统包，第一次运行时装不完。make 仍在机器上跑，`PY` 换成容器里的 python。镜像版本取自 `requirements-test.lock` 里的 `playwright==` 版本；升级只改 `requirements-test.txt` 里那一行，再跑 `make lock`。
- 共用的安装步骤放在 `.github/actions/setup-python-deps`，每个 job 只写自己跑什么。
- macOS 机器：每排一次队要等 0、5 或 10 分钟，等满 15 分钟这个 job 就被取消（2026-11-19 前后 30 次运行的统计，docs/backlog/004）。所以串起来的 macOS job 越少越好：工作分支上只有 package 一个（iPad 外壳和发布演练都在里面，外壳的编译步骤在 `.github/actions/ipad-shell`，和单独的 ipad job 共用）；dev 和 tag 上只有 updates 一个，打包和发布在同一台机器上（2026-12-09 起：之前 package 和 updates 各排一次队，那天 updates 连着两次排满 15 分钟被取消）。代价是打包要等测试跑完才开始，测试分片之后只有 3 分钟左右。
- 每个 job 都有 `timeout-minutes`：卡住的 job 最多占几十分钟，而不是默认的 6 小时。

### 2.4 结果要能直接看

- `checks completed` 是最后的汇总（`ci_plan.py --verify`）。GitHub 把 skipped 当成通过，所以它对照 plan 的决定核对每个 job：
  该跑的没跑、被取消、失败，都是红的，并写明是哪几个。打包时外壳由 package 编译、发布时打包由 updates 做，
  这两种 skipped 算跑过。发布不等它，它也不改变 updates、release 什么时候跑。
- 每个 pytest job 输出 JUnit XML，`tools/ci_summary.py` 把通过数和失败的用例名写进运行摘要。
- e2e 的分片：`make e2e SHARD=2/3` 只跑三份里的第二份（`tests/e2e/conftest.py`）。按 `tests/e2e/durations.json`
  里各文件的时长分，让三台机器差不多同时跑完；新文件按平均时长算。加了很多用例、三份明显不匀时，跑一遍完整的
  `make e2e`，再 `make e2e-durations` 重新生成。
- e2e 和 webkit 失败时，把当时打开的每个页面截图，作为产物上传。文件名只留字母、数字、`-` 和 `_`。
- plan 把它的决定（每个 job 跑不跑、为什么）写进摘要，看一眼就知道这次为什么没跑某个 job。

**界面和上一版比**（044）：e2e 把每个菜单、面板、对话框的每个状态画一张图，传成 `screens-1` 到 `-3`，留 30 天。
合并时 `tools/github/compare-screens.sh` 取这个提交和 `dev` 的两套，`tools/compare_screens.py` 逐张比，相同的变化只列一次，
新旧并排。变了的每一处要在 PR 正文里写明原因，否则 `merge-pr.sh` 不合并。它不判断对错，只保证没有哪处变化没人看过。
比较不在 CI 里跑，不拖慢合并和发版。看不出来的：没有摆进截图的状态（`ui_surfaces.json` 只保证每个面板至少摆了一次）、
真的 Mac 窗口和 iPad 外壳才有的差别、新旧错得一样的地方。

### 2.5 本地一条命令

`Makefile` 的目标和 CI 的 job 一一对应：`make checks`、`make unit`、`make e2e`、`make webkit`、`make js`、`make inksync`，
`make test` 等于前面几个全部，`make fast` 是 checks + unit + js（不开浏览器，一分钟以内）。CI 的每个 job 调用同名的 make 目标，
本地和 CI 跑的是同一套命令。

## 3. 更新：Sparkle

### 3.1 通道

| 通道 | 何时发布 | 谁会收到 |
| --- | --- | --- |
| alpha | 合进 `dev` 的提交说明里有 `[alpha]`，CI 全部通过；预发布 tag `vX.Y.Z-rc.N` | 装着 alpha 构建的 Mac（开发者自己） |
| stable | 更新 `stable` 分支（CI 打 `vX.Y.Z` 标签）；自己推不带 `-` 的 tag 也可以 | 所有用户；alpha 用户也会收到更新的正式版 |

两个通道共用一个 `appcast.xml`。alpha 的条目带 `sparkle:channel=alpha`，正式版的不带。
应用通过 `allowedChannelsForUpdater:` 决定看不看 alpha：

- 配置项 `update_channel` 没写时，alpha 构建第一次启动把它写成 `alpha`，正式版构建写成 `stable`。
- 所以 alpha 用户装上一个正式版之后仍然留在 alpha 通道，不会掉回 stable。
- 切回正式版：把配置里的 `update_channel` 改成 `stable`。

### 3.2 版本号

| 字段 | alpha | 正式版 |
| --- | --- | --- |
| `CFBundleVersion`（Sparkle 比较用） | 构建时间 `YYYYMMDD.HHMMSS`（UTC） | 同左 |
| `CFBundleShortVersionString`（显示用） | `1.3.0-alpha.20261119.153012` | `1.3.0` |
| `whiteboard.__version__` | 同显示版本 | 同显示版本 |

- 用构建时间而不是 workflow 的运行编号：workflow 改名或重建时编号会从 1 开始，而时间只会增长。同样的代码先出 alpha 再发正式版，正式版的时间更晚，会被当作更新。
- 显示版本里带着构建时间，Sparkle 的对话框和「关于」面板里一眼能看出是哪一次构建，不需要另写版本显示器。
- `whiteboard/__init__.py` 里的版本号是下一个要发布的版本。发版后在 dev 上改成下一个版本号，并在 CHANGELOG 里加上 `(unreleased)` 那一节。平时的条目写在 `changelog.d/`，打 tag 之前用 `make changelog` 收进去，没收干净 tag 的 checks 会失败。

### 3.3 发布流程（publish job）

1. 打包（`.github/actions/package`），得到 `Whiteboard-<版本>.zip`。
2. 从 Pages 取当前的 `appcast.xml`（URL 带时间戳，绕过 CDN 缓存），下载它列出的完整包和增量包。
3. 写更新说明：dev 上的 alpha 用上一次发布以来的提交标题（站点上的 `published-commit.txt` 记着上次发布的提交），tag（正式版和预发布）用 CHANGELOG 里那个版本的一节（`packaging/release_notes.py`）。
4. `generate_appcast --channel alpha（正式版不加）--maximum-versions 3 --maximum-deltas 3 --embed-release-notes --download-url-prefix <站点>/`，
   私钥从 Secret 经标准输入传入（`--ed-key-file -`），不落盘，也不进日志。
5. 去掉文件已经不在的增量包条目：generate_appcast 会删掉从已不保留的版本出发的增量包文件，旧条目却还列着
   它们（2026-11-20 两次发布因此失败）。再删掉 appcast 不再引用的文件，核对签名，用 `upload-pages-artifact`
   和 `deploy-pages` 发布。
6. Pages 包叫 `github-pages-<第几次尝试>`：重跑这个 job 时上一次的包还在同一个运行里，同名的话 `deploy-pages`
   会因为「找到两个」失败，按尝试命名之后重跑也能过。部署前等不过滤的包列表（`deploy-pages` 查的就是它）连着三次
   列出这个包，最多等 2 分钟；部署还查不到就隔 30 秒、90 秒再试，最多三次。2026-11-25 两次发布因为刚上传的包
   列表里还没有而失败：第二次时按名字过滤的查询已经看得到，不过滤的列表还看不到，所以只等过滤的查询不够。
7. 部署后由单独的 `live` job 等线上真的能更新到这次的构建（appcast 里有它，包能下载、长度对），等 12 分钟还没有就失败，
   整次运行是红的。Release 不等它：安装包本身没问题，更新用下面的办法补。Pages 的 CDN 不看地址里的时间戳，
   最多给 10 分钟前的内容；部署一般会清掉缓存，所以多数时候马上就能看到。

**同一个提交只能部署一次。** `deploy-pages` 用提交号当版本，同一个提交第二次部署时 Pages 报成功，网站却不换。
2026-12-25 的 1.3.3 和候选 alpha 是同一个提交，运行全绿、Release 也发了，更新却没有上线。所以：

- 正式版的提交不能是发过 alpha 的那个，`release_tag.py` 会拒绝；在它后面加上写好日期的更新日志，就是新的提交。
- 已经碰上了：在 `dev` 的一个没部署过的提交上手动运行 `ci.yml`，`republish` 填原来那次运行的编号。它取回那次签好名的
  整个站点（只保留 1 天），核对比线上新、不会丢掉线上已有的版本、签名都对，再部署；不重新打包。
  补之前不要发别的 alpha：线上更新了就不让换。

增量包：每个新版本对前 3 个版本各生成一个，Python 运行时和依赖基本不变，所以增量包通常只有几 MB 甚至更小。
没有增量包可用时（跳了很多版本）Sparkle 下载完整包。

### 3.4 演练（其他分支）

在 `claude/**` 等分支上，发布以演练模式运行，作为 package job 的最后几步，不发布任何东西：

1. 生成一对临时密钥。
2. 复制一份应用，改掉版本号和一个文件后重新签名，作为「下一个版本」。
3. 用两个版本跑 `generate_appcast`，确认生成了增量包和带签名的 appcast。
4. 用 `BinaryDelta apply` 把增量包应用到旧版本上，确认结果和新版本逐项相同（`appcast.py treediff`：每个文件的 SHA-256 和可执行位、每个符号链接的指向；不用 `diff -r`，macOS 26 的 diff 会跳过包内的目录链接却仍返回 0）。

这样 Sparkle 的整条发布链路在每个分支上都有验证，而不是等到 dev 上才第一次出错。

### 3.5 应用里

- `whiteboard/sparkle.py` 用 PyObjC 加载 `Contents/Frameworks/Sparkle.framework`，在主线程创建 `SPUStandardUpdaterController`。
- 「检查更新」按钮交给 Sparkle 的对话框。Sparkle 不可用时（从源码运行、本地构建没嵌入、没配置公钥、加载失败）没有自动更新，按钮上方说明原因：源码运行提示用 `git pull`，打包的应用写出原因并指向「更新日志」。
- Info.plist：`SUFeedURL`、`SUPublicEDKey`、`SUEnableAutomaticChecks`；alpha 构建 `SUScheduledCheckInterval` = 3600 s、`SUAutomaticallyUpdate` = YES（自动下载，退出时安装），正式版每天查一次。
- 应用不是沙盒应用，Sparkle 的 XPC 服务用不上，打包时删掉。

### 3.6 签名

- 默认 ad hoc 签名。`packaging/sign_app.sh` 由内向外签：`Autoupdate`、`Updater.app`、`Sparkle.framework`，最后是应用本身，保留各自的 identifier、entitlements 和 flags，并在日志里打印 designated requirement。
- 仓库 Secret 里有 `MAC_CERT_P12`（base64）和 `MAC_CERT_PASSWORD` 时，改用这张自签名证书：建临时钥匙串、设好 partition list、签完删掉。证书保持不变的话，每次更新后系统权限不用重新允许。
- 更新的真实性由 EdDSA 签名保证：从 ad hoc 换成证书时，Sparkle 照样接受更新。

### 3.7 从旧更新器过渡

现有 1.2.0 用户的应用里只有旧更新器，它只认 GitHub Release。第一个带 Sparkle 的正式版照常发 GitHub Release，
旧更新器把用户带到这个版本，之后由 Sparkle 接手。所以 release job 和 GitHub Release 里资产的名字不能改。

旧更新器的代码（`whiteboard/updater.py` 和它的更新对话框）在 1.3.0 里就删了，没有等到下一个正式版：
1.2.0 升级用的是 1.2.0 自己的那份代码，跟 1.3.0 里有没有它无关；而 1.3.0 起打包的应用总是带着 Sparkle
（package job 里 `--check-updater` 加载不了就失败），留在 1.3.0 里的旧更新器只在从源码运行时才走得到，
那时它本来就不工作。

## 4. 需要仓库主人做的事

| 事项 | 在哪里 | 不做的后果 |
| --- | --- | --- |
| 生成 EdDSA 密钥：Sparkle 包里的 `bin/generate_keys`，再用 `generate_keys -x 文件` 导出私钥 | 自己的 Mac | 不能发布更新 |
| 私钥存成 Secret `SPARKLE_ED_PRIVATE_KEY` | 仓库 Settings → Secrets | publish 跳过，摘要里写明原因 |
| 公钥（`generate_keys -p` 打印的一行）交给 agent，提交为 `packaging/sparkle-public-key.txt` | 仓库里 | 打出的应用不带 Sparkle 配置，不会自动更新 |
| 开启 Pages，来源选 GitHub Actions；`github-pages` 环境允许 `dev` 分支和 `v*` tag | 仓库 Settings → Pages / Environments | 发布这一步失败 |
| （可选）自签名证书 `MAC_CERT_P12`、`MAC_CERT_PASSWORD` | 仓库 Settings → Secrets | 继续用 ad hoc 签名 |

公钥是公开的，所以直接放在仓库里，少一步设置。私钥只在你自己的 Mac（登录钥匙串）和仓库 Secret 里。丢了私钥，已安装的应用就收不到之后的更新，只能手动装一次新版本。

## 5. 验证

| 项目 | 怎么验证 |
| --- | --- |
| plan 的规则 | `tests/test_ci_plan.py` 白盒测试 |
| 各 job 能跑通 | 推到工作分支，看每个 job 的结果 |
| 应用在真正的窗口里认得出自己是 Mac 应用（1.3.3 没认出来，浏览器测试全绿） | window 从源代码看一遍；package、updates 里用打出来的应用再看一遍，没过就不发布 |
| 打出来的应用带着能加载的 Sparkle | package 里的冒烟测试：`--check-updater` 输出加载结果和配置 |
| 增量包能用 | publish 演练：BinaryDelta 应用后逐字节相同 |
| 真机上自动更新 | 只能在 Mac 上：装一个 alpha，再发一个，一小时内应收到更新；写进发版检查表 |
