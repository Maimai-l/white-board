# 踩过的坑：输入、布局和界面

- **iPad 会丢手指的 pointerup**：`input.js` 的 `dropStaleTouches` 清幽灵手指，别删。
- **展开复制笔画（`{...stroke}`）会带上缓存的轮廓**（`_pts` `_path` `_bbox`）：新笔画去掉 `_` 开头的字段（`dropCache`）。
- **`#ui > *` 开了 `pointer-events: auto`**：不该接输入的覆盖层写 `#ui > .xxx { pointer-events: none }`。
- **`node.append(null)` 会插入文字「null」**（`el()` 会跳过 null）：可能为空的先判断。
- **resize 事件不可靠**（台前调度、分屏、转屏）：画布大小用 ResizeObserver 量，落笔时再核对。
- **关掉文字工具不走换工具**：输入层的接管还在，`onDown` 先看 `this.active`。
- **`hidden` 会被 CSS 的 display 盖掉**（`.icon-btn`、`.tf-btn`、`.pk-el`）：用 `style.display = "none"`。
- **笔具盘那份实现靠自己的画布关面板**，画布被摘掉了，点白板关面板由 pkpicker.js 的 window pointerdown 接。
- **真手指落在 `#stage` 里面的画布上**：用 `stage.contains(target)`。
- **性能先量再改，量主线程**：`tools/pan_bench.py`。拖动卡的大头是整张 2 倍屏画布每帧都变，手势中用 CSS 挪画布、停下再补。
  模拟只能比前后，真机感觉看诊断面板「画布 整屏 / 挪图层 / 补边」。
- **量翻页要用有内容的 PDF**（`tests/fixtures/paper_pdf.py`）：空白页量不出页图的开销，028 就是这样漏掉的。
  量的时候别改代码、别跑别的：服务和页面读的就是工作区里的文件，改到一半的也会被量进去。
- **图片 `onload` 只说明下载完了**，`img.decoding = "async"` 也只管插进页面的图：画到画布上时当场解码。先 `await img.decode()`。
- **iPadOS 15.6 的 WebKit 里 `createImageBitmap` 在主线程上当场解码**，内存不够时不报错、给一张 1×1 的空白图（照 7613 分支的源码，
  没在真机上量）。Linux 上的 WebKit 连 `img.decode()` 也占主线程，所以解码快慢不能拿它推断 iPad。
- **WebKit 留解码后的图有总量**（照同一份源码，正在用的约 96 MB），超过就扔，下次画又当场解码：多留页图不一定更快。
- **Mac 弹出面板的层级是 1**，低于消息条（4）：要一直看得见的东西别和面板抢右上角，消息条靠 `--notices-right`
  让到面板左边。
- **`.panel`、`.menu`、`.lib-btn` 几处共用**：改 Mac 面板的样子只写 `:root[data-chrome="bar"] .panel …`，
  改完把触摸设备的面板和白板库的设置页前后各截一张逐像素比。
- **导出和导入对话框共用 `.export-*` 的样式，Mac 和触摸设备共用一份 DOM**：Mac 的差别在 JS 里看 `this.desk`，
  样式只写 `:root[data-chrome="bar"] .export-…`。对话框里再开菜单时，按键先归菜单（`overlays.js`）。
- **Mac 的缩略图画布要和样式里的宽度一样**（一列 183、两列 85）：差一个像素，非高分屏上整张发虚。
- **Mac 顶栏下的选项条（`#props`）**：面板、缩放菜单碰到它就从它下沿开（`placePanel`、showMenu 的 `avoid`），
  消息条在它下面（`--strip-bottom`）；导出调范围时和工具一起藏起来。
- **`:is()` 的优先级取里面最高的那个**：往 `:is(.panel, .export-dialog)` 里加 `.dialog.ask`，整条规则压过了后面的
  `.export-footer .lib-btn`，导出的按钮矮了 4 点。只往里加单类。
- **Mac 的 `:root[data-chrome="bar"] .xxx` 压得过 `motion.css` 里的退场**：给新的弹层写进场动画没关系，新的退场规则要带 `!important`。
- **对话框自己接回车时，焦点在按钮上的要放过去**（`ui-import.js` 的 `keys`）：不然走到「取消」按回车，做的是主按钮的事。
- **白板库别处一变就整个重画**（`renderBoards`）：挂在某个按钮上的弹层，重画后要重新认按钮；
  Mac 上侧栏、顶栏、右边是分开更新的，加东西时看 `syncNav`、`updateHead`、`renderMain` 各管哪块。
- **Mac 顶栏左边 x < 80 的地方归窗口按钮**：绿灯画到 78，网页的按钮放进去就压着它、点不到。标题栏那一层虽然宽到 90，
  80 往右的点击照样落到网页上（在真窗口里用 `hitTest_` 和真点击试过）。浏览器里没有红绿灯，要在真窗口里看。
- **盖在白板上的东西都要管键盘**：快捷键挂在 window 上，画面盖住了照样收得到。新加菜单、面板、对话框时用 `showMenu`、`openPanel`、
  `present`，或者自己调 `overlays.js` 的 `openOverlay`，不要再在 window 上听按键（`tests/test_overlay_rules.py` 会红）：在捕获阶段听的
  几处互相拦不住（`stopPropagation` 对同一个目标没用），一次 Esc 会关掉两层。这一层自己有快捷键就给 `keys`（白板库、导入的回车、调整页框的缩放），
  要照样传到后面的给 `through`（按住空格拖动画布）。
- **盖着一层时别把滚动的键也拦了**：焦点不在任何东西上（WebKit 点按钮不给焦点）时，Page Down、方向键、空格滚动的是刚点过的那一栏，
  拦下默认动作，导出的缩略图、白板库就不能用键盘滚了。
- **长按松手后补的 click 要吞，用 `ui-common.js` 的 `swallowLiftClick`**：自己写「400 毫秒内的 click 都吞」，会把紧接着点菜单的那一下也吞掉。
  Chromium 的真触摸在文件夹上长按松手会补 click，在画布上不补；要测「没有补」就用合成的 `pointerdown`、`pointerup`。
- **白板库重画会换掉正在打字的输入框**：打了的字存在 `this.renameText`、`folderEdit.value`，输入法选词时（`composing`）先不重画。
- **给面板起类名前先搜一遍**：触摸设备的「更多」叫 `.panel-more`，撞上 Mac 白板设置里的「所有设置…」按钮，按钮被撑成一块面板。
  面板的规则写成 `.panel.panel-more`。
- **放名字的地方都要想到很长、没有空格的名字**：弹性布局里的子项默认不肯比内容窄，要写 `min-width: 0` 再截断或
  `overflow-wrap: anywhere`；网格用 `minmax(0, 1fr)`。会滚的弹性竖列里，子项写 `flex-shrink: 0`，不然先被压扁再滚。
- **消息都走 `ui.message()` / `ui.showNotice()`**（`notices.js`）：最多同时三条，新来的顶掉最早的普通消息。算要紧、不被顶掉的
  有三种：图标是 `close`（出错）、分两行写的（第二行说怎么办）、以「…」结尾的（正在做）。新加一条错误时照这几种写，
  不然它会被「某某已连接」顶掉。
- **iPad 的窗口可以只有 320 宽**（侧拉、三分之一分屏）：窄窗口的样式都在 css/narrow.css（600 以下，最后引用），
  加新的对话框、面板、工具栏按钮时在 `ipad-half`、`ipad-third` 两个尺寸下摆一遍。笔具盘停在一侧时，弹层放不下就盖在它上面。
- **`left: 50%` 加 `translate: -50%` 的绝对定位块，最宽只有窗口的一半**：里面的字在窄窗口里会提前折成好几行。
  左右都定住（`left: 16px; right: 16px`）再居中。
- **inksync 的视野按整块画布算，Mac 的顶栏盖着顶上 52**：加「把视野摆到某处」的功能时用 `app.js` 的 `barHeight()`、`fitBelowBar()`
  让出来，测试在 `tests/e2e/test_under_the_bar.py`。
- **样式分在 `css/` 下几个文件里，引用的顺序就是层叠的顺序**（index.html，`tests/test_styles.py` 写死了）：同样权重的规则，
  后面的文件压过前面的。把规则从一个文件挪到另一个，或者改顺序，都可能让界面悄悄变样，挪完逐张截图比。
- **附属模块（白板库、设置、套索、导出……）只从 `parts.js` 载入**：核心的文件写了 `import … from "./lasso.js"`，lasso.js 一取不到，
  整个页面都是空的（`tests/test_parts.py` 会红）。给套索、文字加了别处要用的方法，`parts.js` 里的替身也要加。
- **手里的工具、颜色、粗细只有 `tools-state.js` 一份**：换工具调 `ui.tools.select()`，要跟着变的用 `onChange` 听，不另记一份、
  不直接写 `app.tool`（`tests/test_tools_state.py` 会红）。笔具盘那份实现自己的 `current`、`tools` 已经换成直接读写它的。
- **图标的名字会当数据传**（`ui-feedback.js` 的 `SAYS`、`message(文字, 图标名)`、对话框的 `iconName`）：只搜 `icon("名字"` 会以为没人用，
  删掉以后提示条左边是空的，字也变小（样式按 `svg.tabler` 选）。`icon()` 遇到没有的名字记一行错误，`tests/test_icons.py` 和
  `ui_check.js` 的「图标是空的」会红。
- **「停下来再重画」只用定时器会越慢越重画**：一帧比定时器还久时，时间到了不等于停了。`selection-frame.js` 的描边原来停 120 毫秒
  就重画，慢的机器上变成每帧都重画。时间到了以后再过两帧位置没变，才算停了。
- **整块换掉内容不发 `change`**：文档板插入、删除空白页，断线太久重取整块，`pad.js` 的 `onSnapshot` 只发 `meta` 和 `synced`。
  记着某一样东西的位置、选区、正在做的手势的，`change` 和 `synced` 都要听（035 裁剪时插一页，图片落到了别的页）。
- **不要在手势开始时抄一份「原来的样子」，做完直接写回去**：中间别的设备可能改了它，前面可能插了一页，旧的那份写回去就两台不一样。
  过程中只改本机画面的，用 `local-preview.js` 的 `LocalPreview`（套索、文字框、图片都是）：它认得出现在放着的还是不是自己放的，
  内容变了之后问一次 `disturbed()`。松手前改本机内容还会让清空、导出看到做到一半的样子，这些动作之前先收尾。
- **页面不知道系统剪贴板是什么时候变的**（035，`picture-tool.js` 的 `systemIsNewer`）：页面里拷的笔迹和别处拷的图片都等着 ⌘V，只能靠
  「拷了以后离开过这个页面吗」和「这张贴过没有」来判断哪个新。所以有页面里拷的东西时，`lasso.js` 的 ⌘V 只在没离开过的时候
  `preventDefault`；离开过就放行，等浏览器的 `paste` 事件带着图片来。加新的「拷贝」要走 `lasso.copyStrokes`，不然时间没记下。
- **iPad 上白板是 http 地址，没有 `navigator.clipboard`**：读系统剪贴板只有 `document.execCommand("paste")` 一条路，Safari 会先弹出它自己的
  「粘贴」。它必须在点按的那一下里同步调用，前面有一个 `await` 就不行了。
- **`<input type="file">` 要一直有人拿着**：临时建一个、`click()` 完就没有引用，Safari 会把它回收，用户选好了也收不到 `change`。
  选完把 `value` 清空，不然再选同一张没有反应。
- **`#ui .selection-bar` 只应该有一条看得见**：图片和套索各有一条 `SelectionBar`，图片那一层只在选中时才放进页面。再加一处时照做，
  不然按选择器找操作条的地方会找到藏着的那条。
