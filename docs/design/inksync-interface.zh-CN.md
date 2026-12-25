# inksync 0.2 接口

本文是 inksync 0.2 对外接口的约定，供使用 inksync 的项目（例如刷题项目 qb）开发时参照。接口已在 inksync 0.2.0 中实现；正式文档是 [packages/inksync/README.zh-CN.md](../../packages/inksync/README.zh-CN.md)，内容与本文第 1 至 7 节相同。变动记录在第 9 节。

设计依据见 [inksync-redesign.zh-CN.md](inksync-redesign.zh-CN.md)。

## 1. 组成

| 部分 | 内容 |
| --- | --- |
| 服务端 | Python 包 `inksync`：保存白板、同步、权限规则、Bonjour 注册。挂载到使用者自己的 aiohttp 应用上。 |
| 前端 | 随 Python 包分发的 ES 模块，由服务端提供，入口 `inkpad.js`，导出 `createInkPad`。 |
| iPad 外壳 | 白板项目的原生应用。按服务名找到使用者的服务端，打开其页面，把 Apple Pencil 采样（约 240 次/秒）交给页面中的手写板。使用者不需要修改外壳。 |

安装：

```bash
pip install "inksync[discovery] @ git+https://github.com/Maimai-l/white-board.git@v1.1.0#subdirectory=packages/inksync"
# 从本地仓库安装
pip install ./packages/inksync
```

需要 Python 3.10 或更高版本、aiohttp 3.9 或更高版本。`[discovery]` 在 macOS 以外的系统上注册 Bonjour 服务时需要。

## 2. 最小服务端

```python
from pathlib import Path
from aiohttp import web
from inksync import DefaultPolicy, FileStorage, Hub, Principal, mount, serve_sdk
from inksync.netinfo import advertise, is_local_request

PORT = 8900
ROOT = Path(__file__).parent


def authenticate(request: web.Request) -> Principal:
    return Principal(
        id=request.cookies.get("qb_user"),  # 使用者自己的身份，可以为 None
        local=is_local_request(request),
        address=request.remote or "",
    )


class QbPolicy(DefaultPolicy):
    def can_open(self, who, board_id, meta):
        return who.local or (who.id is not None and board_id.startswith(f"u{who.id}-"))

    def can_create(self, who, board_id, spec):
        return self.can_open(who, board_id, None)


app = web.Application()
hub = Hub(FileStorage(ROOT / "data" / "ink"), policy=QbPolicy())
mount(app, hub, path="/ws", authenticate=authenticate)
serve_sdk(app, prefix="/inksync/")
app.router.add_static("/static/", ROOT / "static")
advertise(app, port=PORT, source="qb", path="/")  # iPad 外壳中「来源」填 @qb
web.run_app(app, port=PORT)
```

页面：

```html
<div id="pad" style="height: 70vh"></div>
<script type="module">
  import { createInkPad } from "/inksync/inkpad.js";

  const pad = createInkPad(document.getElementById("pad"), {
    board: "u42-9709-s23-12-q3",
    create: {
      name: "9709 s23 P12 Q3",
      canvas: { mode: "fixed", width: 800, height: 1400 },
      background: { pattern: "blank" },
      layers: [{ src: "/static/q/9709-s23-12-q3.png", x: 0, y: 0, width: 800 }],
      data: { paper: "9709_s23_12", question: 3 },
    },
  });
  pad.on("status", (s) => console.log("同步状态", s));
</script>
```

## 3. 服务端接口

### 3.1 导出的名称

```python
from inksync import (
    FileStorage,
    Hub,
    Spaces,  # 存储、单个空间、多个空间
    Policy,
    DefaultPolicy,
    Principal,  # 规则与身份
    mount,
    serve_sdk,
    guard_middleware,  # 挂载同步接口、提供前端文件、检查请求来源
    __version__,
)
from inksync.netinfo import advertise, is_local_request
```

其他模块和名称属于内部实现。

### 3.2 `mount(app, target, path="/ws", authenticate=None, info=None, allowed_origins=(), allowed_hosts=None)`

| 参数 | 说明 |
| --- | --- |
| `target` | 一个 `Hub`（单个空间，空间名为空串），或一个 `Spaces`（多个空间）。 |
| `authenticate` | `request -> Principal`。连接建立时调用一次。默认：`id` 为 None，`local` 按 `is_local_request` 判断。 |
| `info` | `request -> dict`，随快照发给前端（前端的 `info` 属性）。默认为空对象。 |
| `allowed_origins` | 除同源页面之外，还接受哪些网页来源的握手，例如 `["chrome-extension://<插件 id>"]`。可以传入之后还会修改的列表或集合。 |
| `allowed_hosts` | 除 IP 地址、`localhost`、`*.local` 和本机主机名之外，还接受哪些 `Host`，例如 `["qb.example.com"]`；`"*"` 表示不检查。 |

`mount` 负责：启动时开始自动保存；关闭时断开所有连接；清理时等待保存完成。

握手前先检查请求来源（`inksync.guard`），不符合的返回 403：

- `Origin`：有这个头时，必须与本服务同源或列在 `allowed_origins` 中；`null` 一律拒绝。浏览器在 WebSocket 握手中总会带上它，所以浏览器里打开的其他网页连不上。没有这个头的请求（脚本、命令行工具）照常处理。
- `Host`：必须是 IP 地址、`localhost`、`*.local`、本机主机名，或列在 `allowed_hosts` 中。这一项防止 DNS 重绑定：恶意域名解析到本机地址后，它的页面与本服务同源，只有 `Host` 还是那个域名。

服务端其他会修改数据的 HTTP 路由应当做同样的检查：`app = web.Application(middlewares=[guard_middleware()])`，参数与 `mount` 的后两项相同。

### 3.3 `serve_sdk(app, prefix="/inksync/", find=None)`

在 `prefix` 下提供前端文件，入口为 `<prefix>inkpad.js`。所有响应带 `Cache-Control: no-cache`。前端版本与服务端相同。

`find(path)` 可选，每次请求时调用，参数是 `prefix` 后面的路径，返回换用的文件，返回 None 时用自带的。换用另一份前端文件时要同时改 `inksync.server.BUILD`，开着的页面才知道自己过期了。

### 3.4 `FileStorage(root, convert_meta=None, convert_copy=None, lock_wait=5.0)`

| 参数 | 说明 |
| --- | --- |
| `root` | 存储目录。其中 `boards/<id>.wbz` 是白板文件，`index.sqlite` 是索引（可随时重建），`space.json` 是空间级数据（`storage.kv`）。 |
| `convert_meta` | 可选。读到 1.0.x 白板文件时调用，参数是已经换成当前字段的元数据，返回补充之后的元数据。 |
| `convert_copy` | 可选。`(原白板 id, 元数据, save)`。被其他程序改过的那一份另存为新白板、文件写好之后，在工作线程中调用。用来放好使用者自己的文件，再用 `save(元数据)` 写回更新后的元数据，例如图片层地址。`save` 抛出异常时，要删除已经放好的文件。这个函数抛出异常时，新白板保持原来的元数据；若当时是在删除原白板，则不删除。 |
| `lock_wait` | 另一个进程打开着这个目录时等待的秒数，超时后抛出 `inksync.dirlock.StorageBusyError`。 |

`storage.take_copies()` 返回上次调用以来这样另存的白板的元数据。`storage.close()` 释放目录。

### 3.5 `Hub(storage, policy=None, autosave=3.0, idle_unload=120.0)`

一个空间的运行时。所有方法在事件循环线程中调用。

| 方法 | 说明 |
| --- | --- |
| `hub.on(event, callback)` | `"created"`、`"saved"`、`"deleted"`：`callback(board_id, meta)`。`"kept"`：`callback(board_id, meta)`，白板文件被其他程序改过，那一份已另存为这块新白板；在它的 `"created"` 之后触发。`"changed"`：`callback(board_id, meta, op)`，每个被接受的操作一次。`"attached"`：`callback(conn)`，握手完成、连接登记之后，第一份快照发出之前。`"detached"`：`callback(conn)`，连接断开时。回调在事件循环线程中调用，不能阻塞。返回取消订阅的函数。 |
| `hub.board_meta(board_id)` | 元数据，不存在时为 None。 |
| `hub.list_boards(offset=0, limit=100, prefix="", order="updated")` | 元数据列表（取自内存中的索引，不读白板文件）。`order` 为 `updated`、`created`（从新到旧）、`name`（升序），或一个白板 id 的列表（列表中的在前，按列表顺序）。`limit` 为 None 时不限。 |
| `hub.count(prefix="")` | 白板数。 |
| `await hub.strokes(board_id)` | 当前全部笔画的副本，按层叠顺序排列，格式见 5.3 节。白板不存在时为 None。 |
| `await hub.create_board(board_id, spec)` | 由服务端新建白板，`spec` 与前端 `create` 相同。已存在时抛出 `ValueError`。 |
| `await hub.edit_meta(board_id, patch)` | 由服务端修改元数据，规则见 5.2 节；不受 `Policy` 和 `protected_data_keys` 限制。已连接的前端立即收到新的元数据。返回新的元数据；没有改成（不合法、没有变化、白板文件不在）时返回 None。 |
| `await hub.delete_board(board_id)` | 删除白板，返回是否删除。显示它的前端收到 `deleted` 事件；之后针对它的操作被拒绝（`rejected: "deleted"`），白板不会被重新写回。 |
| `await hub.import_file(path)` | 把存储目录之外的 `.wbz` 复制成一块新白板，返回 `(meta, 原元数据, 原 id)`。 |
| `await hub.flush()` | 等待进行中的保存，再保存全部改动。 |
| `hub.create_transient(board_id, spec=None)` | 新建一块临时白板：只在内存中，从不写盘，不进索引（`list_boards`、`count` 中没有），也不会被释放。连接可以像普通白板一样打开和书写；它的快照带 `transient: true`，前端据此不缓存。服务端重启或 `drop_transient` 之后就没有了。id 已存在时抛出 `ValueError`。 |
| `hub.drop_transient(board_id)` | 丢弃临时白板及其内容，之后针对它的操作被拒绝（`deleted`）。显示它的连接不会收到通知，由调用方决定把它们移到哪里；对临时白板调用 `delete_board` 则会向它们发送 `deleted`。返回它是否存在。 |
| `hub.is_transient(board_id)` | 是否是临时白板。 |
| `hub.connections()` | 当前连接的只读列表，每项有 `id`、`principal`、`board`、`readonly`、`device`。 |
| `await hub.refresh()` | 规则的判断依据变化后调用：重新计算每个连接的 `caps` 并通知前端。 |
| `await hub.reauthenticate(authenticate)` | 身份的判断方式变化后调用：按保存的请求重新计算每个连接的身份，返回身份有变化的连接，然后 `refresh()`。 |
| `hub.register(name, handler)` | 注册一种扩展消息，`handler(conn, msg)` 是协程函数；`await conn.send(msg)` 向这条连接发消息。 |

保存在工作线程中进行：事件循环线程只复制内容，编码和写盘不阻塞同步。没有连接、已经保存、超过 `idle_unload` 秒没用的白板从内存中释放，再次打开时重新读入。

### 3.6 `Spaces(factory)`

多个空间时使用。`factory(name) -> Hub | None`：第一次请求某个空间时调用，返回 None 表示空间不存在。`Spaces.get(name)` 返回已创建的 Hub；`await Spaces.close(name)` 关闭一个空间。没有连接超过 10 分钟的空间自动关闭。

### 3.7 `Principal` 与 `Policy`

```python
@dataclass(frozen=True)
class Principal:
    id: str | None
    local: bool
    address: str
    attrs: Mapping[str, Any] = field(default_factory=dict)
```

`Policy` 的方法。`DefaultPolicy` 实现了全部方法，使用者继承并覆盖需要的部分：

| 方法 | `DefaultPolicy` |
| --- | --- |
| `can_open(who, board_id, meta) -> bool` | True |
| `can_create(who, board_id, spec) -> bool` | True |
| `can_deliver_late(who, board_id, meta) -> bool` | False。`can_open` 不许打开这块白板了，但这台设备 30 天内确实打开过（服务端核对过）：断线时写的、还在路上的笔迹还收不收。只管 `add`、`restore`、`update`、`remove`、`mask`，收之前照样再问 `can_write`。 |
| `can_write(who, meta) -> bool` | True |
| `can_clear(who, meta) -> bool` | True |
| `can_edit_meta(who, meta, patch) -> bool` | `who.local` |
| `can_unlock(who, meta) -> bool` | `who.local` |
| `create_limit(who) -> tuple[int, float] \| None` | 本机 None（不限）；其他 `(60, 60.0)`：60 秒内最多新建 60 块。按 `who.id` 计数，为 None 时按 `who.address`。 |
| `validate_data(data) -> dict \| None` | 原样返回。返回 None 表示拒绝。 |
| `protected_data_keys: frozenset[str]` | 空。列出的 `data` 键只能由 `hub.edit_meta` 修改。 |
| `allow_src(src) -> bool` | 以 `/` 开头、不含 `..`、`\`、`//` 开头和 `:` 的路径。 |

`meta` 在新建前为 None。规则在每次动作时调用。

### 3.8 `advertise(app, port, source, path="/", name=None)`

在局域网注册 `_whiteboard._tcp` 服务，TXT 记录带 `source` 和 `path`。iPad 外壳「来源」设为 `@<source>` 后只连接这个服务，并打开 `path`。在 `web.run_app` 之前调用；`port` 为实际监听的端口。注册失败只记录日志。

## 4. 前端接口

### 4.1 `createInkPad(container, options)`

在 `container` 中创建手写板并返回。手写板铺满容器并跟随容器尺寸变化，容器需要有高度。

| 选项 | 类型 | 说明 |
| --- | --- | --- |
| `board` | 字符串 | 必填。`^[A-Za-z0-9_-]{1,64}$`。 |
| `space` | 字符串 | 空间名称，默认空串。 |
| `create` | 对象 | 白板不存在时用于新建：`{name, canvas, background, layers, data}`，格式见 5.1 节。省略时，白板不存在会触发 `error` 事件（`reason: "board"`）。白板已存在时忽略。 |
| `readonly` | 布尔值 | 只读打开。这台设备上以前没送到的书写不动，下次有能写的手写板打开时送达。 |
| `tool` | 对象 | 初始工具：`{tool, color, width, eraserMode}`。`tool` 为 `pen`、`marker`、`highlighter`、`eraser`；`color` 为 `#rrggbb`；`width` 为 0.5 到 96；`eraserMode` 为 `object` 或 `pixel`。 |
| `fingerDraw` | 布尔值 | 手指是否书写，默认 false（只有 Apple Pencil 和鼠标书写，手指平移缩放）。 |
| `transport` | 见 4.4 节 | 默认连接提供页面的服务端的 `/ws`。 |
| `storage` | 字符串 | 本地存储名称前缀，默认 `inksync:<space>`。同一来源下的不同项目应使用不同的前缀。 |
| `report` | 字符串 | 页面报错的上报地址（POST JSON）。默认不上报。 |
| `undoLimit` | 数字 | 撤销步数，默认 200。 |
| `initial` | 对象 | `transport` 为 `"local"` 时的初始内容 `{meta, strokes}`。 |

### 4.2 返回的对象

| 成员 | 说明 |
| --- | --- |
| `open(board, {create, readonly})` | 在同一连接上切换到另一块白板，撤销记录清空。上一块白板尚未送达的书写会继续送达上一块白板。返回 Promise，白板载入后完成；失败时拒绝并触发 `error`。返回之前屏幕上还是原来那块，这期间落的笔算原来那块的，写完再切换；还没切换又调用一次的，前一次以 `superseded` 失败。 |
| `setTool(tool)` | 切换工具，格式同 `tool` 选项；只给出的字段被替换（例如 `setTool({ tool: "eraser" })` 保留颜色和粗细）。 |
| `undo()`、`redo()` | 撤销、重做本设备在当前白板上的修改。 |
| `clear()` | 清空当前白板（可撤销）。 |
| `fit({maxScale})` | `fixed` 画布显示整个画布；其他显示全部笔迹。`maxScale` 可选：放大不超过这个倍数。 |
| `zoom(factor)` | 以中心为基准缩放。 |
| `setMeta(patch)` | 修改 `name`、`background`、`layers`、`data`，规则见 5.2 节；需要 `caps.meta`。 |
| `exportPNG({layers = false, scale = 1, background = true})` | 返回 Promise，结果为 PNG data URL。范围：`fixed` 为整个画布，其他为笔迹外框加边距。`layers` 为 true 时包含图片层。`background` 为 false 时不画纸张颜色和背景纹理（透明背景）。 |
| `snapshot()` | `{meta, strokes}`，当前内容的副本。 |
| `load({meta, strokes})` | 替换内容并清空撤销记录。只用于 `"local"`。 |
| `on(event, listener)` | 订阅事件，返回取消订阅的函数。 |
| `destroy()` | 写入本地缓存、断开连接、移除手写板。 |

只读属性：

| 属性 | 说明 |
| --- | --- |
| `board` | 当前白板的元数据。 |
| `status` | `"online"`、`"syncing"`、`"offline"` 或 `"local"`。 |
| `tool` | 当前工具。 |
| `caps` | `{write, clear, meta, unlock}`，布尔值。 |
| `locked` | null，或白板只读的原因 `{reason, …}`（文件损坏等）。 |
| `shell` | `{active, version, bridge}`：是否在 iPad 外壳中、外壳版本。 |
| `version` | SDK 版本。 |
| `info` | 服务端 `info` 钩子提供的对象。 |

### 4.3 事件

| 事件 | 内容 | 时机 |
| --- | --- | --- |
| `status` | 状态字符串 | 连接状态变化。 |
| `history` | `{undo, redo}` | 撤销、重做变为可用或不可用。 |
| `meta` | 元数据 | 白板载入，或元数据变化（本机或其他设备）。 |
| `change` | `{board}` | 当前白板的笔迹变化（本机或其他设备）。 |
| `op` | `{board, op}` | 本机发出一个操作。一步动了很多笔时分成几个。 |
| `rebased` | `{id, from, to}` | 这台改过、还没回执的文字框，别的设备把它从 `from` 改成了 `to`；正开着的编辑器据此改自己的撤销记录。 |
| `merged` | `{ids}` | 这些文字框换成了和别人的改动合并后的样子。大小和换行的位置要重新量。 |
| `leave` | `{board}` | 马上要换到另一块白板。这时做的改动还算 `board` 的。别的设备换了白板而本机的笔还按着时，等这一笔写完才换。 |
| `strokestart`、`strokeend` | 笔画 | 本机一笔开始、结束。 |
| `locked` | `{board, locked, unlock}` | 白板进入或解除只读。`caps.unlock` 为 true 时，调用 `unlock()` 请求服务端允许编辑。 |
| `caps` | `caps` | 权限变化。 |
| `deleted` | `{board}` | 当前白板被删除。 |
| `error` | `{reason, detail}` | 服务端拒绝：`board`（不存在且没有 `create`）、`create`（`create` 不合法）、`denied`（规则拒绝）、`rate`（新建过于频繁）、`space`、`version`。 |
| `rejected` | `{board, op, reason, held, again}` | 本机的操作被服务端拒绝（`denied`、`locked`、`deleted`、`invalid`、`error`）。`held` 为真时内容还留在待发队列里，之后会再发（`deleted` 的等同一块白板又打开时再发）；`again` 为真时这个操作以前已经被拒绝过。`held` 为假时手写板重新载入服务端的内容。 |
| `interrupted` | `{count}` | 笔画连续被系统打断。 |
| `outdated` | `{sdk, server}` | 服务端已升级，页面仍在使用旧的前端文件。宿主决定何时重新载入页面。 |
| `shell` | `shell` 属性 | 外壳握手完成。 |
| `message` | 消息对象 | 服务端发来的扩展消息。 |

### 4.4 `transport`

| 取值 | 行为 |
| --- | --- |
| 省略 | WebSocket 连接提供页面的服务端的 `/ws`。 |
| `{url}` | WebSocket 连接指定地址，例如 `ws://mac.local:8900/ws`。 |
| `"local"` | 不连接服务器，`status` 为 `"local"`。内容依次取自 `initial`、本地缓存、空白板；宿主通过 `op` 事件或 `snapshot()` 保存。 |

### 4.5 页面行为

- 一个页面可以有多块手写板，每块只接收起点位于自身区域内的笔画，外壳的采样也是如此。
- 手写板只在自身区域内拦截触摸手势；页面其他位置的输入框、按钮和滚动照常工作。外壳关闭了系统的手写文字输入，页面输入框用键盘输入。
- 离线时的书写写一笔存一笔，保存在 IndexedDB，刷新、崩溃都不丢，重连后送达。每个存储前缀一个库，最多缓存 200 块白板的内容，超出时删除最久未用的；有未送达书写的白板不删除。视图位置（缩放和平移）存在 `localStorage` 的 `<storage>views` 中，同样最多 200 块。
- SDK 在页面上只安装一个全局对象 `window.whiteboardShell`（外壳调用它）。

## 5. 数据格式

### 5.1 元数据

```jsonc
{
  "id": "u42-9709-s23-12-q3",
  "name": "9709 s23 P12 Q3",
  "created": 1790000000.0,                // 秒，服务端维护
  "updated": 1790000100.0,                // 秒，服务端维护
  "canvas": {"mode": "fixed", "width": 800, "height": 1400},
  "background": {"pattern": "blank", "paper": "#ffffff"},
  "layers": [{"src": "/static/q/9709-s23-12-q3.png", "x": 0, "y": 0, "width": 800}],
  "data": {"paper": "9709_s23_12", "question": 3}
}
```

| 字段 | 规则 |
| --- | --- |
| `name` | 最长 64 个字符。 |
| `canvas` | `{"mode":"infinite"}`（默认）；`{"mode":"column","width":W}`：宽度固定，向下无限；`{"mode":"fixed","width":W,"height":H}`：宽高固定。W、H 为 1 到 10000000。可书写范围为 `0 ≤ x ≤ W`，以及 `0 ≤ y`（`column`）或 `0 ≤ y ≤ H`（`fixed`）。新建后不可修改。 |
| `background` | `pattern`：`blank`、`grid`、`lines`、`dots`，默认 `grid`；`paper`：纸张颜色 `#rrggbb`。 |
| `layers` | 最多 1000 项，按顺序绘制。每项 `{src, x, y, width, height?, z?, sheet?}`。坐标为白板坐标（缩放为 1 时 1 单位 = 1 CSS 像素）。`height` 省略时按图片比例。`z`：`below`（默认，笔迹下方）或 `above`（笔迹上方）。`sheet: true`：画成带阴影的一张纸，此时不画背景图案。`src` 须通过 `Policy.allow_src`，可以包含 `{w}`：前端替换为 640、1024、1600、2400 之一（按显示所需的像素宽度），服务端可按档位缓存图片。 |
| `data` | JSON 对象，序列化后不超过 16 KB，经 `Policy.validate_data` 校验。服务端不解释其内容。 |

### 5.2 修改元数据

- 可修改：`name`、`background`、`layers`、`data`。不可修改：`id`、`created`、`updated`、`canvas`。
- `data` 按键合并：出现的键被替换，值为 null 的键被删除，未出现的键不变。
- `layers`、`background` 整体替换。
- 前端的 `setMeta` 需要 `caps.meta`；`patch` 中出现 `protected_data_keys` 的键时整个修改被拒绝。服务端的 `hub.edit_meta` 不受这两项限制。

### 5.3 笔画

```jsonc
{"id": "k3m9x0a1b2c4-4f2a-17", "tool": "pen", "color": "#1b1b1f", "w": 3.0,
 "p": [120.5, 40.25, 0.03, 121.0, 41.0, 0.04], "n": 42, "dev": "ipad",
 "m": [[5, 120, 40, 180, 40]], "cut": 1}
```

| 字段 | 说明 |
| --- | --- |
| `p` | 扁平数组 `[x, y, 压感, …]`，白板坐标，压感 0 到 1，最多 20000 个点。 |
| `tool` | `pen`、`marker`、`highlighter`。 |
| `w` | 线宽，0.5 到 96。 |
| `n` | 层叠顺序，从小到大绘制。 |
| `m` | 可选，像素橡皮擦去的部分：`[[半径, x0, y0, x1, y1, …], …]`。 |
| `cut` | 可选，1 表示起点是切口，2 表示终点是切口，3 表示两端都是。 |

笔画的轮廓算法见白板项目的 `stroke.js`（前端）与 `whiteboard/freehand.py`（Python），服务端渲染时可以参考。

## 6. iPad 外壳

- 用户在 iOS「设置」App 的外壳页面把「来源」设为 `@qb`，或打开 `whiteboard-shell://open?source=qb`。外壳只连接 `source` 为 `qb` 的服务，并打开其 `path`。
- 外壳在每次页面加载后请求 `GET /ipad/version` 检查外壳更新。qb 的服务端可以不提供这个地址：请求失败时外壳不做任何提示。
- Apple Pencil 采样由外壳交给页面中的全部手写板，使用者不需要任何代码。

## 7. 限制

| 项目 | 上限 |
| --- | --- |
| 白板 id | `^[A-Za-z0-9_-]{1,64}$` |
| 空间名称 | `^[a-z0-9-]{0,32}$` |
| 单条 WebSocket 消息 | 8 MB |
| 每笔点数 | 20000（前端自动切分更长的笔画） |
| 每个操作的笔画数 | 不另设上限，受单条消息的大小限制（前端每条最多发 1000 笔，更多时自动分成几条） |
| `data` | 16 KB |
| `layers` | 1000 项 |
| 新建速率 | 由 `Policy.create_limit` 决定 |
| 白板数量 | 不设上限 |

## 8. 使用建议

- 身份：建议用 Cookie 或页面地址中的令牌，在 `authenticate` 中解析。白板 id 中包含用户标识，并在 `can_open`、`can_create` 中核对，可以防止用户打开他人的白板。完整示例见 [examples/qb-server](../../examples/qb-server/server.py)。
- 批改：用 `hub.on("changed")` 或 `hub.on("saved")` 得知答案变化，用 `hub.strokes()` 读取笔画，用 `hub.edit_meta()` 写入分数；分数所在的 `data` 键列入 `protected_data_keys`，前端不能修改。
- 不连接服务端时，页面可以用 `transport: "local"` 开发界面：接口与联网时相同，只是不同步。

## 9. 变更记录

| 日期 | 变更 |
| --- | --- |
| 2026-09-30 | 初版。 |
| 2026-09-30 | 随 inksync 0.2.0 实现更新：`FileStorage` 去掉 `index_fields`，`list_boards` 返回完整元数据，`order` 可以是白板 id 列表；`Hub` 增加 `delete_board`、`import_file`、`flush`、`reauthenticate`、`register`；`setTool` 只替换给出的字段；`locked` 事件带 `unlock`；视图位置存在 `localStorage`；第 8 节改为使用建议。 |
| 2026-10-01 | 版本号更正：本接口属于 inksync 0.2.0，随白板应用 1.1.0 发布（此前误写为 2.0.0）。 |
| 2026-10-17 | inksync 0.2.1：`mount` 增加 `allowed_origins`、`allowed_hosts`，握手前检查 `Origin` 和 `Host`；新增 `guard_middleware`。 |
| 2026-10-17 | inksync 0.3.0：临时白板（`create_transient`、`drop_transient`、`is_transient`，快照中的 `transient`）；`detached` 事件；`exportPNG` 的 `background` 选项；修正 `exportPNG` 传入 `scale` 时边长上限失效的问题。 |
| 2026-12-23 | inksync 0.4.0：`attached` 事件；`Hub.replace_board`；没有 `src` 的 `sheet` 图层画成空白页；画板的 `view` 事件；`update` 操作和 `updateStrokes`、`insertStrokes`、`deleteStrokes`；`setClaim` 的 `second`、`lift`；`selection.js`。有 `sheet` 图层的白板只能在页面上写。 |
| 2026-12-23 | 0.4.0 之后：规则 `can_deliver_late`，`op` 消息可带 `epoch`，`epoch` 带服务端的签名（密钥在 `space.json` 的 `epoch_key`）；`leave` 事件；笔还按着时换白板，等这一笔写完；一步动了很多笔时分成几条操作发，服务端不再截断；`rejected` 事件带 `held`、`again`，被拒绝的书写内容留在待发队列里。`hello`、`open` 带 `pending`，快照带 `applied`，回执没到的操作不重复生效；动到文字框的 `update`、`remove` 带改之前的样子 `base`，服务端逐项、逐字合并在原来那个框里，和发来的不一样时回执带 `boxes`；`hello` 的应答带 `server.run`（docs/protocol.zh-CN.md「合并文字框」）。同一个 `cid` 只做一次；换了连接之后旧连接上迟到的不做（`rejected: "stale"`）；广播按连接排除发送者；白板内容到了才发待发队列，每条连接只发一遍。`epoch` 作为「打开过」的凭据 30 天有效。旧前端不带 `base`、`pending`：文字框照旧后到的盖掉先到的，同一条连接上重发的照做。旧前端不带 `epoch`，靠同一条连接打开过、或 `hello` 里的 `board` 和 `epoch` 认。 |
| 2026-12-23 | 独立审查之后：收下的操作编号和内容一起存进白板文件（`cids`，每块最近 5000 个），服务端重启后同一个 `cid` 也只做一次；`FileStorage.write_file`、`encode` 多一个 `cids` 参数，`read_file` 的结果多一个 `cids` 属性。`epoch` 带白板的标记，删掉后用同一个 id 新建的是另一块，旧笔迹不写进去；`op` 总带 `epoch`。`pending` 列出全部待发的，在用着的连接上收到 `stale` 时重连再发。`covers` 只认自己的编号。文字框的字最多 200000 个（打字到 20000 为止由宿主拦）。一条消息的合并工作量有上限，在事件循环之外合并。`hello`、`open` 出错时断开连接。旧前端、旧服务端照旧能用：旧服务端不认得多出来的字段，旧前端不带 `epoch` 时按原来的规则。 |
| 2026-12-23 | 没送到的操作写一笔存一笔（`cache.js` 的 `Journal`，IndexedDB 里一项一条，键是 `op:<cid>`），1.3.0 存成一条的自动换过来；降回旧版本时旧页面看不到这些，再升级后照样送到。`suspend` 事件：页面切到后台或者要关掉，宿主把还没变成操作的内容现在就发。`open` 等手上这一笔写完再切换，被下一次 `open` 取代时以 `superseded` 失败（以前一直不返回）。`pending` 也列出 `covers` 里的编号。整块换过内容（`replace_board` 换了 `canvas` 或 `layers`）才清空撤销记录，服务端重启、换新 `epoch` 不清。 |
| 2026-12-23 | 独立审查 `Journal` 之后：只读打开的手写板不读出、不发送、不清理没送到的操作，换成能写的（`open`）再送；服务端还没回答时 `caps` 先用上一次只读、能写时各自的（没有过时，只读的不能写，能写的都能）。`open` 失败时权限和打开之前一样；被取代的 `open` 晚到的失败不影响后一次。IndexedDB 用不了时，送到的操作也从 `localStorage` 里清掉；每个页面在那里只用一个键（`<storage>left:<随机>`）。自定义传输要调用 `onOutboxChange`（`net.js` 开头）。 |
| 2026-12-24 | 断线重连后显示不对的一组：操作整条接受或整条拒绝，坐标最大 10^15；`Hub.replace_board` 多一个 `moved` 参数，元数据多一项 `moves`，`epoch` 多第四段（版面），断线时写的跟着页面挪；没有改动的回执 `seq` 是 0；改元数据以后马上存盘；`onMessage` 抛错不再挡住待发队列。自定义传输可以在换上快照之前调用 `beforeSnapshot`。旧前端、旧服务端照旧能用。 |
