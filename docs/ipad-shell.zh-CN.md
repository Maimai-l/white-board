[English](ipad-shell.md) | 简体中文

# iPad 外壳

iPad 外壳是一个可选的 iPad 原生应用。它用 WKWebView 加载 Mac 上的白板页面，并把 UIKit 的 Apple Pencil 采样点转发给该页面。

本文档规定外壳第一阶段的功能、外壳与网页之间的接口、构建与分发流程以及验收标准。第二阶段只列出启动条件和基本要求。

## 1. 目标

在 iPad 上，网页收到的 Apple Pencil 输入与原生应用的输入质量相同。其他设备继续通过浏览器访问，功能不变。

### 1.1 Safari 与 UIKit 的输入质量

在同一台 iPad 上，Safari 提供的 Pencil 采样点比 UIKit 少，精度也更低。

| 项目 | Safari（网页） | 原生（UIKit） |
|---|---|---|
| 每秒采样点数 | 约 120 | 240 至 244 |
| 每秒不重复的新位置数 | 约 60 | 147 至 240 |
| 坐标精度 | 整数 CSS 像素 | 带小数，取自 `preciseLocation(in:)` |
| 时间戳精度 | 整数毫秒 | `UITouch.timestamp`，单位为秒，带小数 |
| 预测采样点 | 无 | `predictedTouches(for:)` |

数据来源：Safari 的数据取自白板录像 `20260927-181756.json`，原生的数据取自 InkProbe 的四份会话（`inkprobe-data` 分支上的 `20260924-*.zip`）。两者取自同一台 iPad。

在同一份 Safari 输入上，Google Ink、ink-stroke-modeler、Xournal++、Krita 与当前实现的平滑算法画出的笔迹，在静态图和回放中都没有可辨别的差别。因此，采用成熟的平滑算法时，书写质量受限于输入数据。这一结论不适用于所有算法：1.3.3 和 1.3.4 的轮廓把 Safari 输入的采样点用直线相连。

### 1.2 原则

外壳只提供输入和平台服务，不包含白板逻辑。笔迹几何、同步、橡皮擦和界面全部保留在网页中。

| 结果 | 说明 |
|---|---|
| Safari 访问保持完整可用 | 通过 Safari 访问时功能完整，只是输入质量较低。 |
| 外壳跟着 Mac 更新 | Mac 端更新后附带的外壳带着同一份页面，外壳自动安装它（8.3 节）。 |

## 2. 前提条件

外壳通过 TrollStore 安装，只能在特定范围的 iPadOS 版本上运行。

| 项目 | 要求 |
|---|---|
| 安装方式 | 通过 TrollStore 安装未签名的 IPA，不需要 Apple 开发者账号。 |
| 支持的 iPadOS（TrollStore） | 14.0 beta 2 至 16.6.1、16.7 RC（20H18）和 17.0。16.7.x 的其他版本以及 17.0.1 及以后的版本不受支持。 |
| 目标 iPad | Safari 版本为 15.6，在支持范围之内。 |
| 部署目标 | iPadOS 15.0，与 InkProbe 相同（`ipad/project.yml`）。 |
| 设备类型 | 只支持 iPad（`TARGETED_DEVICE_FAMILY = 2`）。 |

> **警告**
> 目标 iPad 不得升级系统。升级到支持范围之外的版本后，无法再安装新版外壳。

## 3. 总体结构

外壳、网页、Mac 端服务和 CI 各自承担一项职责。

| 部分 | 职责 |
|---|---|
| 外壳（Swift，`ipad/`） | 用 WKWebView 打开自己带着的白板页面，把请求和连接转给 Mac（第 13 节）；采集 Pencil 触摸并转发给网页；关闭干扰书写的系统手势；检查并安装外壳自身的更新。 |
| 网页 | 把外壳转发的采样点作为 Pencil 输入来源；其余行为不变。 |
| Mac 端服务 | 注册 Bonjour 服务；提供安装页、外壳版本信息和 IPA 下载。 |
| GitHub Actions | 构建 IPA，并把它打包进 Mac 应用。 |

手指输入不经过外壳，由网页的 pointer 事件处理。平移、缩放、手掌屏蔽和手指书写开关的现有逻辑不变。

外壳工程用 XcodeGen 生成，做法与 InkProbe 相同：

```sh
python3 ipad/make_icon.py        # 生成图标（仓库中不存放二进制文件）
cd ipad && xcodegen generate
```

## 4. 外壳的功能

### 4.1 连接 Mac 与加载页面

外壳查找 Mac 时不需要手动输入主机名和端口。外壳按以下顺序尝试。

| 步骤 | 方式 | 行为 |
|---|---|---|
| 1 | 已保存的地址 | 本机保存过地址时，外壳直接加载。加载失败或 5 秒内没有回音时（例如 Mac 睡着了，或端口因被占用而顺延），转到第 2 步，同时每隔几秒再问一次这个地址。 |
| 2 | Bonjour 自动发现 | 外壳用 `NWBrowser` 查找 `_whiteboard._tcp` 服务（注册方式见 8.4 节）。找到一台时，等待 1 秒确认没有其他 Mac，再问它有没有回音，有回音才连接（Mac 睡着之后 Bonjour 记录还会保留一段时间）；找到多台时，列出各台 Mac 的名称，由用户选择；5 秒内一台都没有找到时（第 1 步的地址刚试过时为 2 秒），显示「找不到 Mac」。 |
| 3 | 一键链接 | 外壳注册 URL scheme `whiteboard-shell`。在 Safari 中打开安装页（8.2 节）并点「打开外壳」，即打开 `whiteboard-shell://connect?host=<主机名>.local&port=<端口>`，外壳保存该地址并连接。此步骤用于路由器屏蔽 Bonjour 的网络。 |

页面加载完成后，外壳保存该地址，下次启动时使用。主机名只接受字母、数字、`.` 和 `-`；端口必须在 1 至 65535 之间。

切换到另一台 Mac 有两个入口：

| 入口 | 行为 |
|---|---|
| iOS「设置」App 中外壳页面的「重新查找 Mac」开关 | 外壳下次启动或回到前台时，清除已保存的地址，复位该开关，并开始 Bonjour 查找。 |
| 白板页面左上角连接图标的面板中的「换一台 Mac…」（白板库「设置」的「连接」中也有）。配对之后没有这个入口，先移除配对 | 网页向外壳发送 `rediscover`（5.2 节）。 |

用户主动要求切换时，即使只找到一台 Mac，外壳也会列出来由用户确认，以免自动连回原来的 Mac。白板页面仍在加载状态时，从开始查找到列出、找不到，状态页上一直有「取消」按钮，点按回到原来的白板。

「设置」App 中外壳的页面还显示「版本」和「当前 Mac」（未保存地址时为「未连接」）。

#### 按名字选择服务

除白板以外，其他项目也可以注册同一种 Bonjour 服务（8.4 节），例如名为 `qb` 的刷题应用。每个服务在 TXT 字段 `source` 中带有名字，白板的名字是 `whiteboard`。

| 入口 | 行为 |
|---|---|
| 「设置」App 中外壳页面的「来源」输入框 | 填 `@qb` 或 `qb`：外壳只连接名为 `qb` 的服务。留空：任何服务，与以前相同。名字不同的已保存地址不会被使用；回到前台时，当前服务的名字不同则重新查找。 |
| `whiteboard-shell://open?source=qb` | 把「来源」设为 `@qb`，忘掉已保存的地址并重新查找。 |

| 找到的服务 | 结果 |
|---|---|
| 一个名字相符 | 与上文相同，等待 1 秒后连接。 |
| 多个名字相符 | 列出这些服务。 |
| 5 秒内没有名字相符的，但找到了其他服务 | 列出找到的全部服务，由用户选择。 |
| 一个都没有 | 显示「找不到 Mac」。 |

名字须符合 `^[a-z0-9-]{1,32}$`，开头的 `@` 忽略。其他项目的服务显示为 `@<名字> · <电脑名称>（<主机名>:<端口>）`。

页面的加载方式：

- 白板的页面由外壳自己带着（第 13 节）。别的服务的页面地址为 `http://<主机名>.local:<端口><路径>`，路径取自 TXT 记录的 `path`，默认为 `/?role=ipad`。`role=ipad` 使白板服务端返回 iPad 界面（`whiteboard/routes/pages.py` 的 `detect_role`）。主机名和端口取自 Bonjour 服务的 TXT 记录（8.4 节）。
- 每次加载都忽略本地缓存。时限由外壳自己计：5 秒内没有收到页面的第一个字节，或收到之后 10 秒页面还没有运行起来，就停止加载。后一个时限每超时一次加倍，最长 40 秒，网速很慢时也能加载完。`WKWebView` 自己的时限不可用：页面到了、脚本没有回音时，它要等 60 秒才报告（在 macOS 14.5 上测得）。
- 页面加载完成，或网页发来握手（5.2 节）时，状态页收起。
- 加载失败、找不到 Mac 时，外壳显示「找不到 Mac」和「重试」按钮，原因写进日志。后台继续查找，并每隔几秒问一次原来的地址，Mac 回来后自动连接；回到前台时马上再试一次。从未连接过这台 Mac 时，说明文字改为第 3 步的操作方法。
- 页面已经打开之后，外壳不再过问连接：断线期间网页自己重连，照常书写（docs/protocol.zh-CN.md）。网页自己重新载入失败时，原来的页面仍然可用，外壳不盖住它。
- 新页面开始到达时，外壳停止发送采样点，直到页面重新完成握手（5.2 节）。
- 网页内容进程终止时（多半是外壳在后台时内存不足），外壳显示「正在连接」并重新加载原来的页面，时限和失败处理同上。
- 以上每一步怎么走由 `ConnectionPlan.swift` 决定，它不碰界面和网络；用例在 `ipad/Tests/main.swift`，编译外壳时先在构建机上运行（`ipad/project.yml` 的 `preBuildScripts`），也可以在 Mac 上用 `sh ipad/Tests/run.sh` 单独运行。
- scheme 不是 `http`、`https`、`about`、`blob`、`data` 的链接交给系统打开；`window.open` 的地址交给 Safari 打开。
- iPadOS 16.4 及以上版本中，WKWebView 允许调试（`isInspectable = true`）。

`Info.plist` 包含以下内容：

| 键 | 值 | 用途 |
|---|---|---|
| `NSAppTransportSecurity` → `NSAllowsLocalNetworking` | `true` | 允许加载局域网内的 http 地址。 |
| `NSLocalNetworkUsageDescription` | 说明文字 | iPadOS 14 起访问局域网必须提供。 |
| `NSBonjourServices` | `["_whiteboard._tcp"]` | iPadOS 14 起查找 Bonjour 服务必须声明。 |
| `CFBundleURLTypes` | scheme `whiteboard-shell` | 一键链接（第 3 步）。 |
| `LSApplicationQueriesSchemes` | `["apple-magnifier"]` | TrollStore 安装链接（8.3 节）。 |
| `UIRequiresFullScreen`、`UIStatusBarHidden` | `true` | 全屏运行，不显示状态栏。 |

WKWebView 铺满屏幕，页面不滚动、不缩放：

```swift
scrollView.isScrollEnabled = false
scrollView.bounces = false
scrollView.minimumZoomScale = 1
scrollView.maximumZoomScale = 1
scrollView.contentInsetAdjustmentBehavior = .never
```

### 4.1.1 导出文件

外壳把导出请求作为下载处理，并把文件交给系统的分享面板。

WKWebView 默认把带 `download` 属性的链接，以及赋给 `location.href` 的 `data:` 地址或导出接口地址，当作一次导航处理。导航会替换白板页面、断开 WebSocket，文件也不会保存。因此外壳采用以下规则：

| 条件 | 决定 |
|---|---|
| `navigationAction.shouldPerformDownload` 为真 | `.download` |
| 响应头 `Content-Disposition` 包含 `attachment`（文档板导出） | `.download` |
| `navigationResponse.canShowMIMEType` 为假 | `.download` |

`WKDownloadDelegate` 把每个文件保存到单独的临时目录 `export-<UUID>` 中，同名文件不会互相覆盖。建议文件名为空时使用 `whiteboard`。下载完成后，外壳弹出 `UIActivityViewController`，由用户存入「文件」或分享。下载失败时显示「导出失败」提示。

对网页的要求：所有下载都通过带 `download` 属性的链接触发（`exporter.js` 的 `downloadURL`）。导出 PNG 时先把 `data:` 地址转换为 `blob:` 地址再下载。

### 4.2 采集 Pencil 输入

外壳在窗口的 `sendEvent(_:)` 中读取 Pencil 触摸，读取时间早于所有手势识别器。

> **注意**
> 挂在 WKWebView 上的手势识别器收不到完整的笔画：网页调用 `preventDefault` 后，WebKit 内部的识别器会使其失败。见 12 节 Q2。

组成部分（`ipad/Whiteboard/PencilCapture.swift`）：

| 组成部分 | 作用 |
|---|---|
| `ShellWindow`（`UIWindow` 子类） | 重写 `sendEvent(_:)`，在调用 `super` 之前把每个事件交给 `PencilTracker`。 |
| `PencilTracker` | 读取 Pencil 触摸，按 5.1 节的格式编码采样点，每个事件发出一批。 |
| `EstimateRecognizer` | 只接收 `touchesEstimatedPropertiesUpdated`。挂在 WKWebView 的父视图上，不挂在 WKWebView 上。 |

采样点的采集规则：

- 只读取 `type == .pencil` 的触摸。
- 只跟踪起点位于 WKWebView 或其子视图上的触摸，落在状态页或提示框上的触摸不处理。
- 触摸编号由外壳分配，从 1 开始，每次触摸加 1。
- 真实采样点取自 `event.coalescedTouches(for:)`：

  | 触摸阶段 | 生成的 `ph` |
  |---|---|
  | `began` | 第一个采样点为 `down`，其余为 `move` |
  | `moved` | 全部为 `move` |
  | `ended` / `cancelled` | 最后一个采样点为 `up` / `cancel`，其余为 `move` |
  | `stationary` | 不生成采样点 |

- 预测采样点取自 `event.predictedTouches(for:)`。每一批都附带最近一次的预测，只含估计属性更新的批次也不例外；没有正在书写的 Pencil 触摸时，预测为 `null`。
- 坐标一律用 `preciseLocation(in: webView)`，方位角用 `azimuthAngle(in: webView)`。非有限数值按 `0` 发送。
- 每个采样点的字段见 5.1 节。
- 每个触摸事件和每次估计属性更新回调各发送一批，不按固定时间间隔发送。空批次不发送。
- 只在握手成功（5.2 节）后发送。

`EstimateRecognizer` 的设置：

| 设置 | 值 |
|---|---|
| `allowedTouchTypes` | `[.pencil]` |
| `cancelsTouchesInView`、`delaysTouchesBegan`、`delaysTouchesEnded` | `false` |
| `shouldRecognizeSimultaneouslyWith` | 对所有识别器返回 `true` |
| `shouldRequireFailureOf`、`canPrevent`、`canBePrevented` | `false` |
| 状态 | 从不识别；其全部触摸结束或取消时进入失败状态。 |

`EstimateRecognizer` 提前失败时，只影响力度修正，不影响书写。InkProbe 的 `TouchLogger.swift` 实现了相同的读取逻辑。

### 4.3 关闭系统手势对书写的干扰

外壳在网页已有措施的基础上，关闭干扰书写的系统行为。

网页中已有的措施（`touch-action: none`、阻止 `touchstart` 的默认行为等）保留。外壳另外采取以下措施：

| 系统行为 | 措施 |
|---|---|
| Scribble（随手写，iPadOS 14 起在可编辑区域把手写识别为文字） | 在 WKWebView 上添加 `UIScribbleInteraction`，`scribbleInteraction(_:shouldBeginAt:)` 返回 `false`。 |
| 长按菜单与链接预览 | `allowsLinkPreview = false` |
| 数据检测 | `dataDetectorTypes = []` |
| 前进后退滑动手势 | `allowsBackForwardNavigationGestures = false` |
| 屏幕边缘的系统手势 | `preferredScreenEdgesDeferringSystemGestures = .all`：在屏幕边缘需要再滑动一次，系统才会响应。 |
| 状态栏与主屏幕指示条 | 隐藏。 |

这些措施是否足够，按 9.2 节的检查项在真机上确认（12 节 Q5）。

### 4.4 检查和安装外壳更新

见第 8 节。

## 5. 外壳与网页之间的接口

外壳与网页通过 `evaluateJavaScript` 和 WebKit 消息处理器交换采样批次和握手消息。

### 5.1 外壳发给网页的采样批次

外壳用以下调用发送一批采样点：

```js
window.whiteboardShell && window.whiteboardShell.receive(<JSON>)
```

批次结构：

```json
{
  "bridge": 1,
  "samples": [
    {"id": 3, "ph": "move", "k": "real", "t": 5321.0412, "x": 412.53, "y": 688.07,
     "f": 0.3333, "fmax": 4.1667, "alt": 0.9531, "az": 2.2104, "est": ["force"], "ui": 15173}
  ],
  "pred": {"id": 3, "samples": [{"t": 5321.0495, "x": 414.10, "y": 689.52, "f": 0.34, "fmax": 4.1667, "alt": 0.95, "az": 2.21}]},
  "updates": [{"ui": 15170, "f": 0.3712, "alt": 0.9520, "az": 2.2110}]
}
```

| 字段 | 含义 |
|---|---|
| `bridge` | 接口版本号（第 6 节）。 |
| `id` | 触摸编号。同一次落笔到抬笔之间不变，由外壳分配，从 1 开始。 |
| `ph` | `down`、`move`、`up` 或 `cancel`。 |
| `k` | 固定为 `real`，表示真实采样点。预测采样点放在 `pred` 中，不放在 `samples` 中。 |
| `t` | `UITouch.timestamp`，单位为秒。 |
| `x`、`y` | `preciseLocation(in: webView)`，单位为 point。页面缩放为 1 且不滚动时，数值等于网页的 `clientX`、`clientY`。 |
| `f`、`fmax` | `force`、`maximumPossibleForce`。 |
| `alt` | `altitudeAngle`，单位为弧度。0 表示笔贴在屏幕上，π/2 表示笔竖直。 |
| `az` | `azimuthAngle(in: webView)`，单位为弧度。 |
| `est` | `estimatedPropertiesExpectingUpdates` 中的属性名，取值为 `force`、`azimuth`、`altitude`、`location`，可以为空数组。 |
| `ui` | `estimationUpdateIndex`；`est` 为空时为 `null`。 |
| `pred` | 这一批对应的预测采样点，格式为 `{id, samples}`，每个采样点包含 `t`、`x`、`y`、`f`、`fmax`、`alt`、`az`。每一批都整体替换上一批的预测；没有预测时为 `null`。 |
| `updates` | 这一批期间收到的估计属性更新，每项为 `{ui, f, alt, az}`，按 `ui` 对应到之前发送过的采样点。 |

> **注意**
> 0.9.43 版外壳停止发送采样点时，网页自身会按同样的格式生成批次（`shell-fallback.js`，12 节 Q2）。这类批次带有 `fallback: true` 或 `orphan: true`，其中的采样点为 `k: "safari"`。外壳不会发送这些字段，它们会出现在录像中。

### 5.2 网页发给外壳的消息

网页通过 `window.webkit.messageHandlers.whiteboard.postMessage(<对象>)` 发送消息。

| 消息 | 发送时机 | 外壳的处理 |
|---|---|---|
| `{"type": "hello", "bridge": [最低版本, 最高版本]}` | 页面启动时（`shell.js` 的 `connectShell`） | 回复握手结果。 |
| `{"type": "rediscover"}` | 用户在连接状态面板中点「换一台 Mac」 | 重新查找并列出局域网中的 Mac（4.1 节），不回复。 |
| `{"type": "pair"}` | 用户点「配对」 | 打开相机扫码，并请 Mac 显示二维码（13.10 节），不回复。 |
| `{"type": "pairSync"}` / `{"type": "pairRemove"}` / `{"type": "pairDownloads", "on": true}` | 用户点「重试」、移除配对、开关「自动下载 PDF」 | 马上同步一轮；忘掉配对并告诉 Mac；记下要不要自动下载。结果写在 `window.whiteboardApp`（13.10 节）。 |
| `{"type": "scribbleOff"}` / `{"type": "scribbleOn"}` | 页面载入时、结束编辑文字框时发 `scribbleOff`；开始编辑文字框时发 `scribbleOn` | 关掉 / 打开随手写：把 WebKit 挂在 WKContentView 上的 `UIIndirectScribbleInteraction` 摘下来或挂回去。平时用 Pencil 写字时左下角就不会出现随手写的「字」，编辑文字框时照样能手写转文字。旧外壳不认这两条，不回复。 |
| `{"type": "socket", "id", "act": "open" / "send" / "close", "text"}` | 外壳自己带的页面连接 Mac 时（13.2 节） | 代连，用 `whiteboardApp.socket(id, "open" / "message" / "close", 文本)` 回报。只接受来自 `wbapp:` 页面的。 |
| `{"type": "keep", "text", "whole", "aside"}` | 待发队列变化时（13.3 节） | 追加到文件；`whole` 时整份换掉，`aside` 时旧的另存。写不进时调用 `whiteboardApp.keepFailed(原因)`。只接受来自 `wbapp:` 页面的。 |

外壳对 `hello` 的回复：

```js
window.whiteboardShell && window.whiteboardShell.hello({"shellVersion": "1.3.0", "bridge": 1, "active": true})
```

| `active` | 行为 |
|---|---|
| `true` | 外壳开始发送采样点。 |
| `false` | 外壳不发送采样点，网页继续使用 Safari 的 pointer 事件。 |

只有当 `active` 为 `true` 且回复中的 `bridge` 在网页自身支持的范围内时，网页才切换到外壳输入来源，并把 `document.documentElement.dataset.shell` 设为 `active`（否则设为 `inactive`）。不在外壳中运行时，`window.webkit.messageHandlers.whiteboard` 不存在，网页不做任何处理。

### 5.3 时间

网页只使用同一笔画内采样点之间的时间差，不把 `t` 与 `performance.now()` 直接比较。

依赖当前时间的逻辑（例如抬笔后 500 ms 内屏蔽手掌的 `PALM_GRACE`）使用收到该批采样点时的 `performance.now()`。

## 6. 接口版本协商

外壳与网页在握手时就整数接口版本 `bridge` 达成一致。

| 规则 | 说明 |
|---|---|
| 版本号 | `bridge` 是整数，当前为 `1`（`PencilTracker.bridge`），只在接口格式有不兼容的改动时加 1。 |
| 外壳版本 | 与 Mac 端相同，由同一个 git tag 决定。 |
| 支持范围 | 网页声明 `[最低, 最高]`，即 `input.js` 中的 `SHELL_BRIDGE = [1, 1]`。`whiteboard/ipadshell.py` 中的 `BRIDGE` 必须与之相同（`tests/test_ipadshell.py::test_bridge_range_matches_the_web_page`），`/ipad/version` 返回该范围。 |
| 在范围内 | 外壳回复 `active: true`。 |
| 不在范围内 | 外壳回复 `active: false`，每次运行显示一次提示「外壳需要更新」，并执行更新检查（8.3 节）。 |
| 兼容期 | 网页提高最高版本时，保留对上一个版本的支持，直到下一个版本发布。因此 Mac 端已更新而外壳尚未更新时，外壳仍可使用。 |

## 7. 网页端的改动

### 7.1 输入来源

`input.js` 把外壳的采样点转换为与 pointer 事件相同形式的对象，之后与 Safari 的 pointer 事件走同一条处理路径（`onDown`、`onMove`、`onUp`、`addSample`、`startErase` 等）。

转换规则（`input.js` 的 `shellEvent`）：

| 事件属性 | 取值 |
|---|---|
| `clientX`、`clientY` | `x`、`y` |
| `pressure` | `f / fmax`，限制在 0 至 1 之间；`fmax` 不为正数时为 0 |
| `tiltX`、`tiltY` | 0（`penAltitude` 因此读取 `altitudeAngle`） |
| `altitudeAngle` | `alt`；缺失时为 π/2 |
| `azimuthAngle` | `az` |
| `timeStamp` | `t × 1000`（毫秒，保留小数） |
| `pointerId` | `1000000 + id`（与浏览器的 pointerId 区分） |
| `pointerType` | `pen` |
| `fromShell` | `true` |

规则：

- 外壳处于 `active` 状态时，`#stage` 上 Safari 的 `pointerType === "pen"` 事件不参与书写。这些事件仍用于更新手掌屏蔽的计时、作为坐标偏差的对比基准（7.4 节），以及驱动 0.9.43 版外壳的补救逻辑（12 节 Q2）。手指和鼠标的 pointer 事件照常处理。
- `down` 时，网页用 `document.elementFromPoint` 判断落点。落点元素不在 `#stage` 内时，整次落笔都不处理，由界面控件自己的点击事件处理。因此 Pencil 仍可以点击工具栏和笔具盘上的按钮。
- 预测采样点只绘制在实时层上，不写入笔画，也不发送给其他设备。
- 在外壳中，页面按 iPad 处理：显示笔具盘；没有配对时，左上角连接图标的面板中另有「配对」和「换一台 Mac…」，不需要任何权限。「白板设置」按钮和在浏览器中一样，只在有「设置白板」权限时显示。

### 7.2 压感

外壳来源的压力取 `f / fmax`，不做换算。

InkProbe 四份会话中，`force / maximumPossibleForce` 的中位数为 0.017 至 0.084，95 分位数为 0.129 至 0.398。Safari 录像中的压力在 0.007 至 0.125 之间。两者处于同一量级，因此假定 Safari 报告的压力即为 `force / maximumPossibleForce`（12 节 Q1）。

这四份会话都是橡皮擦测试，不是正常书写，因此该假定需要验证：在同一台 iPad 上，用 InkProbe 和白板（Safari）各写同样的内容，比较两边压力的分布。

| 结果 | 处理 |
|---|---|
| 假定成立 | 不做换算。笔画格式和压感曲线（`stroke.js` 的 `PEN_KNEE`、`PEN_FLOOR`、`PEN_GAMMA`）保持不变。 |
| 假定不成立 | 在输入层把 `f / fmax` 换算到 Safari 的量程后再存入笔画。笔画格式保持不变，换算关系由对比结果确定。 |

估计属性更新（第一阶段）：

- 只有对应采样点仍属于正在书写的那一笔时，才应用更新。网页用新的 `f` 和 `alt` 重新计算该点的压感，倾角修正和平滑方法与 `addSample` 相同，并从该采样起依次重新计算后面所有点的压感。
- 仍在等待更新的采样，自身的 `f` 是约 6 个采样之前的力度，因此先按最后收到的 `f` 计算，收到各自的更新后再修正。只修改单个点会使改过的点和后面的点粗细相差一截（1.3.2 及更早版本的笔迹毛刺）。
- 笔画提交之后才到达的更新被丢弃，计入诊断面板的「抬笔后丢弃」。
- 待更新表超过 4096 项时清空。

InkProbe 四份会话的统计（只计 Pencil 的 80 笔，共 19139 个等待更新的采样点，全部收到了更新）：

| 会话 | 更新数 | 抬笔之后到达 | 比例 | 更新延迟中位数 / 95 分位数 | 抬笔后更新的力度变化（`Δf / fmax` 中位数） |
|---|---|---|---|---|---|
| test1-calibr | 3862 | 128 | 3.3% | 25.4 / 39.7 ms | −0.029 |
| test2-calibr | 3388 | 203 | 6.0% | 26.0 / 39.6 ms | −0.020 |
| test3-drag | 7191 | 101 | 1.4% | 25.3 / 39.0 ms | −0.090 |
| test4-contrast | 4698 | 43 | 0.9% | 26.1 / 41.3 ms | −0.016 |

合计 475 个更新（2.5%）在抬笔之后到达。每一笔中，这些更新都对应最后约 6 个采样点（约 25 ms），并且都使力度减小。丢弃它们后，如果这几个采样使用自身的 `f`，压力偏大 0.02 至 0.09（以 `f / fmax` 计）；网页改用抬笔前最后收到的力度。输入层的 `trimSettledTail` 通常会去掉笔停住之后的末尾几个点，剩余的影响仅为笔画末端略粗。

### 7.3 录像

录像原样保存外壳发送的批次，使回放结果与原笔画完全一致。

| 项目 | 格式 |
|---|---|
| 顶层 `source` | `browser` 或 `shell` |
| 顶层 `shell` | `source` 为 `shell` 时为 `{version, bridge}`，否则为 `null` |
| 外壳批次条目 | `{"type": "shell", "t": ..., "batch": {...}}`；`batch` 即 5.1 节的对象，保留全部字段和原始数值，不做四舍五入 |

同时录下的 Safari pen 事件在回放时不参与书写。回放外壳来源的录像时，每一批都交给输入来源层（`receiveShell`），结果必须与录像中的 `after` 一致。测试：`tests/e2e/test_shell_input.py::test_shell_recording_replays_exactly`，做法与 `tests/e2e/test_diagnostics.py::test_recorder_replays_an_erase_exactly` 相同。录像格式见 [recording.zh-CN.md](recording.zh-CN.md)。

### 7.4 诊断面板

诊断面板（`perf.js`）显示输入来源；在外壳中另外显示外壳的采样率和各项偏差计数。

| 行 | 内容 | 显示条件 |
|---|---|---|
| `输入来源 <source>  外壳 <版本>  bridge <n>` | 输入来源（`browser` 或 `shell`）、外壳版本和 `bridge` | 始终显示；外壳版本已知时才显示后半部分 |
| `外壳 <n>/s  新位置 <n>/s` | 外壳来源的每秒采样点数和每秒新位置数，计算方法与 `penHz`、`penMoveHz` 相同 | 外壳版本已知或来源为 `shell` |
| `坐标偏差 <d>px  对上 <n> 个  力度更新 <n>  抬笔后丢弃 <n>` | 坐标偏差及参与比对的采样点数；已应用的估计属性更新数；抬笔后丢弃的更新数 | 同上 |
| `外壳断笔 <n>  Safari 补点 <n>` | 外壳未发送 `up`、由网页结束的笔画数；用 Safari 事件补充的采样点数。正常情况下两者均为 0。 | 同上 |

坐标偏差比较同一笔画中外壳采样点与 Safari pen 事件的坐标；外壳处于 `active` 状态时，Safari 的 pen 事件仍会到达：

- 两边的时间轴在落笔时刻对齐，因为两边的第一个采样点来自同一个 `UITouch`。
- 对每个 Safari 事件，在前后 25 ms（`SHELL_MATCH_MS`）内查找距离最近的外壳采样点。偏差为整笔中 `|Δx|` 或 `|Δy|` 的最大值。
- 每笔最多保留 512 个采样点用于比对（`SHELL_TRACE`）。
- 取整本身最多产生 0.5 px 的偏差；超过此值说明两边的坐标系没有对齐。

用 Safari 事件补充的采样点不计入外壳的采样率。

## 8. 构建、发布与更新

### 8.1 在 CI 中构建 IPA

`.github/workflows/ci.yml` 的 `ipad`、`package` 和 `release` 任务构建 IPA，将其打包进 Mac 应用，并一同发布。编译步骤在 `.github/actions/ipad-shell`。需要打包 Mac 应用时由 `package` 自己编译 IPA；单独的 `ipad` 任务只在 `ipad/**` 有改动、又不打包时运行（见 docs/design/ci-and-updates.zh-CN.md）。

| 任务 | Runner | 步骤 |
|---|---|---|
| `ipad` | `macos-26`，只在不打包时 | 从 `plan` 取版本号；`brew install xcodegen ldid`；`python3 ipad/make_icon.py`；`xcodegen generate`；`xcodebuild -sdk iphoneos -configuration Release` 不签名编译；`ldid -S` 伪签名；把 `Payload/` 打包为 `Whiteboard-<版本>-ipad.ipa`；上传构建产物 `Whiteboard-ipad`。 |
| `package` | `macos-26`（arm64） | 用同样的步骤编译 IPA，复制到 `packaging/ipad/Whiteboard.ipa`；PyInstaller（`packaging/whiteboard.spec`）将其放入应用资源目录的 `whiteboard/ipad/Whiteboard.ipa`；用 `packaging/smoke_ipad.py` 做冒烟测试。 |
| `release` | `ubuntu-latest`，只在 tag 时运行，在更新发布之后 | 在 GitHub Release 中发布 Mac 的 zip 和 IPA。IPA 同时单独发布，用于首次安装。带 `-` 的 tag 发布为预发布版。 |

版本号：

| 值 | 来源 |
|---|---|
| 版本号 | tag `v1.2.3` → `1.2.3`；其他情况为 `<whiteboard.__version__>-alpha.<构建号>`，例如 `1.3.0-alpha.20261119.153012`。 |
| `CFBundleShortVersionString` | 版本号的数字部分：`1.0.0-rc.1` → `1.0.0`，`1.3.0-alpha.20261119.153012` → `1.3.0`。通过 `MARKETING_VERSION` 传入。 |
| `CFBundleVersion` | UTC 构建时间 `YYYYMMDD.HHMMSS`，与 Mac 应用相同 |


本地用 PyInstaller 打包时，如果没有 `packaging/ipad/Whiteboard.ipa`，打包仍然成功；此时应用不带外壳，安装页给出 Release 的链接。

### 8.2 首次安装

安装页 `GET /ipad` 供 iPad 通过 TrollStore 安装外壳，并把 Mac 的地址交给外壳。访问该页面不需要任何权限。

| 元素 | 内容 |
|---|---|
| 页头 | 版本号和 `<主机名>:<端口>` |
| 「安装白板外壳」 | 链接到 `apple-magnifier://install?url=http://<主机名>.local:<端口>/ipad/Whiteboard.ipa`，由 TrollStore 安装。下方说明：点击无反应时，先在 TrollStore 的设置中打开 URL Scheme。 |
| 没有附带 IPA（从源码运行） | 不显示上述按钮，改为显示「这个版本没有附带外壳，请从 Release 下载」以及 `https://github.com/<仓库>/releases` 的链接。 |
| 「打开外壳」 | 链接到 `whiteboard-shell://connect?host=<主机名>.local&port=<端口>`，把这台 Mac 的地址交给外壳（4.1 节第 3 步）。 |

主机名取查询参数 `host`；没有该参数时取 `netinfo.local_hostname()`，与 `/profile.mobileconfig` 使用的值相同。端口为服务实际监听的端口。

iPad 打开安装页的方式与获取描述文件的方式相同：在 Mac 窗口的「连接其他设备」面板中点「在 iPad 上安装白板」，二维码换成 `<地址>ipad`，用 iPad 相机扫码即可打开。描述文件继续保留，供没有 TrollStore 的 iPad 使用。

### 8.3 更新

外壳跟着 Mac 走：Mac 应用附带的外壳比自己新，就不问用户，直接交给 TrollStore 安装（2026-12-21 起；以前是弹窗问，用户不点就一直停在旧版）。

手动更新：外壳里点左上角的连接图标，「iPad App」一行写着 Mac 带的是哪一版，「更新」是一个 `apple-magnifier://install?url=…/ipad/Whiteboard.ipa` 链接。外壳把非网页链接交给系统打开，所以比这个入口早的外壳也能用它更新。白板库「设置」里的「连接」用的是同一块内容。Mac 没带外壳（从源码运行）时没有这一组。

服务端接口（不需要任何权限，`Cache-Control: no-store`）：

| 接口 | 响应 |
|---|---|
| `GET /ipad/version` | `{"version": "1.3.0", "ipa": true, "bridge": [1, 1], "build": "20261122.071630", "rev": "3f9c2a1b7d4e"}`。从源码运行时 `ipa` 为 `false`。`build`（`CFBundleVersion`）和 `rev`（`WBShellRevision`）取自附带 IPA 的 `Info.plist`，读不出来时省略并记日志。 |
| `GET /ipad/Whiteboard.ipa` | Mac 应用附带的 IPA（`application/octet-stream`，`Content-Disposition: attachment`）。没有附带 IPA 时返回 404「这个版本没有附带外壳」。 |

更新检查：

- 外壳在每次页面加载完成后、页面已加载时每次回到前台时，以及握手版本不兼容后，请求 `/ipad/version?build=<CFBundleVersion>&rev=<WBShellRevision>`。请求忽略缓存，超时时间为 5 秒。
- **要不要更新由 Mac 决定。** Mac 跟着 Sparkle 自动更新，外壳要用户手动装；判断规则放在 Mac 上，以后改规则不必先重装外壳。回复里的 `update` 就是结论：附带外壳的 `rev` 和请求里的不同、而且 `build` 更新时为 `true`。外壳有 `update` 时照它办，没有时（旧版 Mac）按下面两条自己比。
- 2026-11-22 及以前的外壳（构建号不晚于 `20261122.093530`，`ipadshell.LEGACY_LAST_BUILD`）只会比版本号，不带参数。Mac 从 User-Agent（`Whiteboard/<构建号> CFNetwork/…`）认出它们，有更新时把 `version` 写成「版本号.附带外壳的构建号」（例如 `1.3.0.20261213.143131`），它们才会提示。
- 每种外壳第一次来问、或结论变了时，Mac 的日志记一行 `ipadshell.answer_shell`：外壳的构建号、指纹，Mac 带的构建号、指纹，以及「提示更新」或「已是最新」。
- 要更新的情况：`ipa` 为 `true` 且 `version` 比外壳自身版本新；或者版本号相同时（alpha 之间都是 `1.3.0`），`rev` 和外壳自己的 `WBShellRevision` 不同、而且 `build` 比自己的 `CFBundleVersion` 新。`rev` 由 `.github/actions/ipad-shell` 写入，由 `ipad/`、`whiteboard/web` 和 `packages/inksync/inksync/web` 三个目录的 git tree 算出：外壳带着网页（第 13 节），只改网页的 alpha 也要更新外壳。本地编译的 `rev` 是 `dev`。
- 要更新时外壳直接打开 `apple-magnifier://install?url=http://<主机名>.local:<端口>/ipad/Whiteboard.ipa`，屏幕切到 TrollStore 下载并安装，装完重新打开外壳。这是 TrollStore 1.3 起提供的 URL 安装接口，需要在 TrollStore 的设置中开启 URL Scheme。只在页面载入完成和回到前台时检查，不会在书写中途切走。iPad 上还有没送到这台 Mac 的改动时先不更新，等下次检查。
- 每份构建（回复里的 `build`，旧版 Mac 没有时用 `version`）只自动安装一次，记在 `UserDefaults` 的 `shell_auto_update_tried`。下次检查时还要更新同一份构建，说明上次没有装上：改为弹出提示（标题「可以更新到 X」或版本号相同时「外壳有新版本」，说明上次自动更新没有装上），按钮为「更新」和「稍后」，点「稍后」后本次运行期间不再提示。
- 打不开安装链接时外壳显示「无法打开 TrollStore」，提示在 TrollStore 的设置中打开 URL Scheme，并清掉自动安装的记录：打开之后回到外壳就再装一次。
- 2026-12-21 之前的外壳还是弹窗问，要点一次「更新」装上这一版，之后才自动更新。

版本比较规则（`MacAddress.swift` 的 `ShellVersion`）：

| 规则 | 示例 |
|---|---|
| 去掉开头的 `v` 或 `V`。 | `v1.2.0` 等于 `1.2.0` |
| 忽略第一个 `-` 及其后的全部内容（预发布版后缀）。 | `1.0.0-rc.1` 等于 `1.0.0`，不提示更新 |
| 按点分隔，逐段按数字比较；每段数字之后的非数字字符忽略；缺少的段按 0 计。 | `1.10.0` 比 `1.9.3` 新；`1.2` 等于 `1.2.0` |

> **注意**
> 外壳自身的版本号（`CFBundleShortVersionString`）只含数字。忽略预发布版后缀，可以避免预发布版 Mac 应用在每次启动时把同一版本的外壳作为更新提示。

外壳带着网页，因此网页或外壳的原生代码改变时都要更新外壳；没更新之前，两边版本不同也能同步（13.4 节）。

### 8.4 Mac 端注册 Bonjour 服务

服务端注册 `_whiteboard._tcp` 服务，使外壳无需手动输入即可找到 Mac。

| 项目 | 行为 |
|---|---|
| 默认 | 只在 macOS 上注册（`netinfo.bonjour_default()`）。`--no-bonjour` 可关闭注册。 |
| 时机 | 端口确定后在后台任务中注册；服务端停止时注销。 |
| macOS | 通过 `ctypes` 调用 libSystem 中的 `DNSServiceRegister`，由系统的 mDNSResponder 处理。回调传 NULL，不需要 run loop，因此在 `--headless` 模式下同样有效。注册超时时间为 5 秒。 |
| 其他平台 | zeroconf（`MDNSAdvertiser`）。 |
| 服务名 | 下表中的 `name` 字段。 |
| 失败 | 只写日志，服务端照常启动。外壳可以改用安装页连接。 |

TXT 记录的字段：

| 字段 | 值 |
|---|---|
| `host` | 本机的 `.local` 主机名，与 `netinfo.local_hostname()` 相同 |
| `port` | 服务实际监听的端口（端口被占用而顺延时，为顺延后的值） |
| `version` | Mac 端版本号 |
| `name` | 显示给用户的电脑名称（`scutil --get ComputerName`；取不到时为去掉 `.local` 的主机名） |
| `source` | 选择服务时使用的名字（4.1 节）：白板应用为 `whiteboard`。1.0.1 之前的版本没有这一项，外壳按 `whiteboard` 处理。 |
| `path` | 外壳连接后打开的页面：白板应用为 `/?role=ipad`。 |

其他项目用 `inksync.netinfo.advertise(app, port, source, path)` 注册同一种服务（见 packages/inksync/README.zh-CN.md）。它与白板使用相同的代码：macOS 上用 `DNSServiceRegister`，其他系统用 zeroconf。

其他项目对外壳的依赖只有三项，从 inksync 0.2 起保持不变：TXT 记录的 `source` 和 `path`；第 5 节的外壳与网页之间的接口（由 inksync 的前端处理，页面不需要代码）；`GET /ipad/version`。最后一项可以不提供：请求失败时外壳不提示更新。

> **警告**
> 在 macOS 上必须通过系统的 mDNSResponder 注册，不得启动第二个 mDNS 响应程序。基于 zeroconf 的 `MDNSAdvertiser` 会自行监听 mDNS 端口，因此在 macOS 上默认关闭（`netinfo.mdns_default()`）。

现有的 `_http._tcp` 注册（`--mdns`、`--no-mdns`）保持不变。

在 Mac 上验证，窗口模式和 `--headless` 模式都要满足：

```sh
dns-sd -B _whiteboard._tcp                    # 能看到这台 Mac
dns-sd -L "<服务名>" _whiteboard._tcp          # TXT 记录包含 host、port、version、name、source、path
```

外壳一端，`MacDiscovery` 用 `NWBrowser`（`.bonjourWithTXTRecord`，关闭点对点）查找，直接从 TXT 记录中读取主机名、端口、`source` 和 `path`。`name` 缺失或为空时使用服务名。结果按名称排序。

## 9. 第一阶段的验收标准

### 9.1 输入数据

| 编号 | 标准 | 检查方法 |
|---|---|---|
| A1 | 外壳来源的每秒新位置数不低于同一台 iPad 上 InkProbe 记录值的 95% | 诊断面板读数；同样的内容分别在外壳和 InkProbe 中写一遍 |
| A2 | 外壳采样点的坐标带小数 | 外壳来源的录像 |
| A3 | 外壳采样点与 Safari pen 事件的坐标偏差不超过 1 CSS 像素 | 诊断面板的「坐标偏差」一行 |
| A4 | 外壳来源的录像回放后与 `after` 完全一致 | `tests/e2e/test_shell_input.py::test_shell_recording_replays_exactly` |

### 9.2 功能不退化

在外壳中逐项检查，每项都必须与 Safari 中的行为相同：

- 钢笔、马克笔、荧光笔书写。
- 对象橡皮擦和像素橡皮擦，包括像素橡皮擦直径随倾角变化。
- 手指平移和缩放、手掌屏蔽、手指书写开关。
- 用 Pencil 点击工具栏和笔具盘上的按钮。
- 快速书写时不出现长按菜单、文字选择或 Scribble 识别。
- 断线重连，以及离线书写后重新同步。

### 9.3 浏览器版本不受影响

- 不经过外壳、直接用 Safari 访问时，行为与改动前相同。
- `tests/` 中现有的全部测试通过。

### 9.4 连接

- 同一局域网内只有一台 Mac 运行白板时，首次打开外壳后无需任何操作即可进入白板。
- 有两台 Mac 时，外壳列出两台，选择后进入对应的白板。
- Mac 的端口改变后（例如 8848 被占用，顺延到 8849），外壳下次启动时自动连接到新端口。
- 在屏蔽 Bonjour 的网络中（可在 Mac 端用 `--no-bonjour` 模拟），通过安装页的「打开外壳」按钮进入白板，全程不需要输入文字。

### 9.5 构建、安装与更新

- 推送 tag 后，Release 中同时出现 Mac 的 zip 和 iPad 的 IPA，Mac 应用中包含同版本的 IPA。
- 在 iPad 的 Safari 中打开安装页，点「安装白板外壳」，能通过 TrollStore 完成安装。
- Mac 端版本比外壳新时，外壳在启动时自动交给 TrollStore 安装，不弹提示；装完重新打开后外壳显示新版本号。

## 10. 第二阶段：原生绘制正在书写的笔画

### 10.1 启动条件

第一阶段完成后，只有在外壳中书写时墨迹仍明显落后于笔尖，才启动第二阶段。

判断方法：用 240 fps 慢动作视频分别拍摄外壳和 InkProbe 中的书写过程，比较笔尖位置与墨迹末端之间相差的帧数。

### 10.2 基本要求

- 在 WKWebView 上方添加一个透明的原生图层，只绘制正在书写的那一笔（包括预测部分）。抬笔后，这一笔交给网页正式绘制，原生图层清空。
- 原生图层绘制的轮廓必须与网页 `stroke.js` 绘制的轮廓一致，否则抬笔时墨迹会发生位移。为此需要把 `stroke.js` 的轮廓计算移植到 Swift，并逐点比对。Python 一侧的 `whiteboard/freehand.py` 和 `tests/test_outline_parity.py` 已采用同样的方法。
- 第二阶段的详细需求在启动时另行编写。

## 11. 不在本次范围内

- Pencil 双击和捏压切换工具（`UIPencilInteraction`）。
- Pencil 悬停（需要 iPadOS 16.1 及以上，以及支持悬停的 iPad 和 Pencil）。
- App Store 或 TestFlight 分发。
- 使用 PencilKit 绘制笔迹。笔迹必须在所有设备上一致，因此只能由网页绘制。

## 12. 需要实测确认的问题

| 编号 | 问题 | 确认方法 | 影响与状态 |
|---|---|---|---|
| Q1 | Safari 报告的压力是否等于 `force / maximumPossibleForce` | 见 7.2 节 | 决定外壳来源的压力是否需要换算。待确认。 |
| Q2 | WKWebView 上的手势识别器能否收到全部 Pencil 触摸，且不影响网页收到的 pointer 事件 | 在外壳原型中打印两边的采样点数 | **已确认不能。** 见下文。 |
| Q3 | 每次调用 `evaluateJavaScript` 的耗时，以及每帧调用一次是否造成掉帧 | 诊断面板的帧间隔；外壳记录调用耗时 | 耗时过长时，减少发送次数或改用其他传递方式。待确认。外壳每 5 秒在日志中写入调用次数、平均耗时和最长耗时（`EvalStats`），可在 Mac 的「控制台」App 中查看。 |
| Q4 | TrollStore 能否从局域网的 http 地址下载 IPA | 用 8.2 节的安装页实际安装一次 | 如果不能：首次安装改为在 Safari 中下载 IPA 后用 TrollStore 打开；更新改为由外壳下载 IPA，再通过系统分享面板交给 TrollStore 打开。待确认。 |
| Q5 | 4.3 节的措施能否完全阻止 Scribble 和长按菜单 | 按 9.2 节的检查项快速书写 | 如果不能，需要寻找其他关闭方法。待确认。 |
| Q6 | 升级系统后，已安装的外壳能否继续运行 | 本文档不要求验证；决定是否升级 iPad 系统之前，查阅 TrollStore 的说明 | 决定该 iPad 能否升级系统。 |
| Q7 | 无窗口模式下，`NSNetService` 注册是否需要额外运行 run loop 才能生效 | 按 8.4 节的验证方法，在 `--headless` 下检查 | 实现中已解决：注册采用 `DNSServiceRegister`，回调传 NULL，不依赖 run loop。仍需按 8.4 节在 Mac 上验证一次。 |

Q2 的结论与措施：

- 0.9.43 版的录像 `20260927-211825` 中，三笔都只收到落笔后约 30 ms 的采样点，此后没有 `move`，也没有 `up`。网页调用 `preventDefault` 后，WebKit 内部用于推迟其他手势的识别器会使 WKWebView 内部挂接的识别器失败。
- 外壳改为在窗口的 `sendEvent` 中读取采样点（4.2 节）。只有估计属性更新仍使用手势识别器，挂在 WKWebView 的父视图上。
- 0.9.43 版外壳需要重新安装才能修正；在此之前，网页用 Safari 的 pen 事件补充缺失部分（`packages/inksync/inksync/web/shell-fallback.js`）。补充后的笔画精度与 Safari 相同，但笔画完整：

  | 情况 | 网页的处理 |
  |---|---|
  | Safari 落笔 50 ms（`SHELL_STALL_MS`）后，外壳仍未发送这一笔的任何采样点 | 由网页用 Safari 的 pen 事件起笔。 |
  | 外壳的一笔超过 50 ms 没有新的真实采样点，而 Safari 的 pen 事件仍在到达 | 由网页用 Safari 的 pen 事件完成这一笔。 |
  | Safari 报告抬笔后 150 ms（`SHELL_ORPHAN_MS`）内外壳没有发送 `up` | 由网页结束这一笔。 |
  | 点按期间外壳没有发送任何采样点 | 150 ms 后，由网页用 Safari 的落笔和抬笔生成这一点。 |

  这些批次同样经过 `receiveShell`，因此会写入录像，回放结果一致。新版外壳不会触发这段逻辑；所有 iPad 都更新到新版外壳后，可以将其连同 `input.js` 中的调用点一起删除。

## 13. 自己带着页面：Mac 不在时接着写

白板的网页和外壳打在一个包里。Mac 不在时，外壳照样打开上次那块白板，能写，也能换到这台 iPad 上看过的别的白板；没看过的变灰，点一下说明要连接 Mac。Mac 回来后没送到的自动补上。只有白板自己的页面这样做；别的服务（4.1 节「按名字选择服务」）和应用（`/apps/…`）的页面仍然从 Mac 载入。

### 13.1 页面从哪里来

页面的地址是 `wbapp://<主机名>/?role=ipad`，不带端口：Mac 应用换了端口，网页存的东西还是同一份。`PageHost.swift` 处理这个协议：

| 路径 | 怎么答 |
|---|---|
| `/`、`/static/…`、`/inksync/…` | 包里的 `pages/`，编译时由 `ipad/pages.sh` 放入。 |
| `/_app/unsent` | 这台 Mac 没送到的操作（13.3 节）。 |
| `/_app/index` | 转给 Mac 的 `/?role=ipad&home=1`，网页从中读出权限（`away.js`）。 |
| 其余 | 用 `URLSession` 转给 Mac。页图和封面（`/api/doc/…`、`/api/thumb/…`）另存在 `Caches/mac-pages`，Mac 不在时用存着的；没存过的页用原件自己画（13.6 节）。 |

外壳在 `documentStart` 放入 `window.whiteboardApp = {mac: {host, port, name}}`，网页据此知道自己是外壳带着的（`app-host.js` 的 `appHost`）。

`WKURLSchemeHandler` 收不到 `Blob`、`File`、`FormData` 的内容，网页在外壳里发文件之前先转成 `ArrayBuffer`（`postFile`、`postForm`）；在浏览器里照旧。

### 13.2 连接 Mac

网页的来源是 `wbapp:`，自己连 WebSocket 会被 Mac 当成别的网站拒绝，因此由外壳用 `URLSessionWebSocketTask` 代连，不带 `Origin`，1.3.2 的 Mac 应用也接受。网页那一头是 `AppSocket`，和浏览器的 `WebSocket` 用法相同。

没连过的 Mac 先问 `/ipad/version`，有回音才打开页面，没有就照 4.1 节显示「找不到 Mac」。连过的直接打开，不等 Mac。连不上期间外壳另外用 Bonjour 找同一个主机名，端口变了就改用新的，页面不重新载入。Mac 睡着时连接既不报错也不关闭，外壳看不出来：网页等不到回音放弃这条连接时（`net.js` 的时限）会告诉外壳，外壳这时也按连不上处理，正等着的页图和封面改用存着的，别的 `GET` 按失败答复，网页不用一直等。

外壳里也会打开别的服务和应用的网页。转给 Mac 的请求不带 `Origin`，Mac 分不出是谁发的，所以由外壳检查（`PageAddress.trusts`）：打开着的页面是现在这台 Mac 的 `wbapp://<主机名>/`，`Origin` 没有或者就是它，才转发、才给没送到的操作。要连 WebSocket 的消息也比对来自哪个来源；换到另一台 Mac 的一瞬间，旧页面连不到新的那台。让外壳下载文件也只有自带的页面能发起（`PageAddress.move`），别的网页去 `wbapp:` 的地址只能回到自带的页面。

离线时换过白板的，连上之后 Mac 先给的是它自己当前的那块。页面不显示它，停在正写着的这块上，请 Mac 换过来（`pad.js` 的 `staysHere`，`away.js`）；这期间写的都送到这一块。换过白板这件事存在 `localStorage`，App 重新打开之后还算数。

| 等 Mac 换过来的时候 | 处理 |
|---|---|
| 这块在 Mac 上已经删了，或者这台设备不能换白板 | 不停，显示 Mac 当前的那块。没送到的照常发。 |
| 又断线了 | 还停在这块上，下次连上再请一次。 |
| 用户又点了另一块，或者新建了一块 | 那块来了就换过去。 |
| 别的设备也在换白板 | 不跟着换。Mac 接着会换到这一块，两边最后一样。 |
| 8 秒没有换过来 | 记一行日志，显示 Mac 当前的那块。 |

### 13.3 没送到的操作存在哪里

一项操作从写下到 Mac 确认，同时有两份：

| 副本 | 位置 | 写 | 删 |
|---|---|---|---|
| 网页的 | IndexedDB；来不及写时先放 `localStorage` 的 `inksync:left:…` | 操作进待发队列时 | 离开待发队列时 |
| 外壳的 | `Application Support/Unsent/<主机名>.jsonl`（`KeptFile.swift`） | 同上 | 同上 |

系统清理空间时会删网页存的东西，不删 `Application Support`。

不变量：

1. **什么时候算 Mac 收到了。** 收到这项操作的 `ack`，或者整块快照的 `applied` 列出了它的编号（`cid`）。发出去、连接断开、页面关闭都不算。
2. **先写后删。** 操作进队列就写两份，确认之后才删。没确认就一直留着，每次打开都再发。
3. **重发不会多。** 打开时两份合起来，按 `cid` 去重；服务端也按 `cid` 去重，同一项收到几次都只做一次。
4. **文件只在末尾追加。** 一行一次改动：`{"put": [操作…]}` 或 `{"drop": [cid…]}`，前后都有换行，写完 `fsync`。文字里有半个表情（落单的代理项）时换成 U+FFFD，不然 Swift 的 `JSONSerialization` 读不了那一行；Mac 收到时也是这样换。写到一半断电，坏的只有那一行，读的时候跳过，后来的也不会接在它后面。
5. **整份重写是换文件。** 删掉的攒到 300 项时重写：先写 `.new` 并落盘，再改名换掉旧的，任何时刻都有一份完整的。有读不出的行时，旧文件另存成 `.bad-<时间>`，不丢；没有另存好之前，之后的每次重写都要另存。
6. **没读出来之前不重写、不删。** 读失败时过 0.1 秒、0.4 秒各再读一次，还不行就只追加；上次留下的还没有放回待发队列时，不因为队列里没有就从文件里删。
7. **写不进去就补。** 空间满了等原因写不进文件时记日志，下一次写的时候整份重写，补上缺的。网页的那一份不受影响。
8. **两份不同时刻的不互相冲突。** 几步并成一步时，并掉的编号记在 `covers` 里。一份已经并了、另一份还没有时，用并了的，不把旧的那步又排进队列。
9. **不要了要明说。** 网页每次从文件里去掉哪几项，都在消息的 `drop` 里写明。文件里没有、又没有说过不要的，搬家时当作丢了，再接一次（13.5 节）。

写文件在外壳的后台队列里做，每一笔一行，不占用书写的主线程。任何一步被结束的结果：

| 结束在 | 结果 |
|---|---|
| 写下之后、两份都没写完 | 最后这一笔可能丢，和以前一样 |
| 有一份写完 | 下次打开补发 |
| Mac 收到、`ack` 没到 | 下次打开再发一次，服务端认得 `cid`，不重复 |
| `ack` 到了、还没删 | 同上 |

服务端先回 `ack` 再存盘（自动保存每 3 秒一次，正常退出时存完）。Mac 在这几秒里断电或崩溃时，网页把收下不到 30 秒的操作多留了一份，重连后补发（docs/protocol.zh-CN.md 的回执一节）。这一份只在内存里：App 也在同一时刻被结束的话会丢。

### 13.4 页面和 Mac 不是同一个版本

外壳带的页面不随 Mac 更新，要等外壳更新（8.3 节），所以两边的版本可能不同。

| 情况 | 处理 |
|---|---|
| 协议版本在服务端支持的范围内（`hello` 协商，docs/protocol.zh-CN.md） | 照常同步。浏览器里版本不同会重新载入页面；外壳里重新载入还是同一份，因此不重新载入。 |
| Mac 不认识某项操作，答 `invalid` | 版本相同时丢弃；版本不同时留在 iPad 上，不删，等两边版本一样再发。 |
| 协议版本已经不支持 | 服务端拒绝连接。iPad 照样能写，操作都留着，更新之后再发。 |

数据由服务端检查后才写入，旧页面写不坏新 Mac 上的数据。

### 13.5 搬家

以前页面从 Mac 载入，网页存的东西在 `http://<主机名>:<端口>` 下，换了地址就看不到。第一次打开自己带页面的版本时，`OldPages.swift` 把它们搬过来，不用连接 Mac：用旧地址打开一张空白页，就能读到旧地址下的库。

找哪些旧地址：保存着的主机名和端口，以及 WebKit 的目录（`Library/WebKit`）里存过东西的每个主机名和端口（`PageAddress.oldPages`）。`WKWebsiteDataStore` 列出的名单不能用：没有端口，也没有 `.local` 的主机。外壳也能打开别的手写服务，它们的库和白板同名（`inksync:`），所以先认出是白板的才搬（`move.js` 的 `whose`）。1.0.0 到 1.3.2 的每个版本，页面打开一次就留下两样，有一样就算：

| 留下的 | 版本 |
|---|---|
| `localStorage` 里 `whiteboard.` 开头的键：`whiteboard.tool`，1.0.x 还有 `whiteboard.client` | 1.0.0 到 1.3.2 |
| 库里的 `last`（上次看的是哪块，只有白板应用跟随 Mac 时才写） | 1.0.x 在名叫 `whiteboard` 的库，1.1.0 起在 `inksync:` |

认不出的不搬也不删，只记一行日志。认出来的按这个先后搬（每一步在 `move.js`）：

1. 没送到的操作接进这台 Mac 的文件，落盘，再读一遍文件，确认每一项都在。
2. 看过的白板和设置写进新地址。新地址下已经有的不覆盖；同一块白板留用得更晚的。
3. 记下这台 Mac 打开过。
4. 删掉旧地址下的白板库。

全部地址都搬完才记「搬过了」。中间任何一步被结束，下次从头再来：每一项操作看它在不在文件里；不在的，看网页是不是说过不要了（搬过来的编号和其中不要了的，都记在 `UserDefaults`），说过的就是 Mac 已经收到，不再接；两样都不是的是丢了，再接一次。

一步超过 20 秒没有结果就先打开页面，下次启动再搬。时间按秒数，App 被系统挂起的时候不算。这之后晚到的结果一律不用，文件和旧的库都不再动：打开着的页面不知道后来接进文件的操作，下次整份重写时会把它们丢掉。

没有搬的，都留在旧地址下，没有删除：

- 还没提交的反馈（`whiteboard-feedback` 库）。
- 1.0.x 的库（`whiteboard`）。1.1.0 起的页面第一次打开时会把它迁进 `inksync:`，所以只有在这台 iPad 上从没打开过 1.1.0 或更新版本的白板时才还有。

### 13.6 Mac 不在时的 PDF

看过的文档板，每一页在 Mac 不在时都清楚，没翻到过的页也一样。外壳存的是原件，不是每一页的图：一份原件通常几 MB，每页存一张清楚的图就要 1 到 2 MB。

- 从 Mac 看到一份文档板的任何一页时，外壳在后台取 `GET /api/doc/{board}/original`，一次一份，优先级比笔迹和页图低（`Originals.swift`）。没取完就断开的，下次看到这份时重新取。
- 存在 `Application Support/Originals/<主机名>/<白板>`，系统清理空间时不删，也不进 iCloud 备份。一共最多 2 GB，超过时先删最久没看的。
- Mac 不在时，页图先用 `Caches/mac-pages` 里存着的，没有再用原件画（`PageDrawing.swift`，PDFKit）。显示的范围、方向、批注和表单里填的内容与 Mac 画的相同；没有嵌入的字体由各自的系统替换，字形可能略有不同。
- 1.3.7 和更早的 Mac 应用没有这个接口，这时只有存过页图的页能看。

### 13.7 限制

- 一台 Mac 一份，按主机名分。Mac 改了名字，没送到的要等再用原来的名字连上才发。
- 没有配对时：从没在这台 iPad 上打开过的白板，Mac 不在时打不开；新建、改名、删除、导入要连接 Mac。配对见 13.10。
- 没有配对时，导出要连接 Mac。

### 13.8 检查

`tests/e2e/test_ipad_away.py` 用假的外壳查网页这一半。真的协议处理器、代连、文件和搬家用 `tools/ipad_offline/check.sh` 在 iOS 模拟器里查。调试构建有两个只供检查用的开关：启动参数 `-shell_no_browse YES` 不找局域网里的 Mac，环境变量 `WB_JS` 在页面打开后跑一段脚本。搬家另有两个环境变量：`WB_STOP_MOVE` 在某一步之后结束 App，`WB_SLOW_MOVE` 让某一步晚回来。

### 13.9 iPad 自己的白板库

配对（13.10）后，Mac 不在时由这台 iPad 自己的白板库回答页面。启动参数 `-shell_own_boards YES` 只用它，不找 Mac，供检查用；只有 iPad、没有 Mac 时的入口还没开放。页面还是自带的那一份，地址是 `wbapp://this-ipad/`；它的消息和请求由 `OwnLibrary.swift` 交给同步内核（`kernel/src/host.rs`）回答，说的话和 Mac 应用一样（docs/protocol.zh-CN.md）。

- 白板存在 `Application Support/Boards`，系统不会清。收下的改动一秒内落盘，切到后台时马上落盘。
- 能新建、改名、归类、排序、复制、删到回收站和恢复。速写、嵌入应用还没有，首页的权限清单里不给，页面就不显示入口。
- 能导入 PDF 和图片（可以选页），也能把图片贴到白板上。内核不认识这些文件：有几页、多大、画出来给页面看，都由外壳做（`OwnFiles.swift`、`PageDrawing.swift`）。原件在 `Boards/docs`，名字和 Mac 的存储目录一样；等着选页的在 `Boards/incoming`，过一小时或者重新打开 App 就丢掉。带密码的 PDF 打不开。
- 能导出 PDF、PNG 和 WBZ。白板文件由内核给；`POST /api/export/{board}` 导出别的格式、`GET /api/export/{board}/pages` 回答 501，页面看到就自己分页（`own-pages.js`，和 `whiteboard/pagination.py` 对着同一份样例测），算好每一页画什么，发给 `POST /api/export/{board}/drawn`（格式写在 `own-export.js` 开头），由 `Exporting.swift` 用系统画。写在 PDF 上的，笔迹单独画成一份，由内核拼到原件的页面上（`kernel/src/pdf.rs`），原来的文字、链接、表单都留着。拼好之后，来自原件的每一页都和屏幕上的样子比一遍，没写字的也比；原件写坏了、比出来不一样的那一页，连同原件整页重画，那一页的表单不能再填。多页 PNG 一次画一页，由页面打包。原件还没有下载时回答 404，页面提示「连接 Mac 后可导出」。
- 内核里 `own/` 开头的地址只给外壳用：页面的请求只有 `/api/` 开头的才转过去。
- 编译外壳时由 `ipad/kernel.sh` 编译内核，要 `rustup`。

### 13.10 配对和同步

接口和合并的规则见 docs/protocol.zh-CN.md「配对与同步」。外壳这边是 `PairLink.swift`（什么时候同步、页面连哪一边）、`Paired.swift`（二维码、存下的密钥、快慢的判断）、`PairRequest.swift` 和 `PairViewController.swift`（扫码、输入配对码）。

- **二维码**是 `http://<主机>:<端口>/#pair=<密钥>`。白板 App 扫它就配对；系统相机扫它打开网页，网页马上从地址里去掉 `#` 后面的部分，在 iPad 上给一个「在白板 App 中打开」，打开 `whiteboard-shell://connect?host=…&port=…&pair=…`。
- **页面只连一边。** 地址一直不变，每条连接、每个请求由外壳决定给 Mac 还是给自己的白板库。页面要连接时先同步一轮，最多等 1.5 秒：做完就连 Mac，没做完或 Mac 不在就用自己的。
- **同步的快慢。** 连着 Mac 时停笔约 1.5 秒后一轮，一直写最长 10 秒一轮，空闲时 15 秒一轮。Mac 不在时隔 5、10、20、30 秒问一次，回到前台、网络变化、发现 Mac 时马上问；同步成功并停笔约 2 秒后换回 Mac。有白板写在 iPad 上、Mac 没有收下（Mac 磁盘已满、那块在 Mac 上读不全）时不换，面板里写着有几块未能同步。Mac 不在时在 iPad 上换过白板或写过字的，换回去时 Mac 接着看 iPad 上那块；这一点存着，关掉 App 再打开也算。
- **PDF** 在白板之后一份一份下载，剩余空间不足 500 MB 时停下。
- **告诉页面的**在 `window.whiteboardApp`：`own`（没有 Mac，只有自己的白板库）、`paired`（没有配对是 `null`；否则有 `name`、`here`、`synced`、`seen`、`total`、`left`、`full`、`downloads`、`held`）。变了就调 `changed()`，刚配好调 `pairedNow()`。没有 `paired` 这一项的是旧外壳，页面不给配对的入口。
- 密钥和白板内容在局域网里明文传输，和网页版相同。不要在不信任的网络里使用。
- `tools/ipad_offline/check.sh` 里 `pair` 开头的几步在模拟器里查：配对、离线写、两边都改、换回 Mac、移除。

## 14. 第一阶段的实现位置

| 部分 | 位置 |
|---|---|
| 外壳（第 4 节） | `ipad/Whiteboard/`：`AppDelegate.swift`（窗口、URL scheme、回到前台），`PencilCapture.swift`（4.2、5.1），`ConnectionPlan.swift`（4.1 的每一步怎么走，用例在 `ipad/Tests/`），`ShellViewController.swift`（4.1、4.1.1、4.3、5.2、8.3），`StatusView.swift`（查找、列表、错误页面），`PageHost.swift`、`PageAddress.swift`、`KeptFile.swift`、`Originals.swift`、`PageDrawing.swift`、`OldPages.swift`、`OwnLibrary.swift`、`move.js`（第 13 节），`MacDiscovery.swift`（Bonjour 查找、更新检查），`MacAddress.swift`（地址、本机保存、版本比较），`Settings.bundle`（「重新查找 Mac」、版本号、当前 Mac），`Info.plist`；`ipad/project.yml`、`ipad/make_icon.py` |
| 网页（第 7 节） | `input.js` 的外壳输入部分（输入来源、坐标偏差、估计属性更新、预测），`shell-fallback.js`（0.9.43 版外壳的补救逻辑），`shell.js`（握手），`recorder.js`（7.3），`perf.js`（7.4），`ui.js`（外壳中的笔具盘），`ui-settings.js`（「连接其他设备」面板中的安装页二维码、iPad 上的连接状态和「换一台 Mac」），`exporter.js`（4.1.1） |
| Mac 端服务（第 8 节） | `whiteboard/ipadshell.py`（`/ipad`、`/ipad/version`、`/ipad/Whiteboard.ipa`），`whiteboard/routes/shell.py` 中的路由，`netinfo.BonjourService`（8.4），`runner.py`，`run.py`（`--no-bonjour`） |
| 构建（8.1 节） | `.github/workflows/ci.yml` 的 `ipad` 和 `package` 任务；`packaging/whiteboard.spec`；`packaging/smoke_ipad.py`（检查打包后的应用能提供 IPA 和安装页） |
| 测试 | `tests/e2e/test_shell_input.py`（网页端，含 A2、A4），`tests/test_ipadshell.py`（安装页、版本接口、Bonjour 注册、接口版本范围、下载处理） |

需要在真机上完成的检查：9.1 节的 A1、A3，9.2 节全部，9.4 节，9.5 节的安装与更新，以及 12 节的 Q1 至 Q5、Q7。
