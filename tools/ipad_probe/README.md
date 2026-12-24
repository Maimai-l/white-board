# iPad 独立第 0 步：小测试 App

一次性的工具，回答 `docs/backlog/041-ipad-standalone-steps.md` 里「先排掉的未知数」。名字叫「白板测试」，
bundle id 是 `local.whiteboard.probe`，和正式外壳分开：读不到它的数据，也不会去找 Mac。

```bash
bash tools/ipad_probe/build.sh <输出目录> 1        # 真机版 Probe-1.tipa，再用 2 打一个更新的
bash tools/ipad_probe/build.sh <输出目录> 1 sim    # 模拟器版 Probe.app
```

`xcodegen`、`ldid` 不在 PATH 里时用环境变量 `XCODEGEN`、`LDID` 指定。手写板和 Pencil 采样的代码在打包时从
`packages/inksync` 和 `ipad/Whiteboard/PencilCapture.swift` 拷进去，和正式的是同一份。

模拟器里不用人点：带着 `WB_AUTO=1` 启动，全部跑一遍，结果打在标准输出里，每行前面有 `@@`，最后一行是 `@@ OK`；
`WB_AUTO=swap` 时第三项先跑本机小服务。
`WB_OLD=http://<这台 Mac 的地址>:<端口>` 让第四项用真的白板服务当旧地址；看到 `@@ STOP` 时把那个服务停掉。

## 结论（2026-12-25，iOS 15.5 和 18.2 模拟器）

**已确认** 是跑出来的或者源码、文档里写着的，**推测** 是还没在用户的 iPad 上看到的。

### 一、覆盖安装后数据还在不在

- 已确认：模拟器里构建 2 盖着装在构建 1 上，Documents、Application Support、UserDefaults、网页的 IndexedDB 和
  localStorage 五处都还在。App 数据目录的路径会变，所以不能把完整路径存下来。
- 已确认：TrollStore 更新 App 时只删掉旧的 `.app` 再放进新的，不碰数据目录；卸载才删数据目录
  （[RootHelper/main.m](https://github.com/opa334/TrollStore/blob/main/RootHelper/main.m) 的 `installApp`、`uninstallApp`）。
- 推测：用户的 iPad 上也还在。最后以真机为准。

### 二、存在哪里，系统什么时候清

| 位置 | 系统会不会自己清 | 进不进备份 |
| --- | --- | --- |
| `Documents` | 文档没有列出会清的情形 | 进 |
| `Library/Application Support`、`Library/Preferences`（UserDefaults） | 同上 | 进 |
| `Library/Caches` | 空间很低时可能整个删掉，App 开着时不会 | 不进 |
| `tmp` | App 没在运行时可能清 | 不进 |
| `Library/WebKit/<bundle id>/WebsiteData`（IndexedDB、localStorage） | 文件系统这一层同 `Library`；但 WebKit 自己会删，见下面 | 进（没有标成不备份） |

- 前四行出自苹果的 [File System Basics](https://developer.apple.com/library/archive/documentation/FileManagement/Conceptual/FileSystemProgrammingGuide/FileSystemOverview/FileSystemOverview.html)。
- WebKit 自己删的情形：
  - [空间紧张或者超出总额度时，按最久没用的来源整个删掉](https://webkit.org/blog/14403/updates-to-storage-policy/)；
    文章讲的是 iOS 17 以后的额度，15.6 上的细节没有查到。
  - [网站 7 天没有被操作过，它的 IndexedDB、localStorage 会被删掉](https://webkit.org/tracking-prevention/)，
    [从 iOS 14 起所有 WKWebView 默认都开着这一条](https://webkit.org/blog/10882/app-bound-domains/)。
    对自定义协议算不算数没有写明。
- `navigator.storage`：15.5 上没有 `estimate()`，`persisted()` 是 false，`persist()` 说 true 但再问还是 false；18.2 上
  `estimate()` 给出约 10 GB，`persist()` 是 false。所以拿不到「不会被删」的保证。
- `isPurgeable` 对每个目录都是「否」，连 Caches 和 tmp 也是：它说明不了目录会不会被清，不能拿来判断。
- 所以：网页的库只当缓存；没发出去的笔迹另外在 Documents 或 Application Support 里存一份文件。

### 三、页面从 App 里加载，跟不跟手

「自动画」每秒 240 个采样、送 6 秒，两种方式的动作完全一样。每个系统各跑 6 次，两种方式轮流先跑；下面是每次的中位数
落在哪里，毫秒，从采样自己的时间戳算起：

| | 送到页面 | 画完那一帧 | 下一帧开始 |
| --- | --- | --- | --- |
| 15.5，自定义协议 | 4.4 到 7.6 | 18.4 到 21.9 | 35.0 到 38.6 |
| 15.5，本机小服务 | 4.9 到 7.0 | 18.9 到 21.0 | 35.6 到 37.7 |
| 18.2，自定义协议 | 1.9 到 5.5 | 17.6 到 21.2 | 34.2 到 37.8 |
| 18.2，本机小服务 | 2.0 到 5.5 | 17.5 到 21.2 | 34.2 到 37.9 |

- 已确认：模拟器里分不出快慢，同一种方式跑两次就能差 4 毫秒。中文、粗体、系统字体、衬线的字宽完全一样。
  合并、预测、压力、倾斜都由 App 送进页面，两种方式收到的一样。
- 已确认：iOS 15.5 的网页没有 `getCoalescedEvents`、`getPredictedEvents`，合并和预测只能靠外壳送。
- 推测：真机上也没有差别，因为加载完以后两边跑的是同一份代码。真 Pencil 的数字要用户写几笔。

### 四、旧地址下没发出去的笔迹能不能搬

能，而且 Mac 不用开着。旧地址分别用了 127.0.0.1 的小服务，和用局域网地址打开的真白板服务；停掉以后再读，两个系统结果一样：
IndexedDB 里的 3 笔、只在 localStorage 里的 1 笔、一块 1000 笔的白板全部读出来，搬到新地址后用 `cache.js` 读回来一致，
搬两次也不重复。1.4 MB 用时 0.15 秒（15.5）和 0.6 秒（18.2）。

| 办法 | 结果 |
| --- | --- |
| `loadHTMLString(空页, baseURL: 旧地址)`，再跑脚本读出来 | 可以，不会发出任何请求 |
| `loadSimulatedRequest(旧地址, responseHTML: 空页)` | 可以，iOS 15 起有 |
| 同上，页面里再从自定义协议载入 App 带的代码 | 可以：来源还是旧地址，数据不用搬，连真的服务也收 |
| 照常打开旧地址 | 不行，连不上 |
| 在新地址的页面里直接读 | 不行，读到的是空的 |
| 端口不同的同一台 | 不行，也是空的：旧地址要连端口一起记对 |
| 让自定义协议的处理器顶替 `http` | 不行，登记那一步就抛异常，App 直接崩 |

- 要搬的不只是 IndexedDB：页面关掉那一刻没写完的在 localStorage 的 `inksync:left:…` 里。
- 新版本第一次打开就搬：搬完之前旧地址不会再有人操作，碰上面 7 天那一条。用过几个地址（换过主机名、端口）就每个都搬。
  旧地址有哪些：外壳自己记着上一次的；`WKWebsiteDataStore` 列得出主机名，但没有端口。

### 五、微信里能不能选到

- 已确认：登记 PDF 以后，Safari 的共享菜单第一排就有「白板测试」，点了能收到文件；App 没开着时也收得到。
  文件由系统拷进 `Documents/Inbox`，同名的自动加 `-1`。
- 推测：微信的「用其他应用打开」走同一套登记，应当也有。模拟器里装不了微信，要用户看。

### 附：换成自定义协议以后别的功能

- **POST 文件会丢**：内容是文字或 ArrayBuffer 时收得到，是 Blob、File、FormData 时处理器收到的是空的（15.5、18.2 都是）。
  现在有四处这样发：封面（`boards.js`）、导入 PDF 两处（`app.js`）、反馈（`ui-feedback.js`）。
- **真的白板服务不收**：网页的 WebSocket 会带上来源 `wbprobe://app`，`inksync/guard.py` 回 403。App 自己用
  `URLSessionWebSocketTask` 连同一个地址，收（15.5、18.2 都试过）。

## 对第 1 步的影响：用自定义协议

- 跟手、字体没有差别，所以按别的理由选。
- 本机小服务有三个麻烦：切到后台时系统可能收走监听的端口，回来要重新监听
  （[TN2277](https://developer.apple.com/library/archive/technotes/tn2277/_index.html)）；端口被别的 App 占了就得换，一换端口就是
  新的来源，存的东西全都看不到；同一台 iPad 上别的 App 也能连进来。自定义协议都没有。
- 小服务的好处是页面几乎不用改，HTTP 和 WebSocket 都能照原样转给 Mac。用自定义协议要补两件事：
  1. 发文件的四处先转成 ArrayBuffer 再发；
  2. WebSocket 由 App 代连：`Net` 已经能换传输（`transport` 选项），Mac 端不用改，旧版本的 Mac 应用也连得上。
     让网页直接连就得让 Mac 放行新来源，旧版本的 Mac 应用会一直拒绝。
- 搬家用 `loadHTMLString`，不用先连上 Mac 补发。
- 最省事的退路是表里第三种办法：页面仍然算旧地址的，数据不动、Mac 不改，只是代码由 App 带。它离不开 Mac 的地址，
  没有 Mac 的人用不了，地址一变又要搬，所以不当成长期做法。

## 用户在 iPad 上做的

1. 把 `Probe-1.tipa` 存到 iPad，用 TrollStore 装上，打开「白板测试」，等五秒，确认标题是「构建 1」。
2. 不要删掉它，用 TrollStore 直接装 `Probe-2.tipa`。
3. 打开，确认标题是「构建 2」。看「一 覆盖安装」：五处都该写「还在，读到别的构建写的」。
4. 点「写字，从 App 加载」，点「自动画 6 秒」，等它停下，再用 Pencil 写三行字，点「写完返回」。
5. 点「写字，从本机小服务加载」，同样做一遍。留意两次跟手有没有差别。
6. 点「搬没发出去的笔迹」，等几秒，最后几行的「搬过去」应当有 `c1 c2 c3 c4`。
7. 打开微信里的一份 PDF，点右上角的「…」，选「用其他应用打开」，看列表里有没有「白板测试」；有就点它。
8. 回到「白板测试」，点「拷贝全部结果」，发回来，并说一句第 5 步的感觉、第 7 步有没有看到。
