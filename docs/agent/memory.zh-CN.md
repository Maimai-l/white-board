# 合作记忆（给 agent 看）

CLAUDE.md 写的是长期规则；这里记的是和用户合作中学到的东西、踩过的坑、手上没做完的事。
上下文压缩或新开会话之后，靠这份文件接上。**学到一条、踩到一个坑、留下一件没做完的事，当场写进来，
和那次改动一起提交。** 过时的条目直接删，不留历史（历史在 git 里）。

## 接力顺序

1. CLAUDE.md
2. 本文件
3. `docs/backlog/README.md`（每条需求的状态）和[白板需求池](https://claude.ai/artifact/SDGbJjVwBENjJ2mmUJVRuK)的「新需求」
4. 开着的 PR：`gh api "repos/Maimai-l/white-board/pulls?state=open" --jq '.[] | "\(.number) \(.title)"'`
5. dev 最近一次运行和 appcast 最上面的版本：
   `gh api "repos/Maimai-l/white-board/actions/runs?branch=dev&per_page=1" --jq '.workflow_runs[0] | "\(.display_title) \(.conclusion)"'`，
   `curl -s https://maimai-l.github.io/white-board/appcast.xml | grep -o "shortVersionString>[^<]*" | head -1`

## 用户的偏好（从反馈里学到的）

- **界面照苹果的惯例。** 用户对不按惯例的界面反应很强烈：按钮背后的圆底、设计稿里没有的彩色圆点、
  同一个界面两个地方设置同一样东西、两个弹窗叠在一起互相遮住，都被骂过。拿不准时按 macOS / iPadOS
  系统设置和自带应用的做法。
- **改界面先画设计稿**，用户确认再写代码，做完拿截图和设计稿对照。设计稿用 Artifact 的 Design 类型，
  照应用自己的样子画；账号里的 ENDFIELD 设计系统是别的项目的，不用。
- **能连白板的不只是 iPad**：局域网里任何设备的浏览器都能打开。管所有设备的地方写「其他设备」，不写 iPad。
- **总设置和白板设置并存**，像 iPhone 的控制中心和系统设置：白板库左下角有完整的设置，白板设置面板里
  常改的几项照样留着。
- **每台设备自己的偏好开关放在「更多」菜单**（Mac 工具栏的更多、iPad 笔具盘的「…」）：用手指绘图、形状识别、
  页码滑条，各自记在这台设备上，只在用得上的白板上出现。
- **iPad 上 Pencil 只用来写字**：界面控件（页码滑条）不响应 Pencil，只认手指和鼠标。
- **Mac 窗口照 Mac 表单的惯例**：对话框后面变暗的地方能拖窗口，点暗处不关对话框。
- **汇报用中文，先说结论**；发了 alpha 一定给版本号，并说明用户要在真机上试什么。用户在真机上验收，
  发现问题会直接说「紧急」，紧急的先做。
- **新功能都要有配套的测试**（用户 2026-12-10 明确说的）：不只是 bug，新功能的每个行为都要有黑盒测试。
- **用户拿不准的交互，两种都做、用开关比较**：用户只有一台设备，「A/B 测试」就是同一台设备上切换着用。
  开关放在「更多」菜单（每台设备自己记），用户定下来之后没选上的那种连同开关一起删掉。
- **设计要先想难的情况，不能只画顺利的样子**（文字输入的设计稿被退了四次才学到）：
  - 画设计稿前先列难例清单：花背景和深色页面、扫描件、极端缩放、中文输入法组字、两台设备同时改、撤销、
    用户手抖拖出的怪尺寸。每一条写明怎么处理，再画。
  - 用真实材料（用户的 PDF、真实笔记）画和验证，不用专门挑的干净示范内容。
  - 靠「认」的功能（识别线条、形状）先拿一批真实样例做原型、量乱认的比例，再决定做不做、做多大；
    宁可漏认，不可乱认，并且给开关。
  - 两种交互的区别要让用户一眼看出来：并排画「之前、过程中、之后」，能做成可操作的原型更好。
  - 一次把完整规则交给用户看，不要用户挑一处改一处。
- 需求的方式有好几种选择时先问用户选哪种（例如快速翻页选了右侧页码滑条），选定后自己定细节，在汇报里说明。

## 踩过的坑

- **dev 上的运行没有通知。** 合并之后直接盯那次运行的结论
  （`actions/runs?head_sha=<合并提交>&branch=dev`），不要只等 appcast 出新版本：失败了只会表现为「一直没出」。
- **GitHub Pages 部署**：刚上传的包要过一会儿才出现在列表里；按名字过滤的查询和不过滤的列表更新快慢不同。
  现在 ci.yml 等不过滤的列表、部署失败再重试（docs/design/ci-and-updates.zh-CN.md 3.3 节第 6 步）。
- **macOS 构建机偶尔排不上**（「not acquired by Runner … even after multiple attempts」）：不是代码的问题，重跑一次。
- **测命中、按住时长，要用真输入。** `support.FIRE` / `draw` 直接往 `#stage` 发事件，测不出盖在上面的界面
  截走输入；Playwright 的 `tap()` 没有按住的时间。用 `finger_tap`、`finger_hold`、`finger_drag`、
  `touch_frames`（CDP 真触摸）和 `pencil_stroke`（CDP 真笔）。
- **iPad 会丢手指的 pointerup**（捕获被系统拿走时），手势里留下「幽灵手指」，缩放方向就乱了：
  `input.js` 的 `dropStaleTouches` 管这个，别删。
- **测 iPad 上 Pencil 之后紧接着用手指**：Pencil 抬起后 0.5 秒内手指算手掌（`PALM_GRACE`），测试里先等
  `!whiteboard.input.penActive()`，不然手指被当成手掌忽略，看着像功能坏了。
- **展开复制一条笔画（`{...stroke}`）会把 stroke.js 缓存的轮廓（`_pts` `_path` `_bbox`）一起带过去**：
  点改了、轮廓没变，笔迹留在原处。新笔画要去掉 `_` 开头的字段（selection.js 的 `dropCache`）。
- **`#ui > *` 给 `#ui` 的每个直接子元素都开了 `pointer-events: auto`**，权重比单个类名高：盖在白板上、平时不该接输入的
  东西（页码滑条）要写成 `#ui > .xxx { pointer-events: none }`，否则它看不见也照样截走 Pencil 和鼠标。
- **`el()` 的子元素会跳过 null，`node.append(null)` 却会插进一段文字「null」**：可能为空的元素
  （例如白板库的返回按钮）先判断再 append。
- **送进 perfect-freehand 的点不能抽稀**：轮廓是按点一路平滑出来的（streamline），少了点整条线往弯的内侧收、
  收尾的急弯短一截。导出曾经先抽稀，和屏幕差到三十个单位。抽稀它输出的轮廓也不行（那是贝塞尔控制点）。
- **窗口的 resize 事件不可靠**（iPad Safari 台前调度、分屏）：画布大小只在 resize 里量，窗口变了没收到就整幅拉伸。
  pad.js 用 ResizeObserver 盯书写区域，落笔时再核对一次；测试里吞掉 resize 来模拟（test_window_resize.py）。
- **测文档板别只用整数尺寸的纸**：真 A4 是 595.28 × 841.89，加起来有浮点尾数。服务端整块换白板时画布要原样
  通过 inksync 的清洗（两位小数），`doc_canvas` 没取整时 11 页 A4 的空白页就删不掉。
- **Pillow 的 `ImageDraw.polygon` 按 even-odd 填充**：笔画轮廓自己叠住的地方会破洞。要 nonzero 就交给 pdfium
  画（inkraster.py 现在把 PDF 的内容流交给 pdfium 渲染）。
- **macOS 机器排不到 15 分钟就取消**（2026-12-09 发 alpha 时连着两次）：`updates` 被取消不是代码问题，
  `rerun-failed-jobs` 重跑。dev 上打包已经并进 updates，一次发布只排一次 macOS 的队。
- **CI 的浏览器测试在容器里跑**（`docker exec`，见 `.github/actions/playwright`）：环境变量只有列出来的才进得去。
  给 pytest 的设置用命令行参数（例如 `--shard`），别只靠环境变量；端到端分片第一次就因此每台都跑了全部。
- **`page.wait_for_function` 不等 Promise**：函数返回 Promise 时当成真值马上返回。要等动画，等一个同步能读到的条件
  （例如 `!whiteboard.viewAnim`）。
- **两个页面的测试里，不在最前面的那个 Chromium 不跑动画帧**：在它上面点了按钮要等动画的，先 `bring_to_front()`。
- **真手指的触摸落在 `#stage` 里面的画布上**，不是 `#stage` 本身：判断用 `stage.contains(target)`。
- **只量一次的性能测试会误报**：CI 共享机器偶尔一抖，量几次取中位数。
- **提交说明只能写英文**（tests/test_release_notes.py 会拦），推之前跑 `make checks`；不能 force push。
- **iPad 外壳的更新**：alpha 的版本号都一样，外壳靠源码指纹（`WBShellRevision`）判断要不要提示，只有
  `ipad/` 的代码变了才提示。用户需要手动重装过一次带这个逻辑的外壳（2026-11-22 告诉过用户，没确认装没装）。

## 手上没做完的事

- iPad 尺寸的导出对话框：需要先画设计稿给用户确认，还没开始。
- 文字输入与编辑（backlog 023）：设计稿 https://claude.ai/artifact/LiBaaZt6iZ1G9fdmF6SyKh 等用户确认，确认后开工；做之前先读 023 里「agent 定的」。
- 认 PDF 填写线（backlog 024）：先做原型量准确率，要用户提供几份真实的作业或讲义 PDF。
- 等用户在真机上确认的（发版检查表里有对应条目）：
  - 白板库里点一下打开白板、长按文档页加空白页、页码滑条（含 Pencil 不拖滑条）；
  - 双指缩放方向（幽灵手指的修复）；
  - Mac 上导入对话框后面拖动窗口；
  - 外壳在 alpha 之间提示更新（要先手动重装一次外壳）；
  - 文档白板页间空隙写不上（alpha 1.3.0-alpha.20261202.042208）；
  - 套索：圈选、拖动、拉角、双指捏合、菜单、粘贴、Mac 右键和快捷键（alpha 1.3.0-alpha.20261202.043726）。
  - 导出和屏幕对得上：同一块白板导出 PDF 和 PNG，和屏幕上对照收尾的弯、交叉处，PNG 没有白圈白缝
    （alpha 1.3.0-alpha.20261206.061730）；
  - 跳到其他设备在看的地方：两端的设备名单和「前往」；空白页删得掉（用户那块 11 页 A4 的白板）；iPad 半屏 Safari
    笔迹落在笔尖底下（不行就要「[诊断]」日志）（三项都在 alpha 1.3.0-alpha.20261209.145718）；
  - 白板库顶上的返回按钮「‹ 白板名」：Mac 窗口里点它不拖动窗口、iPad 上手指点它回到白板（alpha 1.3.0-alpha.20261204.101621）。
