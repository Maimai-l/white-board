[English](protocol.md) | 简体中文

# 同步协议

客户端与服务端通过 `/ws` 上的一条 WebSocket 同步白板，消息为 JSON 文本；另有若干 HTTP 接口提供页面、缩略图和文档板。本文描述协议版本 2（inksync 0.2 起）。

客户端先在本地绘制，再发送操作。服务端负责编号、转发和保存操作，不阻塞本地绘制。

协议分两层：

- **核心**（inksync）：握手、打开白板、操作、实时笔迹、回执、心跳、只读状态、错误。任何挂载了 inksync 的服务端都一样。
- **白板应用的扩展**：跟随当前白板、白板列表、文件夹、排序和权限名单，见[白板应用的扩展](#白板应用的扩展)。

| 项目 | 值 |
| --- | --- |
| 协议版本 | 2（`inksync.server.PROTOCOL`） |
| WebSocket 路径 | `/ws` |
| 消息格式 | JSON 文本帧；每条消息是一个带类型字段 `t` 的对象。二进制帧和非对象的 JSON 被忽略。 |
| 单条消息上限 | 8 MB（`inksync.server.MAX_WS_MESSAGE`） |
| 服务端心跳 | 每 20 s 发送一次 WebSocket ping |
| 默认端口 | 8848；被占用时本次运行改用下一个可用端口 |

## 通道

笔画数据通过两个通道传输：书写过程中的实时采样点，以及改变白板内容的操作。

| 通道 | 消息 | 是否保存 | 用途 |
| --- | --- | --- | --- |
| 实时笔迹 | `live` | 否 | 书写过程中的采样点，使其他设备在书写的同时看到笔画 |
| 操作 | `op` | 是 | 完成的笔画、擦除、清空、撤销、白板设置 |

`live` 消息丢失后无需补发：笔画结束时发送的 `op` 包含完整的点列。

## 连接

### 握手

WebSocket 握手请求先检查来源，不符合的返回 403、不建立连接：有 `Origin` 头时必须与服务端同源（或在使用者允许的名单中），`Host` 必须是 IP 地址、`localhost`、`*.local` 或本机主机名（见[请求来源](#请求来源)）。

连接上的第一条消息必须是 `hello`；收到 `hello` 之前，服务端忽略其他所有消息。

| `hello` 字段 | 类型 | 说明 |
| --- | --- | --- |
| `v` | 整数 | 协议版本，2。 |
| `client` | 字符串 | 客户端 id，须符合 `^[A-Za-z0-9_-]{4,64}$`，否则服务端分配新的 id。同一个 id 只有最新的连接收得到广播，所以每个打开着的页面要用自己的 id。 |
| `space` | 字符串 | 空间名称，`^[a-z0-9-]{0,32}$`，默认空串。白板应用中空串是用户自己的白板，已安装应用的名字各是一个空间。 |
| `board` | 字符串或 null | 要打开的白板 id，`^[A-Za-z0-9_-]{1,64}$`。跟随模式下是客户端上次显示的白板。 |
| `since` | 整数 | 客户端在这块白板上收到的最后一个 `seq`。 |
| `epoch` | 字符串或 null | 客户端在这块白板上收到的最后一个 `epoch`。 |
| `create` | 对象 | 可选。白板不存在时用于新建，见[打开白板](#打开白板)。 |
| `readonly` | 布尔值 | 可选。只读打开：不能书写，也不发送实时笔迹。 |
| `follow` | 布尔值 | 可选。由服务端决定打开哪块白板（白板应用的页面用它跟随当前白板）。 |
| `device` | 字符串 | 可选。设备类型，只用于服务端日志，例如 `mac`、`ipad`。 |
| `pending` | 数组 | 可选。待发队列里还没收到回执的 `cid`。服务端在快照的 `applied` 里答复其中哪些已经应用过。 |

服务端以 `init` 或 `sync` 应答，见[序号、纪元与重连](#序号纪元与重连)。同一连接上的第二条 `hello` 被忽略。

| 握手失败 | 服务端的应答 |
| --- | --- |
| `v` 不是 2 | `{"t":"error","reason":"version","supported":[2]}`，然后关闭连接。没有 `v` 的 `hello` 是 1.0.x 页面，只在白板应用的用户空间中接受，见 [1.0.x 页面](#10x-页面)。 |
| 空间不存在 | `{"t":"error","reason":"space"}`，然后关闭连接。 |
| 打开白板失败 | `{"t":"error","reason":…}`，然后关闭连接。原因见下表。 |

客户端的身份（`Principal`）在连接建立时按请求确定，握手里的内容改变不了它。

### 打开白板

`hello` 和 `open` 用同样的规则打开白板。

| 请求 | 结果 |
| --- | --- |
| 有 `board`，没有 `follow` | 白板已存在：经规则 `can_open` 许可后打开；`create` 被忽略，已有白板的元数据不变。白板不存在且有 `create`：依次检查 `can_create`、新建速率（`create_limit`）和字段，通过后新建。白板不存在且没有 `create`：拒绝。 |
| 有 `follow: true` 或没有 `board` | 由服务端的扩展决定打开哪块白板（白板应用打开当前白板）。没有这样的扩展时拒绝。 |
| `readonly: true` | 连接只读，`caps.write` 为 false；它发出的操作都被拒绝，实时笔迹被忽略。 |

| `error` 的 `reason` | 含义 |
| --- | --- |
| `board` | 白板 id 不合法，或白板不存在且没有 `create`。 |
| `create` | `create` 不合法（画布、图片层或 `data` 不合规）。 |
| `denied` | 规则不允许打开或新建。 |
| `rate` | 新建白板过于频繁。 |

`create` 的字段：

| 字段 | 说明 |
| --- | --- |
| `name` | 白板名称。 |
| `canvas` | 画布，见 [format.zh-CN.md](format.zh-CN.md#meta-字段)。 |
| `background` | 背景。 |
| `layers` | 图片层。 |
| `data` | 使用者自己的字段。 |

```jsonc
{"t":"hello","v":2,"client":"k3m9x0a1b2c4","space":"qb","board":"u42-q3","since":0,"epoch":null,
 "create":{"name":"第 3 题","canvas":{"mode":"fixed","width":800,"height":1400},
           "layers":[{"src":"/static/q3.png","x":0,"y":0,"width":800}],"data":{"question":3}}}
```

一条连接同一时间显示一块白板。`open` 在同一连接上切换到另一块白板，字段与 `hello` 中的 `board`、`since`、`epoch`、`create`、`readonly`、`pending` 相同；成功时应答 `init` 或 `sync`，失败时应答带 `board` 的 `error`，连接不断开。读那块白板时出了意外的错，服务端以 1011 关闭连接，客户端重连后再要一次；`hello` 也一样。要了白板之后发出的 `ping` 已经有了 `pong`、白板还没有来，客户端也当作连接失效。

### 客户端保活与重连

网页客户端（`net.js`）自行检测失效的连接。对端睡眠或断网时，套接字既不报错也不关闭：连接失效之后 Chromium 约 80 s 才报告，macOS 的 `WKWebView` 在 150 s 内没有触发 `onclose`；正在建立的连接要 60 s 以上才失败。

| 设置 | 值 |
| --- | --- |
| 建立连接的时限 | 5 s，超时后放弃这次连接 |
| `ping` 间隔 | 4 s |
| 判定连接失效 | 10 s 内没有收到任何消息；第一份白板内容到达之前为 20 s。客户端不等 `onclose`，直接放弃旧连接并重连 |
| 重连间隔 | 400、800、1500、3000 ms（之后一直使用最后一个值） |
| 立即重连的事件 | 浏览器 `online` 事件；未连接时窗口 `focus`、页面变为可见 |
| 立即检查的事件 | 已连接时窗口 `focus`、页面变为可见、计时器停顿之后（例如 iPad 锁屏）：发送一次 `ping`，3 s 内没有收到消息则重连 |

断线期间页面照常书写和翻页。重新连接后，客户端补发待发队列，并重新请求断线期间没有取到的图片层。

### 待发队列

每个操作都先放入待发队列，收到对应的 `ack` 之后才移除。

- 每项记录 `{cid, board, op, epoch}`：操作所属的白板，和写它时那块白板的 `epoch`。切换白板之后，之前那块白板上没送达的操作照样发往那块白板。
- `cid` 的格式为 `<客户端 id>-<时间的 36 进制>-<计数器的 36 进制>`。服务端只记得住 1 到 128 个可见 ASCII 字符的 `cid`；别的照样执行，重发时认不出来。
- 待发队列保存在浏览器缓存（IndexedDB）中，页面重新载入后恢复。每个操作发出时就单独存一条，不等下一次保存白板内容；页面关掉的那一刻还没确认存下的几条另放进 `localStorage`，下次打开时一起读出来。收到回执的到下一次保存白板内容时一起删；页面在那之前就没了的话，靠 `applied` 去掉。浏览器存不下时照常书写和发送，Mac 的日志里记一行。
- 白板的内容也存在那里，连同存它的页面是哪个构建。别的构建的页面照样先把它显示出来，但向服务端要整块白板，不按序号补：存它的页面可能丢掉了自己不认识的字段。待发队列不受影响。
- 白板已经彻底删除（`deleted`）、一直送不到的，30 天后从浏览器缓存里清掉，和回收站保留白板的时间相同。
- 每次收到 `init`、`sync` 或 `switch` 后，客户端按顺序发出待发队列中还没有从这条连接上发过的操作，每项带着自己的 `board` 和 `epoch`。`epoch` 说明写在哪一块上，也证明这台设备打开过那块白板，见[操作](#操作)。
- `hello`、`open` 之后，白板的内容还没到时做的操作先放着，内容到了再一起发。1.3 和更早的页面会先发一遍，到了之后把整个队列再发一遍。
- 服务端不收的书写类操作不悄悄删掉，见[回执](#回执)。
- 笔还按着时收到另一块白板的快照，客户端等这一笔写完再换，期间的消息按顺序记下；这一笔、擦除和正在编辑的字都以原来那块白板的 `board` 发出。连续 3 秒没有新的采样，就当抬笔的信号丢了，写到哪算到哪。
- `hello` 和 `open` 的 `pending` 列出队列里的全部 `cid`，包括留着的，和它们的 `covers`；快照的 `applied` 是其中服务端已经应用过、只是回执没有送到的；客户端先把它们移出队列，再发其余的。
- 回执只说明服务端收下了，存盘在几秒之后。客户端把收下不到 30 秒的书写类操作多留一份，也列在 `pending` 里；服务端说存不进去（`unsaved`）时一直留着。重连后 `server.run` 变了，说明服务端重启过：不在 `applied` 里的放回队列再发一次，这样那几秒里断电也不丢。服务端没重启的不再发。
- 白板删除之后又用同一个 id 新建的是另一块，`epoch` 里的标记不同。写在原来那块上的 `add`、`restore`、`update` 不发，留在队列里，并触发 `rejected`（`deleted`，`held` 为真），其他操作丢弃；原来那块又打开时再发。文件移走之后又放回的是同一块。
- `pending` 有多长都如实答复。没收过的只认领前 5000 个（`hub.MAX_CLAIMS`），免得挤掉别的客户端认领的；后面的照样可以发，收过的照样认得出来，只是没有下面「旧连接」那条的保护。编号所在的白板还在、不在内存里时先载入，以它文件里记的为准；读不出来就不列进 `applied`。
- 只读打开（`readonly`）的连接不发待发队列，`pending` 是空数组，页面也不读出上次记下的：服务端在这条连接上一律不收，内容留给能写的连接去送。白板临时只读（`locked`）不同，照常发，被拒绝的留着，解除之后再发。
- 发其余的之前，对同一个文字框连着改的几步并成一步：改之前的样子用第一步的，结果和 `cid` 用最后一步的，并掉的 `cid` 列在 `covers` 里。发给上一次运行的服务端（`server.run` 变了）、没收到回执的不并：服务端也可能换成了 1.3 或更早的版本，不认得收过的 `cid`。写在别的白板上的也不并：服务端重启后还没读进那块白板，不会把上面收过的列进 `applied`。
- `remove` 或 `clear` 收下之后，之前没被收下、留着的改动里去掉这些笔画：后来删掉的不会因为重发又回来。
- 队列里有发过、还没收到回执的文字框改动时，客户端在 `hello` 中不带有效的 `since` 和 `epoch`，取整块白板。服务端可能收下了删除却把框留着（见[合并文字框](#合并文字框)），这时没有操作可以补发。
- 收到快照后，客户端将属于这块白板的待发操作重新应用到本地白板上。

## 客户端发往服务端的消息

核心消息：

| `t` | 字段 | 服务端的应答 |
| --- | --- | --- |
| `hello` | 见[握手](#握手) | 向发送方发送 `init` 或 `sync` |
| `open` | `board`、`since`、`epoch`、`create`、`readonly`、`pending` | 向发送方发送 `init`、`sync` 或 `error` |
| `op` | `cid`、`op`、`board`（省略时为连接当前的白板）、`epoch`（可选，写它时客户端在那块白板上收到的 `epoch`）、`base`（可选，见[合并文字框](#合并文字框)）、`covers`（可选，并进这一条的 `cid`，见[待发队列](#待发队列)） | 向发送方发送 `ack`；操作被接受时向显示这块白板的其他连接发送 `op` |
| `live` | `id`、`phase` 及各阶段的字段 | 加上 `src` 后转发给显示同一块白板的其他连接 |
| `ping` | `ts` | 返回带相同 `ts` 的 `pong` |
| `unlock` | — | 经规则 `can_unlock` 许可后解除只读，向显示这块白板的连接发送 `locked` |

其他消息由服务端的扩展注册（白板应用的见[白板应用的扩展](#白板应用的扩展)）；没有注册的消息被忽略。

```jsonc
{"t":"hello","v":2,"client":"k3m9x0a1b2c4","follow":true,"board":"49b773c7c7c2","since":42,"epoch":"a1b2c3d4e5f6","device":"ipad"}
{"t":"open","board":"u42-q4","since":0,"epoch":null,"create":{"name":"第 4 题"}}
{"t":"op","cid":"k3m9x0a1b2c4-m1x2y3-7","board":"49b773c7c7c2","op":{"op":"clear"}}
{"t":"live","id":"c3f1-17","phase":"b","tool":"pen","color":"#1b1b1f","w":3}
{"t":"live","id":"c3f1-17","phase":"m","p":[120.5,40.25,0.03, 121.0,41.0,0.04]}
{"t":"live","id":"c3f1-17","phase":"e"}
{"t":"ping","ts":1730000000000}
{"t":"unlock"}
```

### 实时笔迹

`live` 消息描述一条正在书写的笔画，以笔画 `id` 标识。

| `phase` | 字段 | 含义 |
| --- | --- | --- |
| `b` | `tool`、`color`、`w`、`p`（可选） | 笔画开始。`id` 已在显示中的 `b` 用 `p` 整条替换这条实时笔画；形状识别在抬笔之前把笔画换成规整的图形时用到它。 |
| `m` | `p`：`[x, y, 压感, ...]` | 新的采样点，追加到笔画末尾 |
| `e` | `p`（可选） | 笔画结束。接收方保留这条实时笔画 5 s，或直到对应的 `add` 到达。 |
| `x` | — | 笔画作废，接收方将其移除 |

服务端不校验也不保存 `live` 消息。

## 服务端发往客户端的消息

| `t` | 接收方 | 字段 |
| --- | --- | --- |
| `init` | `hello` 或 `open` 的发送方 | 见[快照字段](#快照字段)，含 `strokes` |
| `sync` | `hello` 或 `open` 的发送方 | 见[快照字段](#快照字段)，以 `ops` 代替 `strokes` |
| `switch` | 被服务端移到另一块白板的连接（白板应用：跟随的连接） | 与 `init` 相同 |
| `op` | 显示同一块白板的其他连接 | `op`（含 `seq`）、`src`、`board` |
| `ack` | `op` 的发送方 | `cid`、`board`、`seq`、`op`（被接受时）、`rejected`（被拒绝时）、`boxes`（文字框和别人的改动合并过时，见[合并文字框](#合并文字框)），见[回执](#回执) |
| `live` | 显示同一块白板的其他连接 | 原 `live` 消息的字段，加上 `src` |
| `pong` | `ping` 的发送方 | `ts` |
| `caps` | 权限发生变化的连接 | `caps`：`{write, clear, meta, unlock}` |
| `locked` | 显示这块白板的连接 | `board`、`locked`：白板进入或解除只读 |
| `unsaved` | 所有连接 | `reason`：有内容写不进磁盘的原因，`full`（磁盘空间不足）或 `error`；`null` 是都存上了。原因变化时才发 |
| `deleted` | 显示这块白板的连接 | `board`：白板被删除 |
| `error` | 握手或 `open` 的发送方 | `reason`，可选 `detail`、`board`、`supported` |

```jsonc
{"t":"init","v":2,"server":{"name":"inksync","version":"0.2.0","protocol":2,"build":"1.1.0","run":"9f2c41d07a3e"},
 "client":"k3m9x0a1b2c4","info":{...},"board":{...},"strokes":[...],"seq":42,"epoch":"a1b2c3d4e5f6",
 "locked":null,"caps":{"write":true,"clear":true,"meta":false,"unlock":false},"readonly":false}
{"t":"sync","v":2,"server":{...},"client":"k3m9x0a1b2c4","info":{...},"board":{...},"ops":[...],
 "seq":45,"epoch":"a1b2c3d4e5f6","locked":null,"caps":{...},"readonly":false}
{"t":"op","op":{"op":"remove","ids":["c3f1-17"],"seq":43},"src":"k3m9x0a1b2c4","board":"49b773c7c7c2"}
{"t":"ack","cid":"k3m9x0a1b2c4-m1x2y3-7","board":"49b773c7c7c2","seq":43,"op":{"op":"remove","ids":["c3f1-17"],"seq":43}}
{"t":"ack","cid":"k3m9x0a1b2c4-m1x2y3-8","board":"49b773c7c7c2","seq":43,"rejected":"denied"}
{"t":"live","id":"c3f1-17","phase":"m","p":[...],"src":"k3m9x0a1b2c4"}
{"t":"caps","caps":{"write":true,"clear":true,"meta":true,"unlock":true}}
{"t":"locked","board":"49b773c7c7c2","locked":null}
{"t":"error","reason":"denied"}
```

### 快照字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `v` | 整数 | 协议版本（只在 `hello` 的应答中）。 |
| `server` | 对象 | `{name, version, protocol, build, run}`（只在 `hello` 的应答中）。`run` 每次启动都不一样；有它就说明服务端会合并文字框。前端的构建号与 `build` 不同时，页面是旧的（`outdated` 事件）。 |
| `client` | 字符串 | 服务端为该连接记录的客户端 id（只在 `hello` 的应答中）。 |
| `info` | 对象 | 使用者的 `info(request)` 钩子提供的内容（只在 `hello` 的应答中）。白板应用见下表。 |
| `board` | 对象 | 白板的元数据，见 [format.zh-CN.md](format.zh-CN.md#meta-字段)。 |
| `strokes` | 数组 | 全部笔画，按 `n` 升序，点列为扁平数组。 |
| `ops` | 数组 | `seq` 大于 `since` 的操作，按顺序排列。 |
| `seq` | 整数 | 白板当前的 `seq`。 |
| `epoch` | 字符串 | 白板的纪元。 |
| `applied` | 数组 | 请求带 `pending` 时才有：其中已经应用过的 `cid`。 |
| `locked` | 对象或 null | 正常白板为 `null`；否则为只读原因，见[只读白板](#只读白板)。 |
| `caps` | 对象 | 这条连接在这块白板上能做什么：`write`（书写）、`clear`（清空）、`meta`（改元数据）、`unlock`（解除只读）。 |
| `readonly` | 布尔值 | 连接是否只读。 |
| `transient` | 布尔值 | 只在临时白板的快照中出现，值为 `true`：白板只在服务端内存中，前端不缓存它的内容、视图和待发操作。见[速写](sketch.zh-CN.md)。 |
| `unsaved` | 字符串 | 只在有内容写不进磁盘时出现，取值同 `unsaved` 消息的 `reason`。 |

白板应用的 `info`：

| 字段 | 说明 |
| --- | --- |
| `version` | 程序版本号 |
| `hostname` | `<名称>.local` 形式的主机名 |
| `port` | 监听端口 |
| `urls` | 候选地址：`http://<主机名>.local:<端口>/`，以及已知时的 `http://<局域网 IP>:<端口>/` |
| `data_dir` | 存储目录 |

## 白板应用的扩展

白板应用在用户空间（空间名为空串）上加了下列功能（`whiteboard/hub.py`）。

### 跟随当前白板

白板应用的页面以 `follow: true` 连接，服务端打开「当前白板」。Mac 上选择、新建或删除白板之后，服务端向所有跟随的连接发送 `switch`，它们一起切换。回收站中的白板不会是当前白板。当前白板不变时，重连的客户端按续传规则得到 `sync`。

跟随的连接收到的 `init`、`sync`、`switch` 另外带有 `boards`（白板列表，按显示顺序）、`folders`（文件夹名单，包括空文件夹）和 `together`（「同步切换白板」开着没有）。

关掉「同步切换白板」（`together` 为 `false`）后，有 `manage` 权限的其他设备自己选看哪块：它的 `sel` 和 `newboard` 只切换自己，不改变当前白板；别处换当前白板也不带动它；重连时打开 `hello` 里的 `board`。它用 `POST /api/doc` 等接口新建的白板由它自己再发 `sel` 打开。它看的白板被删除时回到当前白板。这台 Mac 上的页面和没有 `manage` 权限的设备仍然一起看当前白板。

`boards` 包括回收站中的白板，客户端据此显示回收站；它们带有 `data.trashed`（见 [format.zh-CN.md](format.zh-CN.md#回收站)）。回收站中的白板记录的文件夹可能已不在 `folders` 中。

### 扩展消息

客户端发往服务端（都需要 `manage` 权限；没有权限或没有产生改动的消息没有应答）：

| `t` | 字段 | 行为 |
| --- | --- | --- |
| `sel` | `board` | 将 `board` 设为当前白板，所有跟随的连接收到 `switch`。白板不存在、已是当前白板或在回收站中时忽略。只读白板会从磁盘重新读取。 |
| `together` | `on` | 开关「同步切换白板」，发送 `boards`。打开时，发来的连接正在看的白板成为当前白板，其他连接收到 `switch`。 |
| `newboard` | `kind`、`folder`（可选） | 新建白板（`kind` 为 `note` 时是 column 画布，其他值为无限画布）并设为当前白板，发送 `switch`。`folder` 为已有文件夹时，新白板放入该文件夹。文档板通过 `POST /api/doc` 新建。 |
| `delboard` | `board` | 将白板移入回收站：把 `data.trashed` 设为当前时间，不删除任何文件。若它是当前白板，按顺序第一块不在回收站中的白板成为当前白板（没有则新建一块空白板）并发送 `switch`；否则发送 `boards`。已在回收站中的白板忽略。 |
| `duplicate` | `board` | 复制白板：新的 id，笔画、背景、画布和文件夹都相同，排在原白板之后。名字是原白板显示的名字加 ` 副本`（未命名的白板显示为 `白板`、`笔记`，或去掉扩展名的文档文件名，与客户端的 `boardLabel` 相同）。文档板的原件和缩略图一并复制。当前白板不变。发送 `boards`。回收站中的白板、速写板和只读白板忽略。 |
| `restore` | `board` | 将白板移出回收站（删除 `data.trashed`），发送 `boards`。白板保留原来的文件夹；该文件夹已不在文件夹名单中时重新加入。当前白板不变。不在回收站中的白板忽略。 |
| `purge` | `board` | 彻底删除回收站中的一块白板：白板文件、缩略图和文档原件。发送 `boards`。不在回收站中的白板忽略。 |
| `emptytrash` | — | 彻底删除回收站中的全部白板，同 `purge`。发送 `boards`。回收站为空时忽略。 |
| `rename` | `board`、`name` | 给任意一块白板改名，发送 `boards`。不改变 `updated`。没有改成时（例如文件不在），只向发来的连接发送 `boards`。 |
| `folder` | `board`、`folder` | 将白板放入文件夹（写 `data.folder`）；空串表示移出。新的名字会登记到文件夹名单中。发送 `boards`，不改变 `updated`。 |
| `order` | `ids` | `ids` 是发送方在当前层级（最外层或某个文件夹内）看到的顺序。所列白板只在它们原本占据的位置之间调换，其他白板位置不变。至少需要 2 个已知 id。发送 `boards`。 |
| `newfolder` | `name` | 新建空文件夹。名字为空或已存在时忽略。发送 `boards`。 |
| `delfolder` | `name` | 删除文件夹，其中的白板移出文件夹，不删除任何白板。回收站中的白板保留该文件夹名称，`restore` 时放回重新建立的文件夹。发送 `boards`。 |
| `renamefolder` | `name`、`to` | 给文件夹改名，并更新其中各白板的 `data.folder`。`to` 为空、与 `name` 相同或已存在，或 `name` 不存在时忽略。发送 `boards`。 |

跟随的连接还可以发 `view`（不需要权限），见[连接的设备](#连接的设备)。

服务端发往跟随的连接：

| `t` | 字段 | 说明 |
| --- | --- | --- |
| `boards` | `boards`、`folders`、`together`、`board` | 只是白板列表变了（例如改名之后），客户端无需重新载入笔画。 |
| `perms` | `perms` | 权限变化后的权限名单，见[权限](#权限)。 |
| `devices` | `devices` | 设备名单变了（有设备连上、断开，或报来新的视野）。见[连接的设备](#连接的设备)。 |
| `feedback` | `id`、`state`；这台 Mac 上的页面另有 `title`、`source`、`submitted_at` | 一份反馈的状态变了，见[反馈](#反馈)。 |
| `picture` | `src` | 一张图片的文件存好了：先收到内容、还在画灰框的页面马上重新取。只发给所看的白板上有这张图的连接。见 [format.zh-CN.md](format.zh-CN.md#图片文件)。 |
| `feedback-login` | `ok` | 在这台 Mac 上发起的 GitHub 登录结束了。只发给这台 Mac 上的页面。 |

没有 `manage` 权限的连接在 `boards` 中只看得到自己所在的那一块，`folders` 为空。

文件夹以名字区分，见 [format.zh-CN.md](format.zh-CN.md#文件夹)。

回收站中的白板保留 30 天（`hub.TRASH_TTL`）。服务端在启动时以及之后每小时（`hub.PURGE_INTERVAL`）彻底删除超过期限的白板，每删除一块记一行日志，并向跟随的连接发送 `boards`（当前白板变了时发送 `switch`）。

### 连接的设备

各设备显示哪些设备打开了白板、各自在看哪里，点「前往」跳到那台设备看到的范围。跟随的连接在 `init` 和 `sync` 的 `devices` 字段中收到名单，名单变化时收到 `{"t":"devices","devices":[…]}` 消息。名单里也有收到它的页面自己，页面按 `id` 认出自己。

| 字段 | 说明 |
| --- | --- |
| `id` | 连接的客户端 id（`hello` 中的 `client`）；同一页面重连时不变 |
| `role` | 页面在 `hello` 中报 `device: "ipad"`（1.0.x 页面为 `role`）时是 `ipad`；其余来自本机（`netinfo.is_local_request`）的是 `mac`，否则是 `browser` |
| `label` | 显示的名字：页面在 `view` 中报的 `name`，没报时按 `role` 是 `Mac`、`iPad` 或 `浏览器`。重名的从第二个起加编号，例如 `iPad 2` |
| `view` | 可选。这台设备最近报来的视野：`{board, x0, y0, x1, y1}`，世界坐标的可见矩形 |
| `editing` | 可选。这台设备正在编辑的文字框的 id；这期间别的设备不改这个框 |

- 名单包含跟随当前白板的连接，按连接的先后排列；同一客户端 id 只出现一次。打开指定白板而不是跟随的连接（速写页、嵌入的应用、应用白板的查看器）不在名单中。
- 每个连接只在它手里的名单变化时收到消息：`init` 之前不发，同一页面在旧连接断开之前以相同的客户端 id 重连也不产生消息。1.0.x 页面不会收到。

页面发 `{"t":"view","name":"…","view":{…}|null,"editing":"…"|null}` 报自己的名字、视野和正在编辑的文字框：

- `name`：最多 40 个字，连续空白合成一个空格。白板应用的页面在 Mac 窗口中报 `Mac`，在 iPad 上报 `iPad`，在浏览器中按系统和浏览器报，例如 `Windows 上的 Edge`。
- `view`：`board` 是页面所在的白板，坐标是有限的数，绝对值不超过 10⁷（`hub.VIEW_LIMIT`），且 `x1 > x0`、`y1 > y0`，取两位小数。`null` 表示没在看白板（例如开着白板库）。不合规的 `view` 记一行日志后忽略。
- `editing`：笔画 id，没在编辑文字框时是 `null`。编辑期间页面每 3 秒再发一次；最后一次之后 10 秒（`hub.EDITING_TTL`）放开这个框，掉线却没有断开连接的设备不会一直占着。连接断开时马上放开。
- 视野只保存在内存中，不写入白板文件。页面在平移、缩放停下 300 毫秒后、换白板、重新连上和开关白板库时报一次，没变化时不报。

### 已安装应用的空间

`apps/` 下每个已安装的应用是一个空间，白板保存在 `spaces/<应用名>/`。只有已安装的应用名能打开空间；运行中安装的应用立即可用。规则：能写字的设备可以打开和新建白板（每分钟最多 60 块），修改元数据和解除只读需要 `manage`。应用的白板不进入用户的白板列表，Mac 在白板库边栏的「应用」中按应用分页查看（只读）。

## 操作

操作是 `op` 消息中的 `op` 对象；每个被接受的操作都会改变它所属的白板（`op` 消息的 `board`，省略时为连接当前的白板），并获得那块白板的下一个 `seq`。

操作所属的白板不是连接当前的白板时，还要经规则 `can_open` 许可。只读连接的操作都被拒绝。

`can_open` 不许可时还有一种情况照收：断线时写的、换白板那一刻还在路上的笔迹。下面几条都要成立：

- 规则 `can_deliver_late` 许可（默认不许可；白板应用许可）；
- 操作是 `add`、`restore`、`update`、`remove`、`mask` 或 `tag`，并经 `can_write` 许可。`clear` 和 `meta` 不收；
- 这台设备打开过这块白板：这条连接上打开过，或者 `op`、或 `hello` 的 `board` 带着服务端为这块白板发出的 `epoch`。
  `epoch` 从签发起 30 天内有效（`EPOCH_TTL`）；临时白板的 id 会重复使用，要是现在这一块的 `epoch`。

客户端 id 由客户端自己报，不作为依据。`epoch` 只随快照发给打开了这块白板的连接，后半段是服务端的签名，所以持有它就说明打开过；服务端重启后照样认得，过期的不认：内容照旧留在设备上，`rejected` 的 `held` 为真。见[序号、纪元与重连](#序号纪元与重连)。

| `op` | 字段 | 规则 | 服务端行为 | 广播形式 |
| --- | --- | --- | --- | --- |
| `add` | `strokes` | `can_write` | 校验全部笔画，忽略已存在的 id，为每条笔画分配新的 `n`。 | `add` |
| `restore` | `strokes` | `can_write` | 与 `add` 相同，但保留每条笔画自带的 `n`。 | `add` |
| `update` | `strokes` | `can_write` | 文字框先合并，见[合并文字框](#合并文字框)。用给出的整笔数据（`id` 相同）换掉已有的笔画，保留各自的 `n`。忽略未知的 id 和没有变化的笔画。操作带的是结果而不是增量，同一个操作应用两次不会有变化；发送方收到自己的 `update` 时保留本地的那份。套索移动、缩放笔迹用它。 | `update`，只含有变化的笔画 |
| `remove` | `ids` | `can_write` | 删除所列笔画，忽略未知的 id。 | `remove` |
| `mask` | `masks`：`[{id, m}]` | `can_write` | 用 `m` 替换各笔画的遮罩；`m` 为空时删除遮罩。忽略未知的 id、未变化的遮罩，和橡皮擦不掉的内容（文字框、这一版不认识的种类）。 | `mask`，只含发生变化的项 |
| `tag` | `tags`：`[{id, grp?, lock?}]` | `can_write` | 改分组和锁定：只改写出来的字段，`null` 是去掉，没写的不动。忽略未知的 id 和没有变化的。这两项只有 `tag` 能改：`update` 里带的不算，保留原来的，所以一台取消分组、另一台同时挪动，两样都算数；`restore` 放回删掉的内容时用它删掉时的那份。旧版本的服务端不认识这个操作，回 `invalid`。 | `tag`，只含有变化的项 |
| `clear` | — | `can_write` 与 `can_clear` | 删除全部笔画。白板为空时忽略。 | `clear` |
| `meta` | `meta` | 规则 `can_edit_meta` | 可修改 `name`、`background`、`layers`、`data`；`data` 按键合并（值为 null 的键删除），其余整体替换。`canvas` 不可修改。`data` 中出现 `protected_data_keys` 的键时整个操作被拒绝。 | `meta`，附带修改后的完整 `meta` |

不合法、被规则拒绝或没有产生改动的操作不会被记录，其回执不含 `op`。

操作整条接受或整条拒绝：`add`、`restore`、`update` 里有一笔不合法，或 `mask`、`tag` 里有一项不合法，就回 `invalid`，其余的也不做（1.3 和更早的服务端悄悄跳过不合法的，其余照收）。坐标、遮罩的绝对值超过 10^15（`models.MAX_COORD`）也算不合法：再大的话，页面分不清相邻的格子，文件也不能准确保存。读取文件时不检查这个上限。一条里不止一笔时，前端收到 `invalid` 后把它拆成一笔一条再发（`net.js` 的 `_sendApart`），合法的照样送到，不合法的那一笔单独被拒，从这台设备上去掉。

一条操作里有多少笔、多少个编号，服务端全部处理，只受单条消息 8 MB 的限制。前端每条最多发 1000 笔或 2000 个编号、约 4 MB（`ops.js` 的 `splitOp`），一步动得更多时（清空后撤销、挪一大片、粘贴、删除）按顺序分成几条，撤销仍是一步。1.3 和更早的服务端一条只取前 2000 笔、前 5000 个编号，分批之后也收得全。

```jsonc
{"op":"add","strokes":[{"id":"c3f1-17","tool":"pen","color":"#1b1b1f","w":3,
                        "p":[120.5,40.25,0.03, 121.0,41.0,0.04],"dev":"ipad"}]}
{"op":"restore","strokes":[{"id":"c3f1-17","tool":"pen","color":"#1b1b1f","w":3,
                            "p":[...],"n":42,"dev":"ipad"}]}
{"op":"remove","ids":["c3f1-17"]}
{"op":"mask","masks":[{"id":"c3f1-17","m":[[5,120,40,180,40]]}]}
{"op":"tag","tags":[{"id":"c3f1-17","grp":"k2v9x0q4m1zt","lock":null}]}
{"op":"clear"}
{"op":"meta","meta":{"background":{"pattern":"grid"},"name":"线性代数","data":{"done":true}}}
```

笔画字段与限制见 [format.zh-CN.md](format.zh-CN.md#笔画字段)，遮罩格式见 [format.zh-CN.md](format.zh-CN.md#遮罩m)。

### 操作规则

- **层叠顺序。** 服务端按递增顺序分配 `n`，客户端按 `n` 升序绘制。`restore` 保留原来的 `n`，因此撤销擦除后层叠关系与擦除前相同。
- **撤销。** 撤销和重做在客户端完成。客户端立即在本地应用改动，再发送等价的 `remove`、`restore`、`mask` 或 `tag`，因此断网时也可以撤销。撤销 `clear` 时发送 `restore`。
- **形状识别。** 认出来的图形作为普通的 `add` 提交，`id` 与它的实时笔迹相同；各点沿图形的边排列，压感全都一样，取手写那一笔的中位数。手写的那一笔只有在撤销时才会发出：客户端记两步撤销，「画了手写的那一笔」和「把它换成图形」。第一次撤销发送图形的 `remove` 和手写那一笔的 `restore`（新的 `id`，沿用图形的 `n`）；第二次撤销发送 `remove`。由前面的几笔（一条线和它的头）合成的箭头，先发送箭头的 `add`，再发送那几笔的 `remove`：中间断线时多一笔，不会少一笔。这期间别的设备擦掉了那条线，箭头仍然留下，因为它是单独的一笔。第一次撤销去掉箭头，放回被它换掉的那几笔和最后手写的一笔。不需要新的操作，旧版本客户端照常同步。
- **顺序。** 每条连接按 `seq` 递增的顺序收到 `ack` 和 `op`。因此收到别的设备的操作时，本机还没有收到 `ack` 的改动一定排在它之后：客户端应用收到的操作之后，把自己的改动依次再应用一遍（`pad.js` 的 `settle`），各设备最终一致。自己的操作随 `ack` 返回时不再应用：显示的内容里已经有了，`add` 只取其中的层叠序号 `n`。
- **重复。** 同一个 `cid` 只做一次，服务端重启后也不会重复：再到时只回执。这样重发新建不会让期间被删掉的内容回来，重发清空不会清掉别人之后写的，打了又删的字不会多出一份。每块白板最近收下的 5000 个（`storage.MAX_CIDS`）和内容在同一次写盘里存进白板文件（见 [format.zh-CN.md](format.zh-CN.md) 的 `cids`），断电后两样要么都在要么都不在。没有改动的操作也算收下，`invalid`、`denied` 这些被拒绝的不算。另外在内存里总的记最近 20000 个（`APPLIED_HISTORY`），用来答复没载入、已删除的白板上的 `pending`。`covers` 里的 `cid` 也算收下，但只认这个客户端自己编的（以客户端 id 开头），或这条连接在 `pending` 里列过的。例外：没有发过 `pending` 的连接（1.3 和更早的页面）上，同一个 `cid` 在同一条连接上再到时照做，因为它们的第二遍才是按顺序的。
- **旧连接。** 断网时写进旧连接的操作，可能在客户端换了新连接之后才到。`hello`、`open` 的 `pending` 里列了、还没应用过的 `cid`，从那时起只认这条新连接；从别的连接到的回 `"rejected":"stale"`，不做。这条连接断开后，要由再次列出它的连接来发。客户端在正用着的连接上收到 `stale`（例如另一个标签页也列了它）时不丢这一项，重连一次再列出、再发。广播按连接排除发送者，同一台设备的新连接收得到旧连接上做了的改动。
- **不合法数据。** 颜色、笔宽这类不合法的值换成默认值或限制到合法范围内；点、文字、编号不合法时整个操作被拒绝（见 [format.zh-CN.md](format.zh-CN.md#笔画字段)）。`tool` 没有登记、但带着自己的字段的内容照收、照存、照发，一个字段不改（见 [format.zh-CN.md](format.zh-CN.md#不认识的种类)）。一条不合法的消息不会导致连接断开。
- **超长笔画。** 超过 20000 个点的笔画整条丢弃，不做截断。客户端在提交时切分更长的笔画（`stroke.js` 的 `splitLongStroke`，`MAX_STROKE_POINTS` = 20000）：相邻两段共用一个采样点，各端均为圆头，不设置 `cut`，各段在同一个 `add` 中发送，并作为一步撤销。
- **完整遮罩。** `mask` 发送每条笔画当前的完整遮罩，而不是增量。完整遮罩在断线重连后以及任何到达顺序下都是正确的。
- **擦除合并发送。** 擦除拖动过程中，客户端收集操作，每个动画帧发送一次，顺序为 `remove`、`restore`、`mask`。

### 合并文字框

`update` 带的是整个文字框。连着的时候「正在编辑」保证同一个框只有一台在改；断线的设备、还没发现断网的设备不受它约束。所以动到文字框的 `update` 和 `remove` 都带上改之前的整个框：

```jsonc
{"t":"op","cid":"k3m9x0a1b2c4-m1x2y3-9",
 "op":{"op":"update","strokes":[{"id":"t1","tool":"text","x":"买牛奶和鸡蛋",...}]},
 "base":{"t1":{"id":"t1","tool":"text","x":"买牛奶",...}}}
```

`base` 只含这一条里有的框。服务端（`inksync/textmerge.py`）拿改之前的（`base`）、白板上现在的和这一条要改成的三份合并，结果都在原来那个框里：

| 项 | 规则 |
| --- | --- |
| 文字 | 按字合并。两边改的地方不重叠，都留；同一处都插了字，先到的在前、后到的挨着；两边改得一样、或者一段是另一段的开头，只算一次，留长的。一边删掉的字，另一边没动就删掉 |
| 粗体 | 跟着字走，每个字各自合并 |
| 位置（`x0` 和 `y0` 一起算一项）、宽、高、字号、行距（`lh`）、颜色、是否自动换行 | 每项各自合并；都改了时用后到的 |
| `br` | 和两份中的一份排得一样时沿用，否则不带，由改它的设备量好再发一次 |

| 白板上现在 | `update` | `remove` |
| --- | --- | --- |
| 和 `base` 一样 | 照做 | 删掉 |
| 别人改过 | 合并 | 框留下 |
| 被删了 | 真的改了就留下，还在原来那一层（广播为 `add`）；没改就不管 | 没有改动 |

- 合并的结果和发来的不一样时，`ack` 带 `boxes`：`{"t1":<现在的样子，没有这个框是 null>}`。客户端换成它，后面还没回执的几步在它上面接着算。
- 一次改动可能做成一个 `update` 加一个 `add`，各占一个 `seq`。前一个以 `op` 消息发给包括发送方在内的所有连接，后一个在 `ack` 里。
- `board` 不是连接当前的白板时，`ack` 不带 `boxes`；带了 `base` 的也不带 `op`：别人在那块白板上写了什么不告诉它。
- 一个文字框打字打到 20000 个字为止，只由正在打字的那台设备拦。几台设备写的合起来超过 20000 照样收下、保存、显示；超过 200000（`models.MAX_TEXT_CHARS`）时回 `"rejected":"error"`，内容留在设备上。1.3 及更早的版本读到超过 20000 字的框会怎样，见 [format.zh-CN.md](format.zh-CN.md#版本与读不全的文件)。
- 一条消息里要合并的字太多、改得太不一样时，服务端不逐字比对，两边改过的那一段都留下，先到的在前。比对在事件循环之外做，期间其他消息照常处理；开始比对之后白板上的框又变了就重新合。
- 网页（`textmerge.js`）用同一套算法预先算出结果，收到别人的改动时把没回执的几步合上去。两份实现由 `packages/inksync/tests/fixtures/textmerge.json` 同时检查。
- 没有 `base` 的（1.3 和更早的页面）照以前的规矩：换掉已有的，不认识的编号忽略。1.3 和更早的服务端忽略 `base`、`covers`、`pending`，后送到的整个盖掉先送到的。

## 回执

服务端对每条 `op` 消息向发送方发送且只发送一条 `ack`，`board` 是操作所属的白板。

| 情况 | `ack` |
| --- | --- |
| 已接受 | `{"t":"ack","cid":…,"board":…,"seq":<新的 seq>,"op":<规整后并带 seq 的操作>}` |
| 没有改动 | `{"t":"ack","cid":…,"board":…,"seq":0}`；别人的改动可能还在路上，不能当作都收到了 |
| 这个 `cid` 已经应用过 | 同上 |
| 不合法 | 同上，另加 `"rejected":"invalid"` |
| 规则不允许、连接只读 | 同上，另加 `"rejected":"denied"` |
| 白板只读 | 同上，另加 `"rejected":"locked"` |
| 客户端已经在另一条连接上重发 | 同上，另加 `"rejected":"stale"` |
| 白板已删除，或者 `epoch` 是另一块用过同一个 id、已经删除的白板的 | 同上，另加 `"rejected":"deleted"`；已删除的白板不会因为这个操作被重新载入或写回 |
| 处理时服务端出错 | 同上，另加 `"rejected":"error"` |

收到 `ack` 后，客户端将 `cid` 从待发队列中移除，并应用返回的 `op`（`net.js` 的 `_ack`），使发送方的白板与服务端规整后的结果一致。

带 `rejected` 的回执：客户端触发 `rejected` 事件并交出这个操作。书写类操作因为 `locked`、`error`，或者在不是当前白板的板上因为 `denied` 被拒绝时，留在待发队列里（事件的 `held` 为真），每次收到快照、或白板解除只读后再发一次；因为 `deleted` 被拒绝的 `add`、`restore`、`update` 也留着，再收到同一块白板的快照时重试。`clear` 不留：晚到的清空会清掉别人后来写的，在不是当前白板的板上总是被拒绝，白板应用会说明那块白板没有清空。其他被拒绝的操作移除，然后重新取当前白板的完整内容，使本地显示与服务端一致。重复的操作不算被拒绝：重连之后重发是正常的。

> **警告**
> 客户端自己发出的 `mask` 操作随 `ack` 返回时，客户端不应用它（`pad.js` 的 `applyOp`，`context.mine`）。发送之后本地遮罩可能已经增加；应用较早的完整遮罩会撤销较新的擦除。因此服务端上限 `MAX_MASK_SEGMENTS`（1024）必须能容纳客户端可能产生的任何遮罩（`MASK_LIMIT` = 400）；`tests/test_models.py` 检查这一条件。

## 序号、纪元与重连

每个被接受的操作获得所属白板的下一个 `seq`，服务端保留每块白板最近 4000 条操作（`inksync.hub.OPS_HISTORY`）用于补发。

客户端记录收到的最后一个 `seq` 和 `epoch`，并在 `hello` 或 `open` 中以 `since` 和 `epoch` 发送。

| 条件 | 应答 |
| --- | --- |
| 打开的白板与请求中的 `board` 相同，`epoch` 一致，`since` 为不小于 0 的整数，并且历史记录包含 `since` 之后的全部操作 | `sync`，包含缺失的操作（没有缺失时为空） |
| 其他任何情况：白板不同、`epoch` 不同、缺少 `since`，或历史记录已不包含 `since` 之后的全部操作 | `init`，包含整块白板 |

服务进程每次把白板载入内存时生成新的 `epoch`，形式为 `<随机>.<签发时刻>.<白板的标记>-<签名>`：标记由白板的 id 和新建的时刻算出，签名由这个空间的密钥（存在 `space.json` 的 `epoch_key`）和白板 id 算出，只有服务端能发出、能核对。除了比较标记是否相同（`net.js` 的 `sameBoard`），客户端把它当作不透明的字符串；没有标记的（旧版本发出的）当作同一块。内容整块挪过的白板，签名之前还有第四段 `.<版面>`，见[整块挪动](#整块挪动)。服务端重启后 `seq` 从 0 开始；如果没有 `epoch`，持有较大旧 `seq` 的客户端会误认为白板没有变化。`epoch` 改变后，客户端会收到完整快照。白板一直没有释放时，打开它的时候 `epoch` 已经用了一天以上就换一个新的，因此迟到笔迹的 30 天期限从最近一次打开算起。

长时间没有连接、也没有未保存改动的白板会从内存中释放（默认 120 秒），只保留 `(epoch, seq)`。再次载入时沿用这对值，因此停在最新 `seq` 的客户端得到空的 `sync`；落后的客户端因操作历史已经释放而得到 `init`。

客户端从 `init`、`sync`、`switch` 的 `seq`，`op` 消息的 `op.seq`，以及 `ack` 的 `seq` 更新最后一个 `seq`。

### 整块挪动

文档板插入或删除一页时，后面的页连同上面的笔迹一起挪动（`Hub.replace_board`），白板换新的 `epoch`，显示它的连接收到 `switch`。断线的设备不知道，它写的坐标还是挪动之前的，所以每次挪动记在元数据的 `moves` 里（见 [format.zh-CN.md](format.zh-CN.md#meta-字段)），`epoch` 带着签发时的版面：

- **服务端**：`op` 带的 `epoch` 是以前的版面时，从那一次起把之后的挪动依次算到操作上，再合并、应用。`add`、`restore`、`update` 的每一笔按自己外框的中心算；`mask` 跟着它的那一笔；只改了字、没有挪动位置的文字框按 `base` 的位置算。`remove`、`clear`、`meta` 不变。
- **客户端**：收到快照时，把没有回执的操作换到新的版面上，`epoch` 也换成新的，马上显示在原来那一页上（`net.js` 的 `_carryPending`）。
- 写在已经删除的那一页上的保留，留在接替它的那一页的同一位置；删除的是最后一页时，移到前一页。
- 没有 `epoch`、版面不认识（超过最近 40 次）时，坐标不变。`epoch` 没有第四段的，按还没有挪动过算。旧页面发来的操作只要带着 `epoch`，也由服务端换算。

两份实现（`moves.py`、`web/moves.js`）由 `packages/inksync/tests/fixtures/moves.json` 同时检查。

## 只读白板

文件未能完整读出的白板在发送时带有非 null 的 `locked`，服务端拒绝对它的所有操作。

```jsonc
"locked": {"reason": "partial", "dropped": 3}
```

| `reason` | 附加字段 |
| --- | --- |
| `missing` | `detail` |
| `unreadable` | `detail` |
| `corrupt` | `detail` |
| `partial` | `dropped` |
| `newer` | `version` |

各原因的含义见 [format.zh-CN.md](format.zh-CN.md#版本与读不全的文件)。

- 针对该白板的每个 `op`（包括 `meta`）都会收到带 `"rejected":"locked"` 的 `ack`，白板内容不变。
- 客户端停止接受输入，并对每块白板显示一次提示。
- `rename` 和 `folder` 仍然有效，它们只改写文件中的 `meta`。文件不在（`missing`）时没有效果，移进回收站也一样。
- 文件回来了或者变得可以读取时，服务端几秒内重新读取，向显示这块白板的连接发送 `switch`；内容完整的，接着发送 `locked: null` 的 `locked`。
- `unlock` 作用于连接当前的白板，需经规则 `can_unlock` 许可（白板应用：`manage` 权限）。文件在打开之后有变化时，服务端先重新读取；内容已经完整的，按上一条处理，不再解除只读。否则先将文件复制到 `backups/locked/`（已经有内容相同的副本时不再复制）；复制失败，或内容尚未读出（`missing`、`unreadable`）时，白板保持只读，不发送任何消息。复制成功后，服务端向显示这块白板的所有连接发送 `{"t":"locked","board":…,"locked":null}`。白板 id 和 `epoch` 不变，客户端保留当前视图和撤销记录。到服务端停止、或者文件在别处改过之前，这块白板不再变回只读。

## 错误处理

处理消息时出现意外错误，服务端只记录日志，不断开连接。

如果该消息是 `op`，服务端仍然发送 `ack`。客户端每次重连后都会重发未收到回执的操作；如果服务端因为某个操作出错而断开连接，会导致客户端不断重连和重发。

## 权限与设备角色

权限决定一条连接或一个请求可以执行哪些动作；角色只决定界面布局。

### 请求来源

来自本机的请求拥有全部权限，而 Mac 的浏览器里打开的任何网页都能向 `127.0.0.1` 发请求。为了分清这是白板自己的页面还是其他网站，每个 HTTP 请求和 WebSocket 握手都先检查两项，不符合的返回 403：

| 请求头 | 规则 | 防止的情况 |
| --- | --- | --- |
| `Origin` | 没有这个头时照常处理（不是网页发的）；有这个头时必须与服务端同源，或在允许的名单中；`null` 一律拒绝。 | 其他网页的脚本连接 `/ws`，或向 `/api/…` 发 POST。浏览器在这两种请求中总会带上 `Origin`。 |
| `Host` | 必须是 IP 地址、`localhost`、`*.local`、本机主机名，或在允许的名单中（白板应用为配置文件的 `allowed_hosts`）。 | DNS 重绑定：恶意域名解析到 127.0.0.1 之后，它的页面与服务端同源，只有 `Host` 还是那个域名。 |

### 身份与规则（inksync）

inksync 的每条连接有一个身份（`Principal`：`id`、`local`、`address`、`attrs`），由使用者的 `authenticate(request)` 在连接建立时确定。每次动作时，服务端调用规则（`Policy`）的方法判断是否允许：

| 方法 | 用于 |
| --- | --- |
| `can_open`、`can_create`、`create_limit` | 打开、新建白板（`hello`、`open`，以及不是当前白板的 `op`） |
| `can_deliver_late` | `can_open` 不许可的白板上迟到的笔迹，30 天内打开过的才问（见[操作](#操作)） |
| `can_write` | `add`、`restore`、`remove`、`mask`、`tag`、`live` |
| `can_clear` | `clear` |
| `can_edit_meta`、`protected_data_keys` | `meta` |
| `can_unlock` | `unlock` |

判断结果随快照发给客户端（`caps`），规则的依据变化后服务端发送 `caps` 消息。接口见 [packages/inksync/README.zh-CN.md](../packages/inksync/README.zh-CN.md)。

### 白板应用的权限

白板应用把四项权限映射到上面的规则上（用户空间）：

| 权限 | 界面名称 | 允许的动作 |
| --- | --- | --- |
| `manage` | 「管理白板」 | 打开当前白板以外的白板；扩展消息 `sel`、`newboard`、`delboard`、`duplicate`、`restore`、`purge`、`emptytrash`、`rename`、`folder`、`order`、`newfolder`、`delfolder`、`renamefolder`；`unlock`；`GET /api/info`、`GET /api/boards`、`GET /api/spaces/{应用}/boards`、`GET`/`POST /api/thumb/{board}`、`POST /api/doc`、`/api/doc/stage` 下的各个接口、`POST /api/board/{board}/pages` |
| `settings` | 「设置白板」 | `meta` 操作 |
| `clear` | 「清空白板」 | `clear` 操作 |
| `export` | 「导出白板」 | `GET`/`POST /api/export/{board}`、`GET /api/export/{board}/pages` |

在当前白板上书写（`add`、`restore`、`remove`、`mask`、`live`）不需要权限。文件夹、文档原件信息和回收站标记只能通过扩展消息修改（`protected_data_keys` 包含 `folder`、`doc`、`app`、`trashed`）。

没有 `manage` 时，连接只看得到自己所在的白板：快照和 `boards` 消息中的 `boards` 只包含这一块，`folders` 为空。读取非当前白板的 `GET /api/doc/{board}/{页码}` 同样需要 `manage`。

### 权限的授予

权限根据 TCP 连接确定（`netinfo.is_local_request`），不依据 `role` 或 `?role=`，因为这两项由客户端自行填写。

| 对端 | 权限 |
| --- | --- |
| 本机：回环地址、Mac 的局域网地址，或对端地址等于服务端接收该连接的地址（任意网卡，IPv4 或 IPv6） | 全部四项 |
| 带有 `X-Forwarded-For` 或 `Forwarded` 的请求 | 即使来自回环地址也按其他设备处理：请求经过了代理 |
| 其他设备 | 仅限在 Mac 的「白板设置」中开启的项目；默认没有任何权限 |
| 无法获取地址 | 无 |

- 该设置以 `remote_permissions` 保存在 `config.json` 中。
- 修改设置立即生效：服务端按保存的请求重新计算所有已建立连接的身份，向权限有变化的连接发送 `caps`、`{"t":"perms","perms":[…]}` 和更新后的 `boards` 消息，页面随之显示或隐藏入口。
- 页面载入时也会通过 `<html>` 上的 `data-perms` 获得权限清单。客户端只据此隐藏入口，权限由服务端执行检查。
- 检查更新和选择存储目录使用本机的 pywebview 接口，其他设备无法使用。

### 设备角色

角色（`mac` 或 `ipad`）决定界面布局。

| 步骤 | 规则 |
| --- | --- |
| 1. URL 参数 | `?role=mac` 或 `?role=ipad` 优先级最高。Mac 窗口（pywebview）使用 `?role=mac`。 |
| 2. 触摸检测 | `navigator.maxTouchPoints > 1` 时判定为 `ipad`（iPadOS 的 Safari 默认报告 Mac 的 User-Agent）。 |
| 3. 服务端提示 | 服务端在页面中写入 `data-role`：User-Agent 含有 `iPad`、`iPhone` 或 `iPod` 时为 `ipad`，否则为 `mac`。 |

## HTTP 接口

| 方法 | 路径 | 权限 | 用途 |
| --- | --- | --- | --- |
| GET | `/` | — | 应用页面，带 `data-role`、`data-perms` 和 `data-build` |
| GET | `/ws` | — | WebSocket |
| GET | `/static/...` | — | 白板应用的前端文件，`Cache-Control: no-cache` |
| GET | `/inksync/...` | — | 手写板的前端文件（inksync 的 `serve_sdk`），入口 `/inksync/inkpad.js`；`/inksync/version.js` 由服务端生成，写入构建号。`Cache-Control: no-cache` |
| GET | `/profile.mobileconfig?host=<主机名>` | — | iPad 配置描述文件（Web Clip） |
| GET | `/icon.png` | — | 180 px 的应用图标 |
| GET | `/api/qr?text=<文字>` | — | `text` 的二维码（SVG），用于 Mac 上的连接弹窗 |
| GET | `/ipad?host=<主机名>` | — | iPad 外壳安装页，见 [ipad-shell.md](ipad-shell.md) |
| GET | `/ipad/version` | — | 本机附带的 iPad 外壳版本 |
| GET | `/ipad/Whiteboard.ipa` | — | iPad 外壳安装包；未附带时返回 404 |
| GET | `/api/info` | `manage` | `build`、`hostname`、`port`、`urls`、`data_dir`、`current`、`clients`（`id`、`role`（设备类型）、`since`） |
| GET | `/api/boards` | `manage` | `boards`（包括回收站中的白板）、`folders`、`current` |
| GET | `/api/thumb/{board}` | `manage` | 缩略图 PNG。未上传缩略图时：文档板返回原件首页，其他白板返回空白 PNG。 |
| POST | `/api/thumb/{board}` | `manage` | 上传缩略图。请求体为 PNG，最大 512 KB。 |
| POST | `/api/debug` | — | 客户端诊断信息，写入服务端日志。请求体为 JSON 对象；记录前 20 个键，最多 1000 个字符。 |
| POST | `/api/recording` | — | 将输入录制保存到 `recordings/`。请求体为带 `events` 数组的 JSON 对象，最大 32 MB。保留最新的 50 个文件，总共不超过 256 MB。见 [recording.md](recording.md)。 |
| POST | `/api/doc?name=<文件名>&folder=<文件夹>` | `manage` | 由 PDF 或图片新建文档板。请求体为文件本身，最大 256 MB。 |
| POST | `/api/doc/stage?name=<文件名>` | `manage` | 暂存一份 PDF 给导入对话框选页，不建白板。请求体为文件本身，最大 256 MB。 |
| GET | `/api/doc/stage/{stage}/{页码}?w=<宽度>` | `manage` | 暂存 PDF 某一页的缩略图 |
| POST | `/api/doc/stage/{stage}` | `manage` | 用暂存 PDF 中选的页新建文档板 |
| DELETE | `/api/doc/stage/{stage}` | `manage` | 丢掉暂存的 PDF（取消导入） |
| POST | `/api/board/{board}/pages` | `manage` | 在文档板上插入或删除空白页 |
| GET | `/api/doc/{board}/{页码}?w=<宽度>` | 当前白板不需要，其他白板需要 `manage` | 渲染后的页面图像 |
| GET | `/api/doc/{board}/original` | 当前白板不需要，其他白板需要 `manage` | PDF 或图片的原件，内容不变，类型为 `application/octet-stream` |
| POST | `/api/pictures?client=<客户端编号>&src=<名字>` | 连着的设备 | 上传贴在白板上的图片。请求体为图片文件，最大 64 MB |
| GET | `/api/pictures/{src}?w=<长边>` | — | 图片给屏幕用的缩小版；名字就是钥匙，见下 |
| GET | `/api/apps` | — | `apps`（已安装的应用名称）、`ipad_home` |
| GET | `/api/spaces/{应用}/boards?offset=&limit=` | `manage` | 某个应用空间里的白板：`boards`（元数据，按 `updated` 从新到旧）、`total`。`limit` 为 1～500，默认 100。应用不存在时返回 `404`。 |
| GET | `/apps/{应用}/{路径}` | — | 已安装应用的静态文件；目录返回其中的 `index.html`。见 [embed.zh-CN.md](embed.zh-CN.md)。 |
| GET | `/sdk/inkpad.js` | — | 1.0.1 的地址，跳转到 `/inksync/inkpad.js`。 |
| GET | `/api/export/{board}` | `export` | 笔迹合并到原件之后的文档板。带 `?format=` 时为分页导出，见[分页导出](#分页导出) |
| POST | `/api/export/{board}` | `export` | 任意白板的分页导出：选中的页导出为 PDF、PNG 压缩包或单张 PNG；整块白板导出为一页；或白板文件本身（`.wbz`）。见[分页导出](#分页导出)。 |
| GET | `/api/export/{board}/pages?paper=<纸张>` | `export` | 白板的自动页框和整块导出的那一页，供导出预览 |
| GET | `/sketch` | — | 速写页面，见 [sketch.zh-CN.md](sketch.zh-CN.md)。 |
| POST | `/api/sketch` | `manage` | 开始或继续速写：没有速写板 `sketch` 时新建一块空白的临时白板，跟随的连接切过去。响应为 `{"board": <meta>, "id": "sketch"}`。 |
| DELETE | `/api/sketch` | `manage` | 结束速写：丢弃速写板，还在上面的跟随连接回到当前白板，其他连接收到 `deleted`。响应为 `{"ended": <布尔值>}`。 |
| POST | `/api/feedback?client=<客户端编号>` | 连着的设备 | 提交一份反馈，见[反馈](#反馈) |
| GET | `/api/feedback` | 这台 Mac | 还没送到的反馈 |
| GET | `/api/feedback/{id}?client=<客户端编号>` | 连着的设备 | 一份反馈的状态 |
| GET | `/api/feedback/log?client=<客户端编号>` | 连着的设备 | 最近 30 分钟的 Mac 日志，纯文本 |
| POST | `/api/feedback/screen` | 这台 Mac | Mac 窗口的截图 |
| POST | `/api/feedback/login` | 这台 Mac | 发起 GitHub 登录 |

缺少权限时返回 `403`。「这台 Mac」指没有哪项权限能放开给别的设备。「连着的设备」指 `client` 是一条现在开着的 WebSocket 连接的客户端编号，并且来自同一个地址；这台 Mac 自己的请求总是可以。

### 接口细节

| 接口 | 细节 |
| --- | --- |
| `GET /api/qr` | `Content-Type: image/svg+xml`。纠错级别 M，四周空白 2 个模块，深色模块 `#1C1C1E`，背景透明。`<svg>` 只有 `viewBox`，没有 `width` 和 `height`，大小由 CSS 决定。`text` 缺少、为空、超过 1024 个字符或放不进二维码时返回 `400`。由 segno 生成。 |
| `POST /api/thumb/{board}` | 白板不存在时返回 `404`；请求体不是 PNG 时返回 `400`。 |
| `POST /api/doc` | 文件名也可以通过 `X-Filename` 请求头发送。`folder` 可省略，仅在该文件夹存在时生效。请求体按 64 KB 分块读取直到结束（`StreamReader.read(n)` 最多返回 `n` 字节）。超过上限返回 `413`，文件类型不支持或无法读取返回 `400`。响应为 `{"board": <meta>}`。随后服务端向所有跟随的连接发送 `switch`。 |
| `POST /api/doc/stage` | 请求体和错误与 `POST /api/doc` 相同。响应为 `{"stage", "name", "type", "total", "pages"}`：`total` 是 PDF 的总页数，`pages` 是前 5000 页每页的 `[宽, 高]`。暂存的文件放在 `docs/staging/`，一小时没有建板就删掉，服务端启动时清空。 |
| `POST /api/doc/stage/{stage}` | 请求体为 `{"pages": [原件页码，从 0 起], "blanks": 布尔值, "folder": "…"}`。`blanks` 为 true 时每个选中的页后面跟一页同样大的空白页。白板最多 400 页。暂存不存在或已过期、页码不对时返回 `400`。响应为 `{"board": <meta>}`，随后服务端向所有跟随的连接发送 `switch`。 |
| `POST /api/board/{board}/pages` | 请求体为 `{"action": "insert-after" \| "insert-before" \| "delete", "page": <白板上的页码>}`。空白页和插入位置旁边那一页一样大；`delete` 只删空白页，连同上面的笔迹。后面的笔画移动一页高度加页间距。白板的元数据和笔画整体替换并换一个新的 `epoch`，这块白板上的每个连接都收到 `reply` 为 `switch` 的 `open`，并清空撤销记录。动作或页码不对、已到 400 页、不是文档板时返回 `400`。响应为 `{"board": <meta>}`。 |
| `GET /api/doc/{board}/{页码}` | `w` 默认为 1200，限制在 160～2600 之间。PDF 页面和不透明图片返回 JPEG（质量 82），带透明度的图片返回 PNG。`v` 是画法的版本（`whiteboard/models.py` 的 `DOC_RENDER`），服务端不看。`ETag` 为 `"<board>-<页码>-<宽度>-<版本>"`，`If-None-Match` 匹配时返回 `304`。`Cache-Control: private, max-age=31536000, immutable`，因为原件不会改变，画法变了地址也变。白板不是文档板、原件丢失或页码超出范围时返回 `404`。 |
| `GET /api/export/{board}` | 不带 `format` 时仅限文档板（否则返回 `404`）。`Content-Type: application/octet-stream`，`Content-Disposition: attachment; filename*=UTF-8''<文件名>`，`Cache-Control: no-store`。文件名为 `<原文件名>-批注<扩展名>`。 |
| `POST /api/pictures` | 请求体是图片文件。`src` 可省略，是页面算好的名字，和收到的内容对不上时返回 `400`（没有传完整）。用不了的图片（格式不支持、损坏、超过 1.2 亿像素）返回 `422`，正文是能给用户看的原因；超过 64 MB 返回 `413`。存不下、或者收下以后磁盘剩余不到 200 MB 返回 `507`。传到一半停了 60 秒返回 `408`，应用忙不过来、正要退出时返回 `503`。轮到了才读请求体：同一台设备一次一张，一共两张。响应为 `{"src", "width", "height"}`，宽高以它为准。随后服务端向看着这张图的连接发送 `picture`。 |
| `GET /api/pictures/{src}` | `w` 是长边的像素数，默认 4096，限制在 64～4096 之间；比原图大时按原图的大小。比 4:3 更长的图，总像素和长边为 `w` 的 4:3 图一样多，长边最多 16384 像素，长截图上的字才看得清。已经转正，动图是第一帧。有透明部分的返回 PNG，其他返回 PNG 或 JPEG。`Cache-Control: private, max-age=31536000, immutable`。文件不在时返回 `404`，读不出来时返回 `422`，都不缓存。不另外查权限：`src` 是内容的摘要，猜不出来，只跟着白板内容、导出的白板文件和 `picture` 消息发给看得到那块白板的设备，日志里只留前 8 位。 |
| `POST /api/recording` | 保存为 `recordings/<YYYYmmdd-HHMMSS>[-<名称>].json`；`name` 只保留字母、数字、`-` 和 `_`，最长 40 个字符。响应为 `{"ok": true, "path": ..., "events": <条数>}`。 |

- 图片：页面先把图片放到白板上（`add` 操作）、再传文件，两样都先记在本机，断线、关掉页面都不丢，重新连上后补传。页面量不准大小的相反，先传：HEIC，和方向写在 XMP 里、写在 PNG 或 WebP 里的（浏览器认的不一样），用响应里的 `src`、`width`、`height`。上传时只有 `422` 和 `413` 表示这张图不收，其他失败都隔一会儿再传；重复上传没有影响。响应里的宽高和放上去时用的不一样时，页面用 `update` 改成响应里的。
- 页面图片层的 `src` 带 `{w}`，前端只按 640、1024、1600、2400 这几个宽度请求（见 [format.zh-CN.md](format.zh-CN.md#meta-字段)），浏览器缓存因此可以长期有效。
- 发给页面的消息（`board`、`meta` 操作）里，PDF 文档板的页图地址由服务端加上 `&v=<版本>`：应用更新后画法变了，每台设备都会取新图。白板文件、`boards` 列表和 HTTP 接口的回复里没有这个版本；客户端发来的 `layers` 里带着的，服务端去掉。1.0.x 页面自己拼地址，没有 `v`。
- 每份原件同一时间最多渲染 2 页（`RENDER_LIMIT`），全部原件合计最多 4 页（`RENDER_TOTAL`，均在 `whiteboard/routes/docs.py`）。
- pdfium 只在子进程中运行（`whiteboard/docworker.py`），由 `whiteboard/docproc.py` 启动和监管，因此损坏的 PDF 不会使应用退出。pdfium 不是线程安全的：每个子进程只有一个线程调用它，一次处理一项。平时只有一个子进程；它连续忙超过 1 秒且还有调用在等待时再开，最多 3 个。同一页的调用依次执行，同一份原件最多占用 2 个子进程。空闲 10 分钟的子进程自行退出。空闲时退出或被系统结束的子进程由新的代替，等待它的调用照常完成。
- 单步时限为 90 秒（导出为 300 秒，测量字号为 10 秒），每一页重新计时；子进程的内存上限为物理内存的一半，不低于 1.5 GB、不高于 3 GB。超过任一限制时结束子进程。日志记录文件、页码和原因。
  - 崩溃：立即换一个子进程重试一次；失败两次后，在应用重新启动或文件改变之前不再尝试。
  - 内存超限：失败两次后，同一页同样清晰或更清晰的图不再尝试，较低的清晰度不受影响。
  - 显示页面时超时：该页隔 1 分钟再尝试，再次超时依次隔 4 分钟、16 分钟，最长 1 小时；渲染成功后重新计算。同一份原件有 3 页超时后，5 分钟内显示页面的时限缩短为 15 秒，任一页渲染成功即恢复。导出和测量字号超时不计入，也不受缩短的时限影响。
  - 失败时 `GET /api/doc/{board}/{页码}` 返回 `404`，导入和导出返回 `400`，正文说明是第几页：崩溃为 `PDF 第 N 页读不出来，可能已损坏`，超时为 `PDF 第 N 页太复杂，没有在时限内画完，可以过一会儿再试`，导出 PNG 时内存超限为 `PDF 第 N 页要用的内存太多，可以换低一些的清晰度再试`。
- 页面使用带 `download` 属性的 `<a>` 链接触发下载，不给 `location.href` 赋值。在 iPad 外壳（WKWebView）中，给 `location.href` 赋值会离开当前页面并关闭 WebSocket，见 [ipad-shell.md](ipad-shell.md)。

### 配对与同步

配对的 iPad 有自己的白板库，经下面的接口与 Mac 的白板库同步。合并由 iPad 完成（`kernel/src/peer.rs`），Mac 只交出已经存进文件的内容，并把收到的一批改动整批存下。

配对使用一次性的码：Mac 的面板显示二维码和 6 位数字，iPad 送回其中之一，换得一个密钥。码在 5 分钟后、使用一次后、面板关闭后或 6 位数字连续输错 5 次后作废。Mac 只保存密钥的摘要。之后每个请求带 `Authorization: Whiteboard <设备编号>.<密钥>`；配对过的设备不受[权限](#白板应用的权限)限制，配对移除后得到 `401`，内容是 `{"library": 白板库的编号}`：和配对时的编号相同，才是配对移除了。

| 方法 | 路径 | 权限 | 用途 |
| --- | --- | --- | --- |
| POST | `/api/pair/ask` | — | 请 Mac 显示配对面板，每分钟最多一次。响应为 `name`、`library`、`protocol`、`version`、`shown` |
| POST | `/api/pair` | — | 用码换密钥。请求体为 `code`、`device`、`name`、`protocol`，响应中有 `key`。码不对或已作废时返回 `403`，`reason` 为 `wrong` 或 `over`；协议版本不同返回 `409` |
| POST | `/api/pair/leave` | 配对的设备 | 解除自己的配对 |
| POST | `/api/pair/code` | 这台 Mac | 生成一个新的码 |
| DELETE | `/api/pair/code/{码的编号}` | 这台 Mac | 作废 |
| GET | `/api/pair/devices` | 这台 Mac | 配对过的设备：`id`、`name`、`synced` |
| POST、DELETE | `/api/pair/devices/{设备}` | 这台 Mac | 改名；移除 |
| GET | `/api/sync` | 配对的设备 | `library`（白板库的编号）、`protocol`、`boards`（白板编号到文件的标识）、`purged`（彻底删除过的白板） |
| GET | `/api/sync/{board}` | 配对的设备 | 第一行为 JSON（`stamp`、`marks`、`cids`），其后为白板文件 |
| POST | `/api/sync/{board}` | 配对的设备 | 做一批改动：`cid`、`base`、`pages`、`remove`、`put`、`meta`、`cids`，或者 `delete` |
| PUT | `/api/sync/{board}` | 配对的设备 | 送来一整块 Mac 上没有的白板 |
| GET、PUT | `/api/sync/file/{名字}` | 配对的设备 | 原件（`doc-<白板编号>`）和图片（图片的名字） |

- `base` 是 iPad 看过的那份文件。文件之后变过时返回 `409`，iPad 从头再来。
- 一批要么全部做成，要么一样都不做。批号和内容记在同一个文件里，没有收到回答的 iPad 由此判断做过没有。
- 缺少图片或原件时返回 `424` 和 `missing`，iPad 先送文件再重发。两边都没有的文件列在 `?without=` 中，缺少它们也接收。
- 白板在 Mac 上没有读全时返回 `423`，存不下时返回 `507`。
- 跟随的 `hello` 带 `lead: true` 时，`board` 成为当前白板：设备离开自己的白板库、连到 Mac 时，Mac 显示它正在看的那一块。

### 反馈

实现在 `whiteboard/routes/feedback.py`、`whiteboard/feedback.py`（存放和重试）和 `whiteboard/ghsend.py`（用 Mac 上已登录的 `gh` 发送）。

- `POST /api/feedback`：请求体是 `multipart/form-data`，`meta`（JSON）和可省略的 `screen`（PNG，最大 20 MB）。`meta` 里有 `id`（8～64 个字母、数字和 `-`，页面给每份反馈生成一次）、`text`（最多 20000 个字符）、`log`（`false` 是不附日志）、`device`（`model`、`os`、`shell`，都是可省略的字符串）；离线时写的另带 `submitted_at` 和 `sent_at`（设备自己的钟的毫秒数，要一起给）。日志是提交之前 30 分钟的。存进磁盘后返回 `{"id", "state"}`。同一个 `id` 再交一次什么也不变，返回现在的状态。出错：`400`、`413`；没有存下时返回 `{"error": …}`，状态码 `507`（`full`）、`500`（`unwritable`）或 `429`（`too-many`）。
- `state` 是 `sending`、`network`（等网络或 GitHub）、`login`（等登录 GitHub）或 `sent`。
- `GET /api/feedback` 返回 `{"items": [{"id", "state", "title", "source", "submitted_at"}]}`，先提交的在前。`title` 是第一行字，`source` 是 `mac`、`ipad` 或 `browser`。
- `GET /api/feedback/{id}` 返回 `{"id", "state"}`；不认识的编号返回 `404`。
- `GET /api/feedback/log` 还收 `model`、`os`、`shell`。文字开头是版本、设备和白板概况，空一行之后是日志。
- `POST /api/feedback/screen` 返回 PNG；没有窗口可截时返回 `204`。
- `POST /api/feedback/login` 返回 `{"code", "url"}`：一次性验证码和输入它的网页。登录还在等的时候返回同一个验证码。开始不了时返回 `503` 和 `{"error": "no-gh"}` 或 `{"error": "network"}`。

### 分页导出

`POST /api/export/{board}` 导出任意白板中选中的页。页由页框确定：页框是白板坐标中的矩形，每个页框印在一张纸上。实现在 `whiteboard/export.py`，自动页框由 `whiteboard/pagination.py` 生成。

请求体（JSON）：

| 键 | 取值 | 默认值 |
| --- | --- | --- |
| `format` | `pdf`；`zip`（每页一张 PNG）；`png`（只能选一页）；`wbz`（白板文件本身，见[白板文件](#白板文件)；其余的键不看） | 必填 |
| `frames` | `"auto"`；`"whole"`（一页框住全部笔迹，见[整块导出](#整块导出)）；或 1～400 个页框 `{x, y, w, h, paper?, margin?}` 的列表。`paper` 为纸张名称或以 pt 为单位的 `[宽, 高]`；省略时使用请求的纸张，横竖跟随页框的形状。`margin` 为 0～144 pt。文档板只接受 `"auto"`。 | `"auto"` |
| `select` | 页的序号，从 0 开始。重复的序号会去掉，按页序导出。 | 全部页 |
| `dpi` | PNG 的分辨率，36～600。超过 4000 万像素的页按较低的分辨率渲染。 | 144；图片原件保持原分辨率 |
| `paper` | `a4`、`letter`、`content`（每页的纸就是页框加四周留白，缩放为 1），或以 pt 为单位的 `[宽, 高]`（72～14400） | `a4` |
| `background` | 是否绘制纸张颜色和背景纹理（方格、横线或点） | `true` |

示例：

```json
{"format": "pdf", "select": [1, 3]}
{"format": "zip", "frames": [{"x": -300, "y": -200, "w": 770, "h": 523}], "dpi": 300}
{"format": "png", "frames": "whole", "dpi": 144}
{"format": "wbz"}
```

`GET /api/export/{board}?format=pdf&select=1,3&dpi=144&paper=a4&background=0` 以查询参数接受相同的选项，可直接用作下载链接。其中 `frames` 只能是 `auto` 或 `whole`（`&frames=whole`）；`?format=wbz` 下载白板文件。

响应：`Content-Type` 为 `application/pdf`、`application/zip`、`image/png` 或 `application/octet-stream`（`wbz`）；`Content-Disposition: attachment; filename*=UTF-8''<文件名>`；`Cache-Control: no-store`。PNG 和压缩包的响应还带 `X-Export-Dpi`：实际使用的分辨率，取各页中最低的；有页超过像素上限时低于请求的 `dpi`。请求不合法时返回 `400`（正文说明原因），白板不存在或原件丢失时返回 `404`。

| 白板 | 文件名 |
| --- | --- |
| 文档板 | `<原文件名>-批注.pdf`、`.zip`、`-NN.png` |
| 其他白板 | `<白板名称>.pdf`（未命名时为 `whiteboard-<日期>`）、`.zip`、`-NN.png` |
| 白板文件（`wbz`），任何白板 | `<白板名称>.wbz` |

压缩包中的文件名为 `<文件名>-NN.png`，`NN` 是从 1 开始的页码，至少两位，按文件名排序即为页序。只有一页的白板导出单张 PNG 时不带页码。

每页的绘制方式：

| 白板 | 页面 |
| --- | --- |
| 大白板、笔记 | 一张新的纸（请求的纸张）。页框等比缩放到四周留白 36 pt 之后的区域内，水平居中、顶端对齐；页框之外的笔迹不绘制。PDF 中的笔迹为矢量，轮廓与屏幕上相同。 |
| 文档板，PDF 原件 | 原件的页面加上追加的笔迹（`docs.export_pdf`），去掉未选中的页。PNG 为 pdfium 渲染的页面加上笔迹。 |
| 文档板，图片原件 | 与图片同样大小的一页 PDF（1 像素 = 1 pt），嵌入原图（JPEG 不重新编码）和矢量笔迹；或一张 PNG。 |

白板的 1 个单位印为 1 pt，与文档板相同：缩放为 1 的页上，笔迹的大小与 100% 缩放时屏幕上看到的一致。

`GET /api/export/{board}/pages?paper=a4` 返回自动页框：

```json
{"board": "49b773c7c7c2", "kind": "board", "paper": [595.28, 841.89], "margin": 36.0,
 "pages": [{"x": -288.3, "y": -241.7, "w": 769.89, "h": 523.28, "paper": [841.89, 595.28]}],
 "whole": {"x": -282, "y": -236, "w": 758, "h": 512, "paper": [830.0, 584.0], "margin": 36.0}}
```

每页的 `paper` 是带方向的纸张大小；`paper=content` 时顶层的 `paper` 是 `"content"`，每页各有各的大小。文档板的页还带有 `"margin": 0`。`whole` 是 `"frames": "whole"` 导出的那一页（文档板为 `null`）。

自动页框：

| 白板 | 规则 |
| --- | --- |
| 大白板 | 把整块板当成一列从上往下分。每页从上一页下面的下一段墨迹开始，宽度是这一段墨迹的左右范围、两边各加 12 个单位（至少是纸张的内容宽度），高宽比与竖放的纸相同。页在最后 40% 里最靠下的空白段中间结束，没有空白段时在满高处结束。`paper=content` 时每页的 `paper` 是页框加四周留白，缩放为 1（每边最多 14400 pt）。空白板有一页，以原点为中心。 |
| 笔记 | 页宽等于笔记宽度，纸张竖放。每页在纸张长度处结束，或在该页最后四分之一内最靠下的空白行中间结束。最后一页是完整的一张纸。 |
| 文档板 | 原件的每一页为一页，纸张为原页面大小，不留白。 |

#### 整块导出

`"frames": "whole"` 不分页导出整块白板：只有一页，页框是全部笔迹的包围盒（每笔外扩半个笔宽，向外取整到整数单位），纸张是页框加四周各 36 pt 留白，缩放为 1。笔记的页框横向至少是整个笔记宽度。空白板与自动分页相同，是一张纸。文档板返回 `400`。

| 格式 | 结果 |
| --- | --- |
| `pdf` | 这样大小的一页。任一边超过 14400 pt（PDF 阅读器能打开的最大页面）时，整页连同留白等比缩小到 14400 pt。 |
| `png` | 按 `dpi` 渲染这一页的一张图。超过 4000 万像素时降低分辨率，`X-Export-Dpi` 给出实际的分辨率。 |
| `zip` | 只装这一张 PNG 的压缩包。 |

页面很大时背景纹理变疏，保持看得清：纸上方格间距至少 10 pt，PNG 里至少 8 像素，点阵最多 40000 个点。

#### 白板文件

`"format": "wbz"`（或 `GET ?format=wbz`）原样返回白板的 `.wbz` 文件，例如把白板发给开发者。服务端先把这块白板尚未存盘的改动存盘（与自动保存、退出时相同），所以文件就是此刻的白板。读不全而以只读方式打开的白板不会被存盘覆盖，下载到的是磁盘上的原文件。速写板不存盘，没有文件（`404`）。

贴在白板上的图片放在文件的 `pictures` 里，一起带走，见 [format.zh-CN.md](format.zh-CN.md#图片文件)；没有图片的文件和磁盘上的一样。

文档板的文件里不含原件。在别处打开时，只有原件位于文件旁边或上一级的 `docs/` 中、名为 `<原白板 id>.<扩展名>`，才会导入为新白板（见 README「从访达打开文件」）。

## mDNS 与 Bonjour

iPad 通过 `<主机名>.local` 访问 Mac；程序还可以注册两个 DNS-SD 服务。

| 服务 | 用途 | 默认 | 实现 | 命令行参数 |
| --- | --- | --- | --- | --- |
| `.local` 主机名 | Mac 的地址 | 始终存在 | 由 macOS 的 mDNSResponder 发布，程序不参与 | — |
| `_http._tcp`（名称为「Whiteboard」，TXT 为 `path=/`） | 通用服务发现 | macOS 上关闭，其他平台开启 | zeroconf 异步 API（`netinfo.MDNSAdvertiser`） | `--mdns` 强制开启，`--no-mdns` 强制关闭 |
| `_whiteboard._tcp` | iPad 外壳查找 Mac | macOS 上开启，其他平台关闭 | macOS：通过系统 mDNSResponder 调用 `DNSServiceRegister`；其他平台：zeroconf（`netinfo.BonjourService`） | `--no-bonjour` 关闭 |

`_whiteboard._tcp` 的 TXT 记录：

| 键 | 值 |
| --- | --- |
| `host` | `<主机名>.local` |
| `port` | 实际监听的端口 |
| `version` | 程序版本号 |
| `name` | 电脑名称 |
| `source` | 服务名，白板应用为 `whiteboard`。iPad 外壳「来源」为 `@<名字>` 时只连接同名的服务。 |
| `path` | 外壳连上之后打开的页面路径 |
| `library` | 白板库的编号，见[配对与同步](#配对与同步)。Mac 改了主机名之后，配对的 iPad 靠它认出是同一台 |

其他项目用 `inksync.netinfo.advertise(app, port, source, path)` 注册同一种服务。

注册规则：

- 注册在 HTTP 服务就绪之后以后台任务执行，超时为 5 s（`netinfo.REGISTER_TIMEOUT`）。任何失败只记录日志，不影响服务端。
- 必须使用 zeroconf 的异步 API。同步 API 会阻塞 asyncio 事件循环，抛出 `EventLoopBlocked`，并使服务端启动一直等待到超时。
- macOS 上不使用 zeroconf，因为它会在系统的 mDNS 响应程序之外再启动一个响应程序。

## 1.0.x 页面

升级时仍打开着的 1.0.x 页面（`hello` 中没有 `v`）在白板应用 1.1 的用户空间中照常工作，直到页面重新载入。

| 1.0.x 页面发送 | 1.1 的处理 |
| --- | --- |
| 没有 `v` 的 `hello` | 按 `follow: true` 处理，打开当前白板。 |
| 带 `pin` 的 `hello`（1.0.1 的嵌入手写板） | `{"t":"error","reason":"pin"}`：应用白板已改为独立空间，1.0.1 的嵌入接口没有使用者。 |
| 没有 `board` 的 `op` | 按连接当前的白板处理。 |

发给 1.0.x 页面的消息换回 1.0.x 的形式：回收站中的白板不出现在 `boards` 中；快照带 `role`；元数据（包括 `op` 和 `ack` 中的）换回 `kind`、`folder`、`doc`、`underlay` 和字符串形式的 `background`；`ack` 不带 `board` 和 `rejected`；`locked` 换成整块 `switch`；`caps` 和 `deleted` 不发。

1.1 的页面在服务端升级之后收到 `outdated` 事件（前端的构建号与快照中的 `server.build` 不同），白板应用据此在没有进行中的书写时重新载入页面，同一构建号只重新载入一次。这一兼容在 2.1 移除。
