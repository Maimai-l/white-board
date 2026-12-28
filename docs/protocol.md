English | [简体中文](protocol.zh-CN.md)

# Sync Protocol

Clients and the server synchronize boards over one WebSocket at `/ws` that carries JSON text messages; a few HTTP endpoints serve pages, thumbnails and document boards. This document describes protocol version 2 (inksync 0.2 and later).

The client draws locally first and then sends the operation. The server numbers, forwards and saves operations and never blocks local drawing.

The protocol has two layers:

- **Core** (inksync): handshake, opening boards, operations, live ink, acknowledgements, keepalive, read-only state, errors. The same on any server that mounts inksync.
- **The whiteboard app's extension**: following the current board, the board list, folders, order and the permission list. See [The whiteboard app's extension](#the-whiteboard-apps-extension).

| Property | Value |
| --- | --- |
| Protocol version | 2 (`inksync.server.PROTOCOL`) |
| WebSocket path | `/ws` |
| Message format | JSON text frames; each message is an object with a type field `t`. Binary frames and non-object JSON are ignored. |
| Maximum message size | 8 MB (`inksync.server.MAX_WS_MESSAGE`) |
| Server heartbeat | WebSocket ping every 20 s |
| Default port | 8848; if taken, the next free port is used for that run |

## Channels

Stroke data travels on two channels: live points while a stroke is being drawn, and operations that change the board.

| Channel | Message | Saved | Purpose |
| --- | --- | --- | --- |
| Live ink | `live` | No | Sample points during a stroke, so other devices see the stroke as it is drawn |
| Operations | `op` | Yes | Finished strokes, erasing, clearing, undo, board settings |

Lost `live` messages need no recovery: the `op` sent when the stroke ends carries the complete point list.

## Connection

### Handshake

The WebSocket handshake is checked first; a request that fails gets 403 and no connection: an `Origin` header, when present, must be the server's own origin (or on the host's allow list), and `Host` must be an IP address, `localhost`, `*.local` or this machine's host name (see [Request sources](#request-sources)).

The first message on a connection must be `hello`; until then the server ignores every other message.

| `hello` field | Type | Description |
| --- | --- | --- |
| `v` | integer | Protocol version, 2. |
| `client` | string | Client ID, `^[A-Za-z0-9_-]{4,64}$`; otherwise the server assigns a new ID. Only the newest connection of an ID receives broadcasts, so every open page needs its own ID. |
| `space` | string | Space name, `^[a-z0-9-]{0,32}$`, default the empty string. In the whiteboard app the empty string is the user's own boards, and each installed app's name is a space. |
| `board` | string or null | ID of the board to open, `^[A-Za-z0-9_-]{1,64}$`. In follow mode, the board the client showed last. |
| `since` | integer | The last `seq` the client received on this board. |
| `epoch` | string or null | The last `epoch` the client received on this board. |
| `create` | object | Optional. Used to create the board if it does not exist; see [Opening boards](#opening-boards). |
| `readonly` | boolean | Optional. Open read-only: no writing and no live ink. |
| `follow` | boolean | Optional. The server decides which board to open (the whiteboard app's pages use this to follow the current board). |
| `device` | string | Optional. Device type, only for the server log, for example `mac` or `ipad`. |
| `pending` | array | Optional. The `cid`s in the outbox without an acknowledgement. The snapshot's `applied` tells which of them were already applied. |

The server replies with `init` or `sync`; see [Sequence numbers, epochs and reconnection](#sequence-numbers-epochs-and-reconnection). A second `hello` on the same connection is ignored.

| Handshake failure | Server reply |
| --- | --- |
| `v` is not 2 | `{"t":"error","reason":"version","supported":[2]}`, then the connection is closed. A `hello` without `v` comes from a 1.0.x page and is accepted only in the whiteboard app's user space; see [1.0.x pages](#10x-pages). |
| Unknown space | `{"t":"error","reason":"space"}`, then the connection is closed. |
| The board cannot be opened | `{"t":"error","reason":…}`, then the connection is closed. Reasons below. |

The client's identity (`Principal`) is decided from the request when the connection is made; nothing in the handshake can change it.

### Opening boards

`hello` and `open` open a board by the same rules.

| Request | Result |
| --- | --- |
| `board` without `follow` | Existing board: opened if the policy's `can_open` allows it; `create` is ignored and the existing metadata is unchanged. Missing board with `create`: `can_create`, the creation rate (`create_limit`) and the fields are checked, then the board is created. Missing board without `create`: refused. |
| `follow: true`, or no `board` | A server extension decides which board to open (the whiteboard app opens the current board). Refused if there is no such extension. |
| `readonly: true` | The connection is read-only and `caps.write` is false; its operations are all rejected and its live ink is ignored. |

| `error` `reason` | Meaning |
| --- | --- |
| `board` | Invalid board ID, or the board does not exist and there is no `create`. |
| `create` | Invalid `create` (canvas, image layers or `data`). |
| `denied` | The policy does not allow opening or creating the board. |
| `rate` | Boards are being created too fast. |

Fields of `create`:

| Field | Description |
| --- | --- |
| `name` | Board name. |
| `canvas` | Canvas; see [format.md](format.md#meta-fields). |
| `background` | Background. |
| `layers` | Image layers. |
| `data` | The host's own fields. |

```jsonc
{"t":"hello","v":2,"client":"k3m9x0a1b2c4","space":"qb","board":"u42-q3","since":0,"epoch":null,
 "create":{"name":"Question 3","canvas":{"mode":"fixed","width":800,"height":1400},
           "layers":[{"src":"/static/q3.png","x":0,"y":0,"width":800}],"data":{"question":3}}}
```

A connection shows one board at a time. `open` switches to another board on the same connection; its fields are the `board`, `since`, `epoch`, `create`, `readonly` and `pending` of `hello`. On success the reply is `init` or `sync`; on failure it is an `error` with `board`, and the connection stays open. If reading the board fails unexpectedly, the server closes the connection with code 1011 and the client asks again after reconnecting; the same applies to `hello`. The client also treats the connection as dead when a `ping` sent after the request has its `pong` and the board has still not arrived.

### Client keepalive and reconnection

The web client (`net.js`) detects dead connections itself. When the peer is asleep or the network is gone, a socket neither fails nor closes: Chromium reports a dead connection after about 80 s, `WKWebView` on macOS did not fire `onclose` within 150 s, and a connection attempt takes 60 s or more to fail.

| Setting | Value |
| --- | --- |
| Connection attempt limit | 5 s; then the attempt is abandoned |
| `ping` interval | 4 s |
| Connection considered dead | No message for 10 s, or 20 s before the first board content arrives. The client does not wait for `onclose`; it drops the old connection and reconnects |
| Reconnect delays | 400, 800, 1500, 3000 ms (the last value repeats) |
| Reconnect at once | Browser `online` event; window `focus` or page becomes visible while not connected |
| Check at once | Window `focus`, page becomes visible, or timers were suspended (for example, iPad locked) while connected: one `ping` is sent, and the client reconnects if no message arrives within 3 s |

The page stays writable and pages can be turned while it is offline. After reconnecting, the client sends the outbox and requests again the image layers it could not get while offline.

### Outbox

Every operation first goes into the outbox and leaves it only when the matching `ack` arrives.

- Each item records `{cid, board, op, epoch}`: the board the operation belongs to, and the `epoch` of that board when the operation was made. After switching boards, unsent operations of the previous board are still sent to that board.
- `cid` has the form `<client id>-<time in base 36>-<counter in base 36>`. The server only remembers a `cid` of 1 to 128 visible ASCII characters; an operation with any other `cid` is applied but not recognised when it is sent again.
- The outbox is stored in the browser cache (IndexedDB) and restored after a reload. Each operation is stored on its own when it is made, without waiting for the next save of the board's content. Operations not yet confirmed as stored when the page closes are also put in `localStorage` and read back the next time. Acknowledged operations are removed with the next save of the board's content; if the page is gone before that, `applied` removes them. If the browser cannot store anything, writing and sending continue, and the Mac's log gets one line.
- The content of a board is stored there too, with the build of the page that stored it. A page of another build shows it at once but asks for the whole board instead of the operations since then: the page that stored it may have dropped fields it did not know. Operations in the outbox are not affected.
- Operations that cannot be delivered because the board was deleted for good (`deleted`) are removed from the browser cache after 30 days, the time the trash keeps a board.
- After every `init`, `sync` or `switch`, the client sends, in order, the operations in the outbox that have not been sent on this connection, each with its own `board` and `epoch`. The `epoch` tells which board it was made on and proves that the device has opened that board; see [Operations](#operations).
- Operations made between `hello` or `open` and the arrival of the board's content wait, and are sent together when it arrives. Pages up to 1.3 send them at once and then send the whole outbox again.
- Ink operations that the server rejects are not dropped silently; see [Acknowledgements](#acknowledgements).
- When a snapshot of another board arrives while the pen is down, the client finishes the stroke first and keeps the messages in order until then. The stroke, the erasing and the text being edited are sent with the `board` they were made on. After 3 seconds without a new sample the client assumes that the pen-up was lost and ends the stroke there.
- `pending` in `hello` and `open` lists every `cid` in the outbox, including the ones being kept, and their `covers`, and `applied` in the snapshot names those the server has already applied although the acknowledgement never arrived. The client removes them from the outbox before sending the rest.
- An acknowledgement only says that the server accepted the operation; it is saved to disk a few seconds later. The client therefore keeps a copy of the drawing operations accepted in the last 30 seconds, for as long as it takes while the server reports `unsaved`, and lists them in `pending` as well. If `server.run` has changed after reconnecting, the server restarted: the ones missing from `applied` go back into the outbox and are sent again, so a power cut in those seconds loses nothing. If the server did not restart they are not sent again.
- A board that was deleted and created again with the same ID is another board; the mark in its `epoch` differs. An `add`, `restore` or `update` made on the earlier one is not sent. It stays in the outbox and raises `rejected` (`deleted`, with `held` true); other operations are dropped. It is sent when the earlier board is open again. A board whose file was moved away and put back is the same board.
- The server answers for the whole of `pending`, however long. Of the `cid`s it has not applied it reserves only the first 5000 for this connection (`hub.MAX_CLAIMS`), so that a long list does not push out what other clients reserved. The rest can still be sent and are still recognised if already applied, but lack the protection described under "Old connections". If the board of a `cid` exists but is not in memory, it is loaded first and the list in its file decides; if it cannot be read, the `cid` is left out of `applied`.
- A connection opened with `readonly` does not send the outbox, its `pending` is an empty array, and the page does not read what was stored earlier: the server rejects everything on such a connection, so the content waits for one that may write. A board that is temporarily read-only (`locked`) is different: operations are sent, and rejected ones are kept and sent again when it is unlocked.
- Before sending the rest, the client joins consecutive edits of the same text box into one: the state before the edit comes from the first, the result and the `cid` from the last, and `covers` lists the `cid`s that were joined. Edits sent to an earlier run of the server (`server.run` has changed) and never acknowledged are not joined: the server may also have been replaced by version 1.3 or earlier, which does not recognise a `cid` it has applied. Edits made on a board other than the one just opened are not joined either: after a restart the server has not read that board yet and cannot list in `applied` what it accepted there.
- Once a `remove` or `clear` is accepted, its strokes are taken out of earlier changes that the server rejected and the client kept. A resend therefore does not bring back what was deleted later.
- If the outbox holds an edit of a text box that was sent but not acknowledged, the client sends no usable `since` and `epoch` in `hello` and so gets the full board. The server may have accepted a delete and kept the box (see [Merging text boxes](#merging-text-boxes)), and then there is no operation to catch up with.
- After a snapshot, the client reapplies the pending operations of that board to the local board.

## Client-to-server messages

Core messages:

| `t` | Fields | Server response |
| --- | --- | --- |
| `hello` | See [Handshake](#handshake) | `init` or `sync` to the sender |
| `open` | `board`, `since`, `epoch`, `create`, `readonly`, `pending` | `init`, `sync` or `error` to the sender |
| `op` | `cid`, `op`, `board` (default: the connection's current board), `epoch` (optional: the `epoch` the client held for that board when it made the operation), `base` (optional, see [Merging text boxes](#merging-text-boxes)), `covers` (optional, the `cid`s joined into this one, see [Outbox](#outbox)) | `ack` to the sender; when accepted, `op` to the other connections showing the board |
| `live` | `id`, `phase` and the fields of each phase | Forwarded with `src` added to the other connections showing the same board |
| `ping` | `ts` | `pong` with the same `ts` |
| `unlock` | — | If the policy's `can_unlock` allows it, ends read-only and sends `locked` to the connections showing the board |

Other messages are registered by server extensions (the whiteboard app's: [The whiteboard app's extension](#the-whiteboard-apps-extension)); unregistered messages are ignored.

```jsonc
{"t":"hello","v":2,"client":"k3m9x0a1b2c4","follow":true,"board":"49b773c7c7c2","since":42,"epoch":"a1b2c3d4e5f6","device":"ipad"}
{"t":"open","board":"u42-q4","since":0,"epoch":null,"create":{"name":"Question 4"}}
{"t":"op","cid":"k3m9x0a1b2c4-m1x2y3-7","board":"49b773c7c7c2","op":{"op":"clear"}}
{"t":"live","id":"c3f1-17","phase":"b","tool":"pen","color":"#1b1b1f","w":3}
{"t":"live","id":"c3f1-17","phase":"m","p":[120.5,40.25,0.03, 121.0,41.0,0.04]}
{"t":"live","id":"c3f1-17","phase":"e"}
{"t":"ping","ts":1730000000000}
{"t":"unlock"}
```

### Live ink

`live` messages describe one stroke in progress, identified by the stroke `id`.

| `phase` | Fields | Meaning |
| --- | --- | --- |
| `b` | `tool`, `color`, `w`, `p` (optional) | Stroke begins. A `b` for an `id` that is already shown replaces that live stroke with `p`; shape recognition uses this when it replaces a stroke with a clean shape before the pen lifts. |
| `m` | `p`: `[x, y, pressure, ...]` | New sample points, appended |
| `e` | `p` (optional) | Stroke ends. Receivers keep the live stroke for 5 s or until the matching `add` arrives. |
| `x` | — | Stroke cancelled; receivers remove it |

The server does not validate or store `live` messages.

## Server-to-client messages

| `t` | Recipient | Fields |
| --- | --- | --- |
| `init` | Sender of `hello` or `open` | See [Snapshot fields](#snapshot-fields), with `strokes` |
| `sync` | Sender of `hello` or `open` | See [Snapshot fields](#snapshot-fields), with `ops` instead of `strokes` |
| `switch` | A connection the server moved to another board (in the whiteboard app: following connections) | Same as `init` |
| `op` | Other connections showing the same board | `op` (with `seq`), `src`, `board` |
| `ack` | Sender of the `op` | `cid`, `board`, `seq`, `op` (when accepted), `rejected` (when rejected), `boxes` (when a text box was merged with other edits, see [Merging text boxes](#merging-text-boxes)); see [Acknowledgements](#acknowledgements) |
| `live` | Other connections showing the same board | The fields of the `live` message plus `src` |
| `pong` | Sender of the `ping` | `ts` |
| `caps` | Connections whose permissions changed | `caps`: `{write, clear, meta, unlock}` |
| `locked` | Connections showing the board | `board`, `locked`: the board became read-only or stopped being read-only |
| `unsaved` | All connections | `reason`: why some content could not be written to disk, `full` (no space left) or `error`; `null` once everything is saved. Sent only when the reason changes |
| `deleted` | Connections showing the board | `board`: the board was deleted |
| `error` | Sender of a handshake or `open` | `reason`, optionally `detail`, `board`, `supported` |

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

### Snapshot fields

| Field | Type | Description |
| --- | --- | --- |
| `v` | integer | Protocol version (in the reply to `hello` only). |
| `server` | object | `{name, version, protocol, build, run}` (in the reply to `hello` only). `run` differs on every start; its presence means that the server merges text boxes. If the front end's build differs from `build`, the page is out of date (the `outdated` event). |
| `client` | string | The client ID the server recorded for the connection (in the reply to `hello` only). |
| `info` | object | Whatever the host's `info(request)` hook returns (in the reply to `hello` only). The whiteboard app's is below. |
| `board` | object | The board's metadata; see [format.md](format.md#meta-fields). |
| `strokes` | array | All strokes in ascending `n`, points as a flat array. |
| `ops` | array | Operations with `seq` greater than `since`, in order. |
| `seq` | integer | The board's current `seq`. |
| `epoch` | string | The board's epoch. |
| `applied` | array | Only when the request has `pending`: those of its `cid`s that were already applied. |
| `locked` | object or null | `null` for a normal board; otherwise the read-only reason. See [Read-only boards](#read-only-boards). |
| `caps` | object | What this connection may do on this board: `write`, `clear`, `meta` (edit metadata), `unlock`. |
| `readonly` | boolean | Whether the connection is read-only. |
| `transient` | boolean | Present, as `true`, only in snapshots of temporary boards: the board exists only in the server's memory, and front ends do not cache its content, view or pending operations. See [Sketch](sketch.md). |
| `unsaved` | string | Present only while some content cannot be written to disk; the values are those of `reason` in the `unsaved` message. |

The whiteboard app's `info`:

| Field | Description |
| --- | --- |
| `version` | Application version |
| `hostname` | Host name in the form `<name>.local` |
| `port` | Listening port |
| `urls` | Candidate addresses: `http://<host>.local:<port>/` and, when known, `http://<LAN IP>:<port>/` |
| `data_dir` | Storage directory |

## The whiteboard app's extension

The whiteboard app adds the following to its user space (the space named with the empty string; `whiteboard/hub.py`).

### Following the current board

The whiteboard app's pages connect with `follow: true`, and the server opens the current board. After a board is selected, created or deleted on the Mac, the server sends `switch` to every following connection and they switch together. A board in the trash is never the current board. If the current board has not changed, a reconnecting client gets `sync` by the usual catch-up rule.

For following connections, `init`, `sync` and `switch` also carry `boards` (the board list in display order), `folders` (the folder names, including empty folders) and `together` (whether “同步切换白板”, Switch boards together, is on).

When it is off (`together` is `false`), other devices with the `manage` permission choose their board themselves: their `sel` and `newboard` switch only themselves and do not change the current board, a change of the current board does not move them, and on reconnecting they get the `board` in their `hello`. They open boards they create through `POST /api/doc` and similar requests by sending `sel`. When the board they show is deleted, they return to the current board. Pages on this Mac and devices without `manage` still show the current board together.

`boards` includes boards in the trash, so the client can show the trash; they have `data.trashed` (see [format.md](format.md#trash)). A board in the trash may name a folder that is no longer in `folders`.

### Extension messages

Client to server (all need `manage`; a message without permission or without effect gets no response):

| `t` | Fields | Behavior |
| --- | --- | --- |
| `sel` | `board` | Makes `board` the current board; every following connection receives `switch`. Ignored if the board does not exist, is already current or is in the trash. A read-only board is read from disk again. |
| `together` | `on` | Turns “同步切换白板” (Switch boards together) on or off and sends `boards`. When it is turned on, the board of the sending connection becomes the current board and the others get `switch`. |
| `newboard` | `kind`, `folder` (optional) | Creates a board (a column canvas when `kind` is `note`, an infinite canvas otherwise), makes it current and sends `switch`. If `folder` names an existing folder, the new board goes into it. Document boards are created with `POST /api/doc`. |
| `delboard` | `board` | Moves the board to the trash: sets `data.trashed` to the current time. Nothing is deleted. If it was the current board, the first board in order that is not in the trash becomes current (a new empty board is created if there is none) and `switch` is sent; otherwise `boards` is sent. Ignored for a board already in the trash. |
| `duplicate` | `board` | Copies the board: a new ID with the same strokes, background, canvas and folder, placed right after the original. The name is the original's displayed name plus ` 副本` (an unnamed board is displayed as `白板`, `笔记` or the document's file name without extension, as `boardLabel` in the client). A document board's original and thumbnail are copied too. The current board does not change. Sends `boards`. Ignored for a board in the trash, the sketch board and a read-only board. |
| `restore` | `board` | Takes the board out of the trash (removes `data.trashed`) and sends `boards`. The board keeps its folder; if that folder is no longer in the folder list, it is added again. The current board does not change. Ignored for a board not in the trash. |
| `purge` | `board` | Deletes a board in the trash permanently: the board file, its thumbnail and its document original. Sends `boards`. Ignored for a board not in the trash. |
| `emptytrash` | — | Deletes every board in the trash permanently, as `purge`. Sends `boards`. Ignored when the trash is empty. |
| `rename` | `board`, `name` | Renames any board and sends `boards`. Does not change `updated`. If nothing was renamed (for example, the file is missing), `boards` goes only to the sender. |
| `folder` | `board`, `folder` | Moves the board into a folder (`data.folder`); an empty string moves it out. A new name is added to the folder list. Sends `boards`; does not change `updated`. |
| `order` | `ids` | `ids` is the order the sender sees at the current level (top level or inside a folder). The listed boards swap only among the positions they already occupy; other boards stay. Needs at least 2 known IDs. Sends `boards`. |
| `newfolder` | `name` | Creates an empty folder. Ignored if the name is empty or exists. Sends `boards`. |
| `delfolder` | `name` | Deletes the folder; its boards move out of it and no board is deleted. Boards in the trash keep the folder name, so `restore` puts them back into a recreated folder. Sends `boards`. |
| `renamefolder` | `name`, `to` | Renames the folder and updates `data.folder` of its boards. Ignored if `to` is empty, equals `name` or exists, or `name` does not exist. Sends `boards`. |

Following connections can also send `view` (no permission needed); see [Connected devices](#connected-devices).

Server to following connections:

| `t` | Fields | Description |
| --- | --- | --- |
| `boards` | `boards`, `folders`, `together`, `board` | Only the board list changed (for example after a rename); the client does not reload strokes. |
| `perms` | `perms` | The permission list after a change; see [The whiteboard app's permissions](#the-whiteboard-apps-permissions). |
| `devices` | `devices` | The device list changed: a device connected or left, or reported a new view. See [Connected devices](#connected-devices). |
| `feedback` | `id`, `state`; on this Mac also `title`, `source`, `submitted_at` | The state of a feedback report changed; see [Feedback](#feedback). |
| `picture` | `src` | The file of a picture has been stored: pages that already have the content and show a grey box fetch it again at once. Sent only to connections showing a board with that picture. See [format.md](format.md#picture-files). |
| `feedback-login` | `ok` | The GitHub login started from this Mac finished. Sent only to pages on this Mac. |

Without `manage`, a connection sees only its own board in `boards`, and `folders` is empty.

Folders are identified by name; see [format.md](format.md#folders).

Boards stay in the trash for 30 days (`hub.TRASH_TTL`). The server deletes older ones permanently when it starts and then once an hour (`hub.PURGE_INTERVAL`), logs each board it deletes, and sends `boards` (or `switch`, if the current board changed) to following connections.

### Connected devices

Every device shows which devices have the board open and where each is looking; 前往 (Go) jumps to the area that device sees. Following connections receive the list in the `devices` field of `init` and `sync`, and a `{"t":"devices","devices":[…]}` message whenever it changes. The list includes the receiving page itself, which recognizes itself by `id`.

| Field | Description |
| --- | --- |
| `id` | The connection's client ID (`client` in `hello`); stable across reconnects of the same page |
| `role` | `ipad` if the page reported `device: "ipad"` in `hello` (or `role` on a 1.0.x page); otherwise `mac` for a connection from this machine (`netinfo.is_local_request`) and `browser` for the rest |
| `label` | Display name: the `name` the page sent in `view`, or by `role` `Mac`, `iPad` or `浏览器` until it does. A repeated name gets a number from the second one on, for example `iPad 2` |
| `view` | Optional. The view the device last reported: `{board, x0, y0, x1, y1}`, the visible rectangle in world coordinates |
| `editing` | Optional. The ID of the text box the device is editing; other devices do not edit that box meanwhile |

- The list contains the connections that follow the current board, in the order they connected, each client ID once. Connections that open a specific board instead of following (the sketch page, embedded apps, the viewer of app boards) are not listed.
- A connection receives the message only when its own copy of the list changes: never before its `init`, and not when a page reconnects with the same client ID before its old connection closes. 1.0.x pages never receive it.

A page sends `{"t":"view","name":"…","view":{…}|null,"editing":"…"|null}` to report its name, its view and the text box it is editing:

- `name`: at most 40 characters, with runs of whitespace collapsed to one space. The board app's page reports `Mac` in the Mac window, `iPad` on an iPad, and in a browser its system and browser, for example `Windows 上的 Edge`.
- `view`: `board` is the page's board; the coordinates are finite numbers no larger than 10⁷ in absolute value (`hub.VIEW_LIMIT`), with `x1 > x0` and `y1 > y0`, rounded to 2 decimals. `null` means the page is not showing a board (for example while the library is open). An invalid `view` is logged and ignored.
- `editing`: a stroke ID, or `null` when no text box is being edited. While editing, the page repeats the message every 3 s; 10 s after the last one (`hub.EDITING_TTL`) the box is released, so a device that dropped off without closing its connection does not keep it. Closing the connection releases it at once.
- Views are kept only in memory, never in the board file. The page reports 300 ms after panning or zooming stops, when the board changes, when it reconnects and when the library opens or closes, and only when something changed.

### Spaces of installed apps

Each app installed under `apps/` is a space, stored in `spaces/<app name>/`. Only an installed app's name opens a space; an app installed while running is available at once. Rules: a device that can write may open and create boards (at most 60 per minute); editing metadata and unlocking need `manage`. App boards do not appear in the user's board list; the Mac browses them per app, page by page and read-only, under Apps in the library sidebar.

## Operations

An operation is the `op` object inside an `op` message; every accepted operation changes the board it belongs to (the `board` of the `op` message, or the connection's current board) and receives that board's next `seq`.

If the operation's board is not the connection's current board, the policy's `can_open` must also allow it. Every operation from a read-only connection is rejected.

When `can_open` refuses, ink that was written offline, or that was on its way when the board changed, is still accepted if all of these hold:

- the policy's `can_deliver_late` allows it (off by default; the whiteboard app allows it);
- the operation is `add`, `restore`, `update`, `remove`, `mask` or `tag`, and `can_write` allows it. `clear` and `meta` are never accepted this way;
- the device has opened the board: this connection showed it, or the `op`, or the `hello` naming that `board`, carries an `epoch` the server issued for the board within the last 30 days (`EPOCH_TTL`). The id of a temporary board is reused, so its `epoch` must be the current one.

The client id is chosen by the client and is not used as evidence. An `epoch` is sent only in snapshots to connections that opened the board, and its second half is a signature by the server, so holding one shows that the board was opened. It stays valid after a server restart. After it expires, the ink stays on the device, and `rejected` has `held` true. See [Sequence numbers, epochs and reconnection](#sequence-numbers-epochs-and-reconnection).

| `op` | Fields | Policy | Server behavior | Broadcast as |
| --- | --- | --- | --- | --- |
| `add` | `strokes` | `can_write` | Validates all strokes, ignores IDs that already exist, assigns a new `n` to each stroke. | `add` |
| `restore` | `strokes` | `can_write` | Same as `add`, but keeps the `n` given in each stroke. | `add` |
| `update` | `strokes` | `can_write` | Text boxes are merged first; see [Merging text boxes](#merging-text-boxes). Replaces existing strokes with the given full strokes (same `id`), keeping each stroke's `n`. Unknown IDs and unchanged strokes are ignored. The operation carries the result, not a change, so applying it twice changes nothing; senders keep their local copy when their own `update` comes back. Used by the lasso to move and resize ink. | `update`, changed strokes only |
| `remove` | `ids` | `can_write` | Removes the listed strokes; unknown IDs are ignored. | `remove` |
| `mask` | `masks`: `[{id, m}]` | `can_write` | Replaces each stroke's mask with `m`; an empty `m` removes the mask. Unknown IDs, unchanged masks and content the eraser cannot erase (text boxes, kinds this version does not know) are ignored. | `mask`, changed entries only |
| `tag` | `tags`: `[{id, grp?, lock?}]` | `can_write` | Changes the group and the lock: only the fields given change, `null` removes one, the others stay. Unknown IDs and unchanged entries are ignored. Nothing else changes these fields: an `update` keeps the ones on the board, so ungrouping on one device while another moves the group takes effect on both counts, and `restore` puts deleted content back with the fields it had when it was deleted. Servers of earlier versions do not know the operation and answer `invalid`. | `tag`, changed entries only |
| `clear` | — | `can_write` and `can_clear` | Removes all strokes. Ignored on an empty board. | `clear` |
| `meta` | `meta` | `can_edit_meta` | May change `name`, `background`, `layers` and `data`. `data` is merged by key (a key set to null is deleted); the others are replaced. `canvas` cannot change. If `data` contains a key in `protected_data_keys`, the whole operation is rejected. | `meta` with the full resulting `meta` |

An operation that is invalid, rejected by the policy, or changes nothing is not recorded and gets an `ack` without `op`.

An operation is accepted or rejected as a whole. If one stroke of an `add`, `restore` or `update`, or one entry of a `mask` or `tag`, is invalid, the answer is `invalid` and nothing is applied (servers of version 1.3 and earlier silently skip the invalid strokes and accept the others). A coordinate or mask value above 10^15 in magnitude (`models.MAX_COORD`) is also invalid: beyond it, the page cannot tell neighboring cells apart and the file cannot store the position exactly. The limit is not checked when a file is read. When an operation with several strokes is rejected with `invalid`, the client sends it again as one operation per stroke (`_sendApart` in `net.js`): the valid strokes arrive, and only the invalid one is rejected and removed from this device.

The server applies every stroke and id in an operation; only the 8 MB message limit applies. The front end sends at most 1000 strokes or 2000 ids and about 4 MB per operation (`splitOp` in `ops.js`). A larger step (undoing a clear, moving, pasting or deleting many strokes) is sent as several operations in order and is still undone as one step. Servers up to 1.3 take only the first 2000 strokes and 5000 ids of an operation, so splitting also protects content there.

```jsonc
{"op":"add","strokes":[{"id":"c3f1-17","tool":"pen","color":"#1b1b1f","w":3,
                        "p":[120.5,40.25,0.03, 121.0,41.0,0.04],"dev":"ipad"}]}
{"op":"restore","strokes":[{"id":"c3f1-17","tool":"pen","color":"#1b1b1f","w":3,
                            "p":[...],"n":42,"dev":"ipad"}]}
{"op":"remove","ids":["c3f1-17"]}
{"op":"mask","masks":[{"id":"c3f1-17","m":[[5,120,40,180,40]]}]}
{"op":"tag","tags":[{"id":"c3f1-17","grp":"k2v9x0q4m1zt","lock":null}]}
{"op":"clear"}
{"op":"meta","meta":{"background":{"pattern":"grid"},"name":"Linear algebra","data":{"done":true}}}
```

Stroke fields and limits: [format.md](format.md#stroke-fields). Mask format: [format.md](format.md#masks-m).

### Operation rules

- **Stacking order.** The server assigns `n` in increasing order; clients draw in ascending `n`. `restore` keeps the original `n`, so undoing an erase restores the previous stacking.
- **Undo.** Undo and redo run on the client. The client applies the change locally at once and sends the equivalent `remove`, `restore`, `mask` or `tag`. Undo therefore works offline. Undoing `clear` sends `restore`.
- **Shape recognition.** A recognized shape is committed as an ordinary `add` with the same `id` as its live ink; its points follow the outline of the shape and all carry the same pressure, the median of the handwritten stroke. The handwritten stroke is never sent unless the user undoes: the client records two undo steps, "added the handwritten stroke" and "replaced it with the shape". The first undo sends `remove` for the shape and `restore` for the handwritten stroke (new `id`, the shape's `n`); the second sends `remove`. An arrow joined from earlier strokes (a line and its head) sends `add` for the arrow and then `remove` for those strokes, so a connection lost in between leaves an extra stroke instead of a missing one. If another device erases the line meanwhile, the arrow stays, because it is a stroke of its own. The first undo removes the arrow and restores the strokes that it replaced along with the last handwritten one. No new operation is needed, so older clients follow along.
- **Order.** Each connection receives `ack` and `op` messages in increasing `seq` order. When an operation from another device arrives, local changes that have no `ack` yet are therefore later in the order: the client applies the received operation and then its own changes again, in order (`settle` in `pad.js`), so that all devices end up equal. The client does not apply its own operations again when they return in an `ack`: the display already contains them, and only the stacking number `n` is taken from an `add`.
- **Duplicates.** Each `cid` is applied once, also across a restart of the server; when it arrives again it is only acknowledged. Resending an `add` therefore does not bring back content deleted in the meantime, resending a `clear` does not clear what others wrote afterwards, and text that was typed and deleted does not appear twice. The last 5000 accepted on each board (`storage.MAX_CIDS`) are saved in the board file in the same write as the content (see `cids` in [format.md](format.md)), so after a power cut the file has both or neither. An operation that changed nothing counts as accepted; one rejected as `invalid`, `denied` and so on does not. The server also keeps the last 20000 (`APPLIED_HISTORY`) in memory, to answer `pending` for boards that are not loaded or are deleted. The `cid`s in `covers` count as accepted too, but only those made by this client (they start with its client ID) or listed in `pending` on this connection. Exception: on a connection that never sent `pending` (pages up to 1.3), a `cid` that arrives again on the same connection is applied again, because only their second pass is in order.
- **Old connections.** Operations written to a connection just before the network failed can arrive after the client has moved to a new connection. From the moment a `hello` or `open` lists a `cid` in `pending` and the server has not applied it, only that new connection may deliver it; from any other it gets `"rejected":"stale"` and is not applied. After that connection closes, the `cid` must be delivered by a connection that lists it again. A client that receives `stale` on the connection it is using (for example because another tab listed the same item) keeps the item, reconnects once, lists it again and sends it. Broadcasts leave out the sending connection, not the device, so a device's new connection hears about changes applied from its old one.
- **Invalid data.** Invalid values such as a color or a width become the default or are clamped; if points, text or an ID are invalid, the whole operation is rejected (see [format.md](format.md#stroke-fields)). A `tool` that is not registered but comes with fields of its own is accepted, stored and sent on unchanged (see [format.md](format.md#unknown-kinds)). One invalid message never closes the connection.
- **Long strokes.** A stroke over 20000 points is dropped as a whole, not truncated. The client splits a longer stroke at commit (`stroke.js` `splitLongStroke`, `MAX_STROKE_POINTS` = 20000): adjacent pieces share one sample point, all ends are round, no `cut` is set, the pieces are sent in one `add` and undone as one step.
- **Full masks.** `mask` carries the complete current mask of each stroke, not a delta. A full mask is correct after reconnection and under any delivery order.
- **Erase batching.** During an erase drag the client collects operations and sends them once per animation frame, in the order `remove`, `restore`, `mask`.

### Merging text boxes

An `update` carries a whole text box. While devices are connected, the editing lock ensures that only one of them edits a box. It cannot hold back a device that is offline, or one that has not noticed yet that the network is gone. Every `update` and `remove` that touches text boxes therefore carries the whole box as it was before the edit:

```jsonc
{"t":"op","cid":"k3m9x0a1b2c4-m1x2y3-9",
 "op":{"op":"update","strokes":[{"id":"t1","tool":"text","x":"Buy milk and eggs",...}]},
 "base":{"t1":{"id":"t1","tool":"text","x":"Buy milk",...}}}
```

`base` holds only the boxes in this message. The server (`inksync/textmerge.py`) merges three versions: the one before the edit (`base`), the one now on the board, and the one in the message. The result is always in the original box:

| Part | Rule |
| --- | --- |
| Text | Merged by character. Edits in different places are all kept. Insertions in the same place stand next to each other, the earlier arrival first. If both sides wrote the same, or one insertion begins with the other, it counts once and the longer one stays. Characters deleted by one side and untouched by the other are deleted |
| Bold | Follows its characters, each merged on its own |
| Position (`x0` and `y0` together), width, height, font size, line spacing (`lh`), colour, automatic width | Each merged on its own; if both sides changed one, the later arrival counts |
| `br` | Kept when the layout equals one of the two versions; otherwise left out, and the editing device measures the text and sends it again |

| On the board now | `update` | `remove` |
| --- | --- | --- |
| Same as `base` | Applied | Deleted |
| Changed by someone else | Merged | The box stays |
| Deleted | If the edit changed anything, the box stays, at its old place in the stacking order (broadcast as `add`); otherwise nothing happens | No change |

- When the result differs from what was sent, the `ack` carries `boxes`: `{"t1":<the box as it is now, or null>}`. The client takes it over and applies its later unacknowledged edits on top.
- One edit can become an `update` and an `add`, each with its own `seq`. The first is sent as an `op` message to every connection, the sender included; the second is in the `ack`.
- When `board` is not the connection's current board, the `ack` has no `boxes`, and no `op` if the message carried `base`: what others wrote on that board is not revealed.
- Typing in a text box stops at 20000 characters; only the device being typed on enforces this. Text from several devices that exceeds 20000 characters together is accepted, saved and shown. Above 200000 (`models.MAX_TEXT_CHARS`) the reply is `"rejected":"error"` and the content stays on the device. For what version 1.3 and earlier do with a box over 20000 characters, see [format.md](format.md#file-version-and-incomplete-reads).
- When one message holds too much text to merge, or text that differs too much, the server does not compare it character by character: both versions of the changed part are kept, the one that arrived first in front. The comparison runs outside the event loop, so other messages are handled meanwhile; if a box changes on the board during it, the merge starts again.
- The web page (`textmerge.js`) uses the same algorithm to compute the result in advance and to merge its unacknowledged edits into changes from others. `packages/inksync/tests/fixtures/textmerge.json` checks both implementations.
- Without `base` (pages up to 1.3) the previous rules apply: existing boxes are replaced and unknown IDs are ignored. Servers up to 1.3 ignore `base`, `covers` and `pending`, and the later arrival replaces the earlier one.

## Acknowledgements

The server answers every `op` message with exactly one `ack` to the sender; `board` is the board the operation belongs to.

| Case | `ack` |
| --- | --- |
| Accepted | `{"t":"ack","cid":…,"board":…,"seq":<new seq>,"op":<normalized op with seq>}` |
| No change | `{"t":"ack","cid":…,"board":…,"seq":0}`; changes by others may still be on their way, so the client must not count them as received |
| This `cid` was already applied | The same |
| Invalid | The same plus `"rejected":"invalid"` |
| Not allowed by the policy, or read-only connection | The same plus `"rejected":"denied"` |
| Read-only board | The same plus `"rejected":"locked"` |
| Being resent by the client on another connection | The same plus `"rejected":"stale"` |
| Deleted board, or an `epoch` of an earlier, deleted board with the same ID | The same plus `"rejected":"deleted"`; the deleted board is not loaded or written back because of it |
| Server error while handling | The same plus `"rejected":"error"` |

On `ack` the client removes `cid` from the outbox and applies the returned `op` (`net.js` `_ack`), so the sender's board matches the server's normalized result.

On an `ack` with `rejected`, the client emits the `rejected` event with the operation. An ink operation rejected with `locked` or `error`, or with `denied` on a board that is not the current one, stays in the outbox (`held` is true in the event) and is sent again after every snapshot and when the board stops being read-only. An `add`, `restore` or `update` rejected with `deleted` also stays, and is tried again when a snapshot of the same board arrives. A `clear` is never kept: arriving late, it would clear what others wrote afterwards. On a board that is not the current one it is always rejected, and the whiteboard app says that the board was not cleared. Any other rejected operation is removed, and the client fetches the whole current board again, so its display matches the server. A duplicate is not a rejection: resending after a reconnect is normal.

> **Warning**
> The client skips its own `mask` operations when they return in an `ack` (`pad.js` `applyOp`, `context.mine`). The local mask may already have grown since the operation was sent; applying the older full mask would undo the newer erasing. For this reason the server limit `MAX_MASK_SEGMENTS` (1024) must accept every mask the client can produce (`MASK_LIMIT` = 400); `tests/test_models.py` checks this.

## Sequence numbers, epochs and reconnection

Every accepted operation receives the next `seq` of its board, and the server keeps each board's latest 4000 operations (`inksync.hub.OPS_HISTORY`) for catch-up.

The client records the last `seq` and `epoch` it received and sends them in `hello` or `open` as `since` and `epoch`.

| Condition | Response |
| --- | --- |
| The opened board is the requested `board`, `epoch` matches, `since` is an integer ≥ 0, and the history covers every operation after `since` | `sync` with the missing operations (empty if none) |
| Any other case: different board, different `epoch`, missing `since`, or history no longer covers `since` | `init` with the full board |

A new `epoch` is generated each time the server process loads a board into memory. Its form is `<random>.<time issued>.<board mark>-<signature>`: the mark is computed from the board ID and its creation time, and the signature from the key of the space (`epoch_key` in `space.json`) and the board id, so only the server can issue and check it. Apart from comparing the marks (`sameBoard` in `net.js`), clients treat it as an opaque string; one without a mark (issued by an older version) counts as the same board. For a board whose content was moved as a whole, a fourth part `.<layout>` comes before the signature; see [Moving the whole content](#moving-the-whole-content). `seq` restarts at 0 after a server restart; without `epoch`, a client with an older, larger `seq` would think the board had not changed. When `epoch` changes, the client receives a full snapshot. If a board stays loaded, opening it replaces an `epoch` older than one day, so the 30 days for late ink count from the last time the board was opened.

A board with no connections and no unsaved changes for a while is unloaded from memory (120 s by default), keeping only `(epoch, seq)`. When it is loaded again it keeps that pair, so a client at the latest `seq` gets an empty `sync`, and a client behind gets `init` because the operation history is gone.

The client updates its last `seq` from `seq` in `init`, `sync` and `switch`, from `op.seq` in `op`, and from `seq` in `ack`.

### Moving the whole content

When a page is inserted into or deleted from a document board, the pages after it move together with their ink (`Hub.replace_board`), the board gets a new `epoch`, and the connections showing it receive `switch`. A device that is offline does not know this, and the coordinates it writes are those before the move. Each move is therefore recorded in `moves` in the metadata (see [format.md](format.md#meta-fields)), and an `epoch` contains the layout at the time it was issued:

- **Server:** if the `epoch` of an `op` belongs to an earlier layout, the moves made since then are applied to the operation in order, before it is merged and applied. Each stroke of an `add`, `restore` or `update` moves according to the center of its bounding box; a `mask` follows its stroke; a text box whose text changed but whose position did not moves according to its position in `base`. `remove`, `clear` and `meta` are unchanged.
- **Client:** when a snapshot arrives, operations without an `ack` are converted to the new layout and get the new `epoch`, so they appear on their original page immediately (`_carryPending` in `net.js`).
- Ink written on a page that was deleted is kept at the same place on the page that replaced it, or moves to the previous page if the last page was deleted.
- Without an `epoch`, or with an unknown layout (older than the last 40 moves), coordinates are unchanged. An `epoch` without a fourth part counts as issued before any move. The server converts operations from older pages too, if they carry an `epoch`.

The two implementations (`moves.py`, `web/moves.js`) are both checked against `packages/inksync/tests/fixtures/moves.json`.

## Read-only boards

A board whose file was not fully read is sent with a non-null `locked`, and the server rejects all operations on it.

```jsonc
"locked": {"reason": "partial", "dropped": 3}
```

| `reason` | Extra field |
| --- | --- |
| `missing` | `detail` |
| `unreadable` | `detail` |
| `corrupt` | `detail` |
| `partial` | `dropped` |
| `newer` | `version` |

Meaning of each reason: [format.md](format.md#file-version-and-incomplete-reads).

- Every `op` on the board, including `meta`, receives an `ack` with `"rejected":"locked"` and does not change the board.
- The client stops accepting input and shows a notice once per board.
- `rename` and `folder` still work; they rewrite only `meta` in the file. While the file is missing (`missing`) they have no effect, and neither has moving the board to the trash.
- When the file returns or becomes readable, the server reads it again within seconds and sends `switch` to the connections showing the board, followed by `locked` with `locked: null` if the content is complete.
- `unlock` applies to the connection's current board and must be allowed by the policy's `can_unlock` (in the whiteboard app: `manage`). If the file has changed since it was opened, the server first reads it again; if its content is now complete, the previous rule applies and nothing needs unlocking. Otherwise it copies the file to `backups/locked/`, unless a copy with the same content is there already; if the copy fails, or no content has been read yet (`missing`, `unreadable`), the board stays read-only and nothing is sent. Otherwise the server sends `{"t":"locked","board":…,"locked":null}` to every connection showing the board. The board ID and `epoch` are unchanged, so clients keep their view and undo history. The board stays unlocked until the server stops or the file is changed elsewhere.

## Error handling

An unexpected error while handling a message is logged and the connection stays open.

If the message was an `op`, the server still sends an `ack`. The client resends unacknowledged operations after every reconnect, so closing the connection on a failing operation would cause an endless cycle of reconnects and resends.

## Permissions and device roles

Permissions decide what a connection or request may do; the role only decides the interface layout.

### Request sources

Requests from this machine have every permission, and any web page open in the Mac's browser can send requests to `127.0.0.1`. To tell the whiteboard's own pages from other sites, every HTTP request and WebSocket handshake is checked first; a request that fails gets 403:

| Header | Rule | Prevents |
| --- | --- | --- |
| `Origin` | Requests without it are handled as before (they do not come from a web page); when present, it must be the server's own origin or on the allow list; `null` is always refused. | Scripts on other pages connecting to `/ws` or POSTing to `/api/…`. Browsers always send `Origin` with both. |
| `Host` | Must be an IP address, `localhost`, `*.local`, this machine's host name, or on the allow list (in the whiteboard app, `allowed_hosts` in the config file). | DNS rebinding: once a malicious domain resolves to 127.0.0.1, its page is same-origin with the server, and only `Host` still carries that domain. |

### Identity and policy (inksync)

Every inksync connection has an identity (`Principal`: `id`, `local`, `address`, `attrs`), decided by the host's `authenticate(request)` when the connection is made. For each action the server asks the policy (`Policy`):

| Method | Used for |
| --- | --- |
| `can_open`, `can_create`, `create_limit` | Opening and creating boards (`hello`, `open`, and an `op` for a board other than the current one) |
| `can_deliver_late` | Late ink for a board that `can_open` refuses, asked only if the device opened it within 30 days (see [Operations](#operations)) |
| `can_write` | `add`, `restore`, `remove`, `mask`, `tag`, `live` |
| `can_clear` | `clear` |
| `can_edit_meta`, `protected_data_keys` | `meta` |
| `can_unlock` | `unlock` |

The results are sent to the client in snapshots (`caps`); when the policy's inputs change, the server sends a `caps` message. Interface: [packages/inksync/README.md](../packages/inksync/README.md).

### The whiteboard app's permissions

The whiteboard app maps four permissions onto this policy (user space):

| Permission | Interface label | Allows |
| --- | --- | --- |
| `manage` | “管理白板” (Manage boards) | Opening boards other than the current one; the extension messages `sel`, `newboard`, `delboard`, `duplicate`, `restore`, `purge`, `emptytrash`, `rename`, `folder`, `order`, `newfolder`, `delfolder`, `renamefolder`; `unlock`; `GET /api/info`, `GET /api/boards`, `GET /api/spaces/{app}/boards`, `GET`/`POST /api/thumb/{board}`, `POST /api/doc`, the `/api/doc/stage` routes, `POST /api/board/{board}/pages` |
| `settings` | “设置白板” (Board settings) | `meta` operation |
| `clear` | “清空白板” (Clear board) | `clear` operation |
| `export` | “导出白板” (Export board) | `GET`/`POST /api/export/{board}`, `GET /api/export/{board}/pages` |

Writing on the current board (`add`, `restore`, `remove`, `mask`, `live`) needs no permission. Folders, document originals and the trash mark can change only through the extension messages (`protected_data_keys` holds `folder`, `doc`, `app` and `trashed`).

Without `manage`, a connection sees only its own board: `boards` in snapshots and `boards` messages contains just that board, and `folders` is empty. `GET /api/doc/{board}/{page}` for a board other than the current one also needs `manage`.

### Granting permissions

Permissions are derived from the TCP connection (`netinfo.is_local_request`), not from `role` or `?role=`, which the client chooses freely.

| Peer | Permissions |
| --- | --- |
| This machine: a loopback address, the Mac's LAN address, or a peer address equal to the address the server accepted the connection on (any interface, IPv4 or IPv6) | All four |
| A request with `X-Forwarded-For` or `Forwarded` | Treated as another device, even from loopback: it came through a proxy |
| Any other device | Only those enabled on the Mac in “白板设置” (Board settings); none by default |
| Address unknown | None |

- The setting is stored in `config.json` as `remote_permissions`.
- A changed setting applies at once: the server recomputes the identity of every open connection from its stored request, and sends `caps`, `{"t":"perms","perms":[…]}` and an updated `boards` message to connections whose permissions changed; the page shows or hides its entries accordingly.
- The page also receives its permission list in `data-perms` on `<html>` when it loads. The client uses it only to hide entries; the server enforces permissions.
- Checking for updates and choosing the storage directory use the local pywebview interface and are not available to other devices.

### Device roles

The role (`mac` or `ipad`) selects the interface layout.

| Step | Rule |
| --- | --- |
| 1. URL parameter | `?role=mac` or `?role=ipad` has the highest priority. The Mac window (pywebview) uses `?role=mac`. |
| 2. Touch check | `navigator.maxTouchPoints > 1` selects `ipad` (iPadOS Safari reports a Mac user agent by default). |
| 3. Server hint | The server writes `data-role` into the page: `ipad` if the User-Agent contains `iPad`, `iPhone` or `iPod`, otherwise `mac`. |

## HTTP endpoints

| Method | Path | Permission | Purpose |
| --- | --- | --- | --- |
| GET | `/` | — | Application page with `data-role`, `data-perms` and `data-build` |
| GET | `/ws` | — | WebSocket |
| GET | `/static/...` | — | The whiteboard app's front-end files, `Cache-Control: no-cache` |
| GET | `/inksync/...` | — | The handwriting pad's front-end files (inksync's `serve_sdk`), entry `/inksync/inkpad.js`; `/inksync/version.js` is generated by the server with the build number. `Cache-Control: no-cache` |
| GET | `/profile.mobileconfig?host=<host>` | — | iPad configuration profile (Web Clip) |
| GET | `/icon.png` | — | 180 px app icon |
| GET | `/api/qr?text=<text>` | — | QR code of `text` as SVG, for the connect popover on the Mac |
| GET | `/ipad?host=<host>` | — | iPad shell install page, see [ipad-shell.md](ipad-shell.md) |
| GET | `/ipad/version` | — | Version of the iPad shell bundled with this Mac |
| GET | `/ipad/Whiteboard.ipa` | — | iPad shell package; 404 if not bundled |
| GET | `/api/info` | `manage` | `build`, `hostname`, `port`, `urls`, `data_dir`, `current`, `clients` (`id`, `role` (device type), `since`) |
| GET | `/api/boards` | `manage` | `boards` (including boards in the trash), `folders`, `current` |
| GET | `/api/thumb/{board}` | `manage` | Thumbnail PNG. Without an uploaded thumbnail: the first page of a document board, otherwise a blank PNG. |
| POST | `/api/thumb/{board}` | `manage` | Upload a thumbnail. Body: PNG, at most 512 KB. |
| POST | `/api/debug` | — | Client diagnostics written to the server log. Body: JSON object; the first 20 keys, up to 1000 characters. |
| POST | `/api/recording` | — | Save an input recording to `recordings/`. Body: JSON object with an `events` array, at most 32 MB. The newest 50 files, up to 256 MB in total, are kept. See [recording.md](recording.md). |
| POST | `/api/doc?name=<file name>&folder=<folder>` | `manage` | Create a document board from a PDF or image. Body: the file, at most 256 MB. |
| GET | `/api/doc/{board}/{page}?w=<width>` | — for the current board, `manage` otherwise | Rendered page image; `page` is a page of the original |
| GET | `/api/doc/{board}/original` | — for the current board, `manage` otherwise | The original PDF or image, unchanged, as `application/octet-stream` |
| POST | `/api/doc/stage?name=<file name>` | `manage` | Keep a PDF for the import dialog without creating a board. Body: the file, at most 256 MB. |
| GET | `/api/doc/stage/{stage}/{page}?w=<width>` | `manage` | Thumbnail of a page of a staged PDF |
| POST | `/api/doc/stage/{stage}` | `manage` | Create a document board from chosen pages of a staged PDF |
| DELETE | `/api/doc/stage/{stage}` | `manage` | Drop a staged PDF (import cancelled) |
| POST | `/api/board/{board}/pages` | `manage` | Insert or delete a blank page on a document board |
| POST | `/api/pictures?client=<client id>&src=<name>` | connected device | Upload a picture for a board. Body: the picture file, at most 64 MB |
| GET | `/api/pictures/{src}?w=<longer side>` | — | A picture scaled down for the screen; the name is the key, see below |
| GET | `/api/apps` | — | `apps` (installed app names), `ipad_home` |
| GET | `/api/spaces/{app}/boards?offset=&limit=` | `manage` | Boards in an app's space: `boards` (metadata, newest `updated` first) and `total`. `limit` is 1–500, default 100. 404 if the app does not exist. |
| GET | `/apps/{app}/{path}` | — | Static files of an installed app; a directory returns its `index.html`. See [embed.md](embed.md). |
| GET | `/sdk/inkpad.js` | — | The 1.0.1 address; redirects to `/inksync/inkpad.js`. |
| GET | `/api/export/{board}` | `export` | Document board with ink merged into the original. With `?format=`: paged export, see [Paged export](#paged-export) |
| POST | `/api/export/{board}` | `export` | Paged export of any board: selected pages as PDF, a ZIP of PNG files, or one PNG; the whole board on one page; or the board file itself (`.wbz`). See [Paged export](#paged-export). |
| GET | `/api/export/{board}/pages?paper=<paper>` | `export` | Automatic page frames of a board and the whole-board page, for previewing an export |
| GET | `/sketch` | — | The sketch page; see [sketch.md](sketch.md). |
| POST | `/api/sketch` | `manage` | Start or continue a sketch: when there is no sketch board `sketch`, create a blank temporary board, and switch following connections to it. Response: `{"board": <meta>, "id": "sketch"}`. |
| DELETE | `/api/sketch` | `manage` | End the sketch: discard the sketch board; following connections still on it return to the current board, other connections receive `deleted`. Response: `{"ended": <boolean>}`. |
| POST | `/api/feedback?client=<client>` | connected device | Submit a feedback report. See [Feedback](#feedback). |
| GET | `/api/feedback` | this Mac | Reports that have not been delivered yet |
| GET | `/api/feedback/{id}?client=<client>` | connected device | State of one report |
| GET | `/api/feedback/log?client=<client>` | connected device | The last 30 minutes of the Mac log, as text |
| POST | `/api/feedback/screen` | this Mac | Picture of the Mac window |
| POST | `/api/feedback/login` | this Mac | Start a GitHub login |

A missing permission returns `403`. "This Mac" means that no permission opens the endpoint to other devices. "Connected device" means that `client` is the client ID of a WebSocket connection that is open now and comes from the same address; requests from this Mac are always accepted.

### Endpoint details

| Endpoint | Details |
| --- | --- |
| `POST /api/thumb/{board}` | `404` for an unknown board; `400` if the body is not PNG. |
| `GET /api/qr` | `Content-Type: image/svg+xml`. Error correction level M, a quiet zone of 2 modules, dark modules `#1C1C1E`, transparent background. The `<svg>` has a `viewBox` and no `width` or `height`, so CSS sets its size. `400` if `text` is missing, empty, longer than 1024 characters or does not fit in a QR code. Rendered with segno. |
| `POST /api/doc` | The file name can also be sent in the `X-Filename` header. `folder` is optional and applies only if the folder exists. The body is read in 64 KB chunks until the end (`StreamReader.read(n)` returns at most `n` bytes). `413` over the limit, `400` for unsupported or unreadable files. Response: `{"board": <meta>}`. The server then sends `switch` to every following connection. |
| `POST /api/doc/stage` | Same body rules and errors as `POST /api/doc`. Response: `{"stage", "name", "type", "total", "pages"}`: `total` is the page count of the PDF, `pages` the `[width, height]` of the first 5000 pages. Staged files live in `docs/staging/`, are dropped after an hour without a board, and are cleared when the server starts. |
| `POST /api/doc/stage/{stage}` | Body: `{"pages": [original page indexes from 0], "blanks": bool, "folder": "…"}`. With `blanks`, every chosen page is followed by a blank page of the same size. At most 400 board pages. `400` when the stage is unknown or expired, or the pages are bad. Response: `{"board": <meta>}`; the server then sends `switch` to every following connection. |
| `POST /api/board/{board}/pages` | Body: `{"action": "insert-after" \| "insert-before" \| "delete", "page": <board page index>}`. A blank page takes the size of the page it is inserted next to; `delete` only deletes blank pages and drops their ink. Later strokes move by the page height plus the gap. The board's meta and strokes are replaced with a new `epoch`, so every connection on the board gets `open` with `reply: "switch"` and clears its undo history. `400` for a bad action or page, at the 400-page limit, or on a board that is not a document board. Response: `{"board": <meta>}`. |
| `GET /api/doc/{board}/{page}` | `w` defaults to 1200 and is clamped to 160–2600. PDF pages and opaque images return JPEG (quality 82); images with transparency return PNG. `v` is the version of the drawing (`DOC_RENDER` in `whiteboard/models.py`) and is not read. `ETag` is `"<board>-<page>-<width>-<version>"`; a matching `If-None-Match` returns `304`. `Cache-Control: private, max-age=31536000, immutable`, because the original never changes and a new version changes the address. `404` if the board is not a document board, the original is missing, or the page is out of range. |
| `GET /api/export/{board}` | Without `format`: document boards only (`404` otherwise). `Content-Type: application/octet-stream`, `Content-Disposition: attachment; filename*=UTF-8''<name>`, `Cache-Control: no-store`. File name: `<original name>-批注<ext>`. |
| `POST /api/pictures` | The body is the picture file. `src` is optional: the name computed by the page; if it does not match the received content, the reply is `400` (incomplete). `422` for a picture that cannot be used (unsupported format, damaged, more than 120 million pixels), with a reason in the body that can be shown to the user; `413` above 64 MB; `507` if it cannot be stored or would leave less than 200 MB free on the disk; `408` if the body stops for 60 seconds; `503` if the app is too busy or closing. The body is read only when its turn comes: one at a time for each device, two in all. Response: `{"src", "width", "height"}`; this size is the one that counts. The server then sends `picture` to the connections showing the picture. |
| `GET /api/pictures/{src}` | `w` is the length of the longer side in pixels, 4096 by default and clamped to 64–4096; never larger than the original. A picture longer than 4:3 gets as many pixels as a 4:3 picture with that longer side, up to 16,384 pixels on its longer side, so a long screenshot stays readable. The picture is upright, and an animation is its first frame. PNG if it has transparency, otherwise PNG or JPEG. `Cache-Control: private, max-age=31536000, immutable`. `404` if the file is missing and `422` if it cannot be read, neither of them cached. No permission is checked: `src` is a digest of the content and cannot be guessed. It is given only to devices that can see the board, with the content, an exported board file or a `picture` message, and logs keep only its first eight digits. |
| `POST /api/recording` | Saved as `recordings/<YYYYmmdd-HHMMSS>[-<name>].json`; `name` keeps letters, digits, `-` and `_`, up to 40 characters. Response: `{"ok": true, "path": ..., "events": <count>}`. |

- Pictures: a page puts the picture on the board first (an `add` operation) and then uploads the file. Both are kept on the device until they arrive, so neither losing the connection nor closing the page loses them, and they are sent after reconnecting. A picture whose size the page cannot tell for sure goes the other way round: HEIC, and pictures whose orientation is written in XMP or in a PNG or WebP, where browsers differ. It is uploaded first, and the page uses `src`, `width` and `height` from the response. Only `422` and `413` mean that the picture is refused; after any other failure the page uploads again later. Uploading twice does no harm. If the size in the response differs from the one used on the board, the page corrects it with an `update`.
- The `src` of page image layers contains `{w}`, and the front end requests only the widths 640, 1024, 1600 and 2400 (see [format.md](format.md#meta-fields)), so the browser cache stays valid for a long time.
- In messages to pages (`board`, `meta` operations), the server adds `&v=<version>` to the page image addresses of PDF boards, so that every device fetches new images after an update that draws pages differently. The version is not in board files, in the `boards` list or in responses of the HTTP API; the server removes it from `layers` that a client sends. 1.0.x pages build the address themselves, without `v`.
- At most 2 pages of one original render at the same time (`RENDER_LIMIT`), and at most 4 pages of all originals together (`RENDER_TOTAL`, both in `whiteboard/routes/docs.py`).
- pdfium runs only in child processes (`whiteboard/docworker.py`), which `whiteboard/docproc.py` starts and supervises, so a damaged PDF cannot make the application quit. pdfium is not thread-safe: in each child process a single thread calls it, one request at a time. Normally there is one child process; another one starts when it has been busy for more than 1 second while other calls are waiting, up to 3. Calls for the same page run one after another, and one original uses at most 2 child processes. A child process that has been idle for 10 minutes exits. A child process that exited or was ended by the system while idle is replaced, and the call waiting for it completes normally.
- One step may take 90 seconds (300 seconds for an export, 10 seconds for measuring text sizes); the time starts again with each page. A child process may use half of the physical memory, but at least 1.5 GB and at most 3 GB. Exceeding either limit ends the child process. The log records the file, the page and the reason.
  - Crash: the page is retried once at once in a new process; after two failures it is not tried again until the application restarts or the file changes.
  - Memory limit: after two failures, the same page is not tried again at the same or a higher resolution. Lower resolutions are not affected.
  - Time limit while displaying a page: the page is tried again after 1 minute, then after 4 and 16 minutes, and at most 1 hour; a successful rendering starts the count again. After 3 pages of one original have exceeded the limit, the limit for displaying its pages is 15 seconds for 5 minutes, or until one of its pages renders. Exports and text size measurements that take too long do not count, and the shorter limit does not apply to them.
  - On failure, `GET /api/doc/{board}/{page}` returns `404`, and import and export return `400`. The body names the page: `PDF 第 N 页读不出来，可能已损坏` for a crash, `PDF 第 N 页太复杂，没有在时限内画完，可以过一会儿再试` for the time limit, and `PDF 第 N 页要用的内存太多，可以换低一些的清晰度再试` for the memory limit in a PNG export.
- The page triggers downloads with an `<a download>` link, never by assigning `location.href`. In the iPad shell (WKWebView), assigning `location.href` navigates away and closes the WebSocket; see [ipad-shell.md](ipad-shell.md).

### Pairing and sync

A paired iPad has a library of its own and syncs it with the Mac's library through the endpoints below. The iPad does the merging (`kernel/src/peer.rs`); the Mac only hands out content that is saved in its files, and saves each batch of changes as a whole.

Pairing uses a one-time code: a panel on the Mac shows a QR code and six digits, and the iPad sends one of them back in exchange for a key. A code expires after 5 minutes, after one use, when the panel closes, or after five wrong entries of the digits. The Mac keeps only a digest of the key. Every later request carries `Authorization: Whiteboard <device>.<key>`. A paired device is not subject to the [permissions](#the-whiteboard-apps-permissions); after the pairing is removed it receives `401` with `{"library": <id of the library>}`. Only an answer with the id from the pairing means that the pairing was removed.

| Method | Path | Permission | Purpose |
| --- | --- | --- | --- |
| POST | `/api/pair/ask` | — | Asks the Mac to show the pairing panel, at most once a minute. Returns `name`, `library`, `protocol`, `version` and `shown` |
| POST | `/api/pair` | — | Exchanges a code for a key. Body: `code`, `device`, `name`, `protocol`; the response contains `key`. Returns `403` with the `reason` `wrong` or `over` for a wrong or expired code, and `409` for a different protocol version |
| POST | `/api/pair/leave` | paired device | Ends its own pairing |
| POST | `/api/pair/code` | this Mac | Creates a new code |
| DELETE | `/api/pair/code/{code id}` | this Mac | Cancels a code |
| GET | `/api/pair/devices` | this Mac | Paired devices: `id`, `name`, `synced` |
| POST, DELETE | `/api/pair/devices/{device}` | this Mac | Renames; removes |
| GET | `/api/sync` | paired device | `library` (ID of the library), `protocol`, `boards` (board ID to file stamp) and `purged` (boards deleted for good) |
| GET | `/api/sync/{board}` | paired device | One line of JSON (`stamp`, `marks`, `cids`), then the board file |
| POST | `/api/sync/{board}` | paired device | Applies a batch: `cid`, `base`, `pages`, `remove`, `put`, `meta`, `cids`, or `delete` |
| PUT | `/api/sync/{board}` | paired device | Sends a whole board the Mac does not have |
| GET, PUT | `/api/sync/file/{name}` | paired device | Originals (`doc-<board>`) and pictures (by picture name) |

- `base` is the file the iPad has seen. If the file has changed since, the Mac returns `409` and the iPad starts again.
- A batch is applied completely or not at all. Its ID is saved in the same file as the content, so an iPad that received no answer can tell whether the batch was applied.
- If a picture or an original is missing, the Mac returns `424` with `missing`; the iPad sends the files and repeats the request. Files that neither side has are listed in `?without=`, and the content is accepted without them.
- The Mac returns `423` for a board it could not read completely and `507` when it cannot save.
- When a following `hello` carries `lead: true`, its `board` becomes the current board: a device that leaves its own library and connects to the Mac takes the Mac to the board it is showing.

### Feedback

Implemented in `whiteboard/routes/feedback.py`, `whiteboard/feedback.py` (storage and retries) and `whiteboard/ghsend.py` (delivery with the `gh` that is logged in on the Mac).

- `POST /api/feedback`: the body is `multipart/form-data` with `meta` (JSON) and optionally `screen` (PNG, at most 20 MB). `meta` has `id` (8–64 letters, digits and `-`, made by the page once per report), `text` (at most 20,000 characters), `log` (`false` leaves the log out), `device` (`model`, `os`, `shell`, all optional strings) and, for a report written while offline, `submitted_at` and `sent_at` (milliseconds on the device's own clock, always together). The log covers the 30 minutes before the report was submitted. The response, `{"id", "state"}`, is sent once the report is on disk. Submitting the same `id` again changes nothing and returns the current state. Errors: `400`, `413`, and `{"error": …}` with `507` (`full`), `500` (`unwritable`) or `429` (`too-many`) when the report was not stored.
- `state` is `sending`, `network` (waiting for the network or for GitHub), `login` (waiting for a GitHub login) or `sent`.
- `GET /api/feedback` returns `{"items": [{"id", "state", "title", "source", "submitted_at"}]}`, oldest first. `title` is the first line of the text; `source` is `mac`, `ipad` or `browser`.
- `GET /api/feedback/{id}` returns `{"id", "state"}`, or `404` for an unknown report.
- `GET /api/feedback/log` also takes `model`, `os` and `shell`. The text starts with the version, device and a summary of the board, then an empty line.
- `POST /api/feedback/screen` returns a PNG, or `204` when there is no window to capture.
- `POST /api/feedback/login` returns `{"code", "url"}`: the one-time code and the page where the user enters it. While a login is waiting, it returns the same code. `503` with `{"error": "no-gh"}` or `{"error": "network"}` if the login cannot start.

### Paged export

`POST /api/export/{board}` exports selected pages of any board. The pages are page frames: rectangles in board coordinates, each printed on its own sheet of paper. The implementation is `whiteboard/export.py`; the automatic page frames come from `whiteboard/pagination.py`.

Request body (JSON):

| Key | Values | Default |
| --- | --- | --- |
| `format` | `pdf`; `zip` (one PNG per page); `png` (exactly one selected page); `wbz` (the board file itself, see [Board file](#board-file); the other keys are ignored) | Required |
| `frames` | `"auto"`; `"whole"` (one page holding all ink, see [Whole board](#whole-board)); or a list of 1–400 page frames `{x, y, w, h, paper?, margin?}`. `paper` is a paper name or `[width, height]` in pt; without it the requested paper is used, turned to the shape of the frame. `margin` is 0–144 pt. Document boards accept only `"auto"`. | `"auto"` |
| `select` | Page indices counted from 0. Duplicates are removed and the pages are exported in page order. | All pages |
| `dpi` | PNG resolution, 36–600. A page above 40 million pixels is rendered at a lower resolution. | 144; an image document keeps its original resolution |
| `paper` | `a4`, `letter`, `content` (each page's paper is its frame plus the margin, at scale 1), or `[width, height]` in pt (72–14400) | `a4` |
| `background` | Draw the paper color and the background pattern (grid, lines or dots) | `true` |

Example:

```json
{"format": "pdf", "select": [1, 3]}
{"format": "zip", "frames": [{"x": -300, "y": -200, "w": 770, "h": 523}], "dpi": 300}
{"format": "png", "frames": "whole", "dpi": 144}
{"format": "wbz"}
```

`GET /api/export/{board}?format=pdf&select=1,3&dpi=144&paper=a4&background=0` takes the same options as query parameters, so a download link can use it. `frames` can only be `auto` or `whole` there (`&frames=whole`); `?format=wbz` downloads the board file.

Response: `Content-Type` `application/pdf`, `application/zip`, `image/png` or `application/octet-stream` (`wbz`); `Content-Disposition: attachment; filename*=UTF-8''<name>`; `Cache-Control: no-store`. PNG and ZIP responses also have `X-Export-Dpi`: the resolution actually used, the lowest over the pages; it is below the requested `dpi` when a page was over the pixel limit. `400` for an invalid request (the text gives the reason), `404` for an unknown board or a missing original.

| Board | File name |
| --- | --- |
| Document board | `<original name>-批注.pdf`, `.zip`, `-NN.png` |
| Other boards | `<board name>.pdf` (`whiteboard-<date>` when unnamed), `.zip`, `-NN.png` |
| Board file (`wbz`), any board | `<board name>.wbz` |

Files in a ZIP are named `<name>-NN.png`, where `NN` is the page number counted from 1 with at least two digits, so that they sort in page order. A single PNG of a board with one page has no number.

How a page is drawn:

| Board | Page |
| --- | --- |
| Infinite board, note board | A new sheet of the requested paper. The frame is scaled to fit the area inside a 36 pt margin, centered horizontally and aligned to the top. Ink outside the frame is not drawn. Ink is vector in the PDF and uses the same outline as the screen. |
| Document board, PDF original | The original page with the ink appended (`docs.export_pdf`); unselected pages are removed. A PNG is the page rendered by pdfium with the ink drawn on it. |
| Document board, image original | A PDF page the size of the image (1 pixel = 1 pt) with the image embedded (a JPEG unchanged) and vector ink, or a PNG. |

One board unit is printed as 1 pt, as on document boards: a page at scale 1 shows the ink at the size seen at 100% zoom.

`GET /api/export/{board}/pages?paper=a4` returns the automatic page frames:

```json
{"board": "49b773c7c7c2", "kind": "board", "paper": [595.28, 841.89], "margin": 36.0,
 "pages": [{"x": -288.3, "y": -241.7, "w": 769.89, "h": 523.28, "paper": [841.89, 595.28]}],
 "whole": {"x": -282, "y": -236, "w": 758, "h": 512, "paper": [830.0, 584.0], "margin": 36.0}}
```

`paper` in each page is the sheet with its orientation. With `paper=content` the top-level `paper` is `"content"` and every page has its own size. Pages of document boards also have `"margin": 0`. `whole` is the page that `"frames": "whole"` exports (`null` for document boards).

Automatic page frames:

| Board | Rule |
| --- | --- |
| Infinite board | Read as one column from top to bottom. Each page starts at the next ink below the previous page, is as wide as the ink in its own stretch of the board plus 12 units on each side (at least the content width of the sheet), and has the height-to-width ratio of a portrait sheet. A page ends in the middle of the lowest blank band within its last 40%, or at its full height when there is none. With `paper=content` each page's `paper` is its frame plus the margin at scale 1 (at most 14400 pt a side). An empty board has one page centered on the origin. |
| Note board | The page width is the note width, on portrait paper. Each page ends at the paper length, or in the middle of the lowest blank line within the last quarter of the page. The last page is a full sheet. |
| Document board | One page per page of the original, on paper of the original page size, without margin. |

#### Whole board

`"frames": "whole"` exports the board without pagination: one page whose frame is the bounding box of all ink (each stroke widened by half its width, rounded out to whole units) and whose paper is that box plus a 36 pt margin on every side, at scale 1. A note board's frame spans at least the full note width. An empty board gives the same single sheet as automatic pagination. Document boards answer `400`.

| Format | Result |
| --- | --- |
| `pdf` | One page of that size. A side longer than 14400 pt (the largest page PDF readers open) shrinks the whole page, margin included, to 14400 pt. |
| `png` | One image of the page at `dpi`. Over 40 million pixels the resolution is lowered to fit, and `X-Export-Dpi` gives the resolution used. |
| `zip` | A ZIP with that one PNG. |

On a large page the background pattern gets coarser so it stays readable: grid lines at least 10 pt apart on paper and 8 pixels apart in a PNG, and at most 40,000 dots.

#### Board file

`"format": "wbz"` (or `GET ?format=wbz`) returns the board's `.wbz` file unchanged, for example to send a board to the developer. The server first saves the board's unsaved changes (the same save as autosave and quit), so the file holds the board as it is now. A board that could not be read completely and is open read-only is never saved over; the download is the file as it is on disk. The sketch board is not saved and has no file (`404`).

Pictures on the board travel in the file's `pictures` entry; see [format.md](format.md#picture-files). A file without pictures is the same as on disk.

The file of a document board does not contain the original. Opening it elsewhere imports it as a new board only when the original is in a `docs/` folder next to the file or one level up, named `<old board id>.<extension>` (see “Opening files from Finder” in the README).

## mDNS and Bonjour

iPads reach the Mac at `<host name>.local`; the application can also register two DNS-SD services.

| Service | Purpose | Default | Implementation | Command-line options |
| --- | --- | --- | --- | --- |
| `.local` host name | Address of the Mac | Always | Published by macOS mDNSResponder; the application does not take part | — |
| `_http._tcp` (name “Whiteboard”, TXT `path=/`) | Generic service discovery | Off on macOS, on elsewhere | zeroconf asynchronous API (`netinfo.MDNSAdvertiser`) | `--mdns` forces on, `--no-mdns` forces off |
| `_whiteboard._tcp` | iPad shell finds the Mac | On on macOS, off elsewhere | macOS: `DNSServiceRegister` through the system mDNSResponder; elsewhere: zeroconf (`netinfo.BonjourService`) | `--no-bonjour` turns off |

`_whiteboard._tcp` TXT record:

| Key | Value |
| --- | --- |
| `host` | `<host name>.local` |
| `port` | Actual listening port |
| `version` | Application version |
| `name` | Computer name |
| `source` | Service name, `whiteboard` for the whiteboard app. When the iPad shell's “来源” (Source) is `@<name>`, it connects only to services with that name. |
| `path` | The page the shell opens after connecting |
| `library` | ID of the library, see [Pairing and sync](#pairing-and-sync). A paired iPad uses it to recognize the Mac after its host name changes |

Other projects register the same kind of service with `inksync.netinfo.advertise(app, port, source, path)`.

Registration rules:

- Registration runs as a background task after the HTTP server is ready, with a 5 s timeout (`netinfo.REGISTER_TIMEOUT`). Any failure is logged and does not affect the server.
- zeroconf must be used through its asynchronous API. The synchronous API blocks the asyncio event loop, raises `EventLoopBlocked` and delays server startup until it times out.
- zeroconf is not used on macOS, because it would start a second mDNS responder beside the system one.

## 1.0.x pages

1.0.x pages still open during an upgrade (a `hello` without `v`) keep working in the whiteboard app 1.1's user space until they are reloaded.

| A 1.0.x page sends | 1.1 does |
| --- | --- |
| `hello` without `v` | Treated as `follow: true`; the current board is opened. |
| `hello` with `pin` (the 1.0.1 embedded pad) | `{"t":"error","reason":"pin"}`: app boards are now separate spaces, and the 1.0.1 embedding interface has no users. |
| `op` without `board` | Applied to the connection's current board. |

Messages to 1.0.x pages are converted back to the 1.0.x form: boards in the trash are left out of `boards`; snapshots carry `role`; metadata (including in `op` and `ack`) is converted back to `kind`, `folder`, `doc`, `underlay` and a string `background`; `ack` has no `board` or `rejected`; `locked` becomes a full `switch`; `caps` and `deleted` are not sent.

After a server upgrade, 1.1 pages receive the `outdated` event (the front end's build differs from `server.build` in the snapshot). The whiteboard app then reloads the page when no stroke is in progress, once per build. This compatibility is removed in 2.1.
