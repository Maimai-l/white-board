English | [简体中文](ipad-shell.zh-CN.md)

# iPad Shell

The iPad shell is an optional native iPad app. It loads the board page from the Mac in a WKWebView and forwards UIKit Apple Pencil samples to that page.

This document specifies phase 1 of the shell: its features, the interface between the shell and the web page, the build and distribution process, and the acceptance criteria. For phase 2 it lists only the start condition and the basic requirements.

## 1. Goals

On iPad, the Apple Pencil input that the web page receives has the same quality as the input of a native app. Other devices continue to use the browser, with no change in features.

### 1.1 Input quality in Safari and in UIKit

Safari delivers fewer, coarser Pencil samples than UIKit on the same iPad.

| Property | Safari (web page) | Native (UIKit) |
|---|---|---|
| Samples per second | about 120 | 240 to 244 |
| New (non-repeated) positions per second | about 60 | 147 to 240 |
| Coordinate precision | integer CSS pixels | fractional, from `preciseLocation(in:)` |
| Timestamp precision | integer milliseconds | `UITouch.timestamp`, seconds, fractional |
| Predicted samples | none | `predictedTouches(for:)` |

Data sources: Safari figures come from the board recording `20260927-181756.json`; native figures come from four InkProbe sessions (`20260924-*.zip` on the `inkprobe-data` branch). Both were taken on the same iPad.

On the same Safari input, the smoothing algorithms of Google Ink, ink-stroke-modeler, Xournal++, Krita and the current implementation produce no visible difference, either in still images or in replay. With a mature smoothing algorithm, handwriting quality is therefore limited by the input data. This does not hold for every algorithm: the outline of 1.3.3 and 1.3.4 joined the points of Safari input with straight lines.

### 1.2 Principles

The shell provides input and platform services only; it contains no board logic. Stroke geometry, synchronization, erasing and the user interface all stay in the web page.

| Consequence | Detail |
|---|---|
| Safari stays fully functional | Safari access keeps every feature; only the input quality is lower. |
| Shell updates follow the Mac | The Mac app update brings a shell with the same page, and the shell installs it by itself (section 8.3). |

## 2. Prerequisites

The shell is installed with TrollStore and runs on a fixed range of iPadOS versions.

| Item | Requirement |
|---|---|
| Installation | Unsigned IPA installed with TrollStore. No Apple Developer account is needed. |
| Supported iPadOS (TrollStore) | 14.0 beta 2 to 16.6.1, 16.7 RC (20H18), and 17.0. Other 16.7.x releases and 17.0.1 or later are not supported. |
| Target iPad | Runs Safari 15.6, which is within the supported range. |
| Deployment target | iPadOS 15.0, the same as InkProbe (`ipad/project.yml`). |
| Device family | iPad only (`TARGETED_DEVICE_FAMILY = 2`). |

> **Warning**
> Do not upgrade the system on the target iPad. After an upgrade outside the supported range, new versions of the shell cannot be installed.

## 3. Architecture

The shell, the web page, the Mac server and CI each have one responsibility.

| Part | Responsibility |
|---|---|
| Shell (Swift, `ipad/`) | Opens the board page it carries in a WKWebView and passes requests and the connection on to the Mac (section 13); captures Pencil touches and forwards them to the page; suppresses system gestures that interfere with writing; checks for and installs shell updates. |
| Web page | Uses the samples forwarded by the shell as the Pencil input source; all other behavior is unchanged. |
| Mac server | Registers the Bonjour service; serves the install page, the shell version information and the IPA. |
| GitHub Actions | Builds the IPA and bundles it into the Mac app. |

Finger input does not pass through the shell. The web page handles it with pointer events, and the existing logic for panning, zooming, palm rejection and the finger drawing switch is unchanged.

The shell project is generated with XcodeGen, in the same way as InkProbe:

```sh
python3 ipad/make_icon.py        # generates the icon (the repository stores no binary files)
cd ipad && xcodegen generate
```

## 4. Shell features

### 4.1 Connecting to the Mac and loading the page

The shell finds the Mac without any manual entry of host name or port. It tries the following methods in order.

| Step | Method | Behavior |
|---|---|---|
| 1 | Saved address | If an address is saved on the device, the shell loads it directly. If loading fails or nothing arrives within 5 s (for example, the Mac is asleep, or its port moved to the next free port), the shell continues with step 2 and also asks this address again every few seconds. |
| 2 | Bonjour discovery | The shell browses for `_whiteboard._tcp` with `NWBrowser` (registration: section 8.4). One Mac found: the shell waits 1 s for further Macs, asks the Mac for a response and connects only if it answers (a Bonjour record stays around for a while after the Mac falls asleep). Several Macs found: the shell lists their names for the user to choose. No Mac within 5 s (2 s if the address of step 1 was just tried): the shell shows “找不到 Mac” (Mac not found). |
| 3 | One-tap link | The shell registers the URL scheme `whiteboard-shell`. On the install page (section 8.2) in Safari, “打开外壳” (Open shell) opens `whiteboard-shell://connect?host=<host>.local&port=<port>`. The shell saves the address and connects. This step covers networks where the router blocks Bonjour. |

The shell saves an address after the page finishes loading and uses it on the next launch. The host name accepts only letters, digits, `.` and `-`; the port must be 1 to 65535.

There are two ways to switch to another Mac:

| Entry point | Behavior |
|---|---|
| iOS Settings app, shell page, switch “重新查找 Mac” (Find Mac again) | On the next launch or return to the foreground, the shell forgets the saved address, resets the switch and starts Bonjour discovery. |
| Board page, panel under the connection icon at the top left, “换一台 Mac…” (Switch Mac); also under “连接” (Connection) in the library's settings. A paired iPad does not have it; remove the pairing first | The page sends `rediscover` to the shell (section 5.2). |

When the user asks to switch, the shell lists the Macs found even if there is only one, so that it does not reconnect to the same Mac automatically. While the board page is still loaded, the status page has a “取消” (Cancel) button the whole time, while searching, in the list and when nothing is found; it returns to the board.

The Settings app page of the shell also shows “版本” (Version) and “当前 Mac” (Current Mac; “未连接” when no Mac is saved).

#### Choosing a service by name

Besides the whiteboard, other projects can register the same Bonjour service (section 8.4), for example an exercise app named `qb`. Each service carries a name in the TXT field `source`; the whiteboard's name is `whiteboard`.

| Entry point | Behavior |
|---|---|
| iOS Settings app, shell page, field “来源” (Source) | `@qb` or `qb`: the shell connects only to services named `qb`. Empty: any service, as before. A saved address with another name is not used; on return to the foreground, the shell searches again if the current service has another name. |
| `whiteboard-shell://open?source=qb` | Sets “来源” to `@qb`, forgets the saved address and searches. |

| Services found | Result |
|---|---|
| One with the wanted name | Connects after 1 s, as above. |
| Several with the wanted name | Lists them. |
| None with the wanted name after 5 s, but others found | Lists all services found, so that the user can pick one. |
| None at all | Shows “找不到 Mac” (Mac not found). |

Names follow `^[a-z0-9-]{1,32}$`; a leading `@` is ignored. Services from other projects are listed as `@<name> · <computer name>（<host>:<port>）`.

Page loading:

- The shell carries the board page (section 13). For other services the page URL is `http://<host>.local:<port><path>`, where `path` comes from the TXT record and defaults to `/?role=ipad`. `role=ipad` makes the whiteboard server return the iPad interface (`detect_role` in `whiteboard/routes/pages.py`). The host and port come from the TXT record of the Bonjour service (section 8.4).
- Each load ignores the local cache. The shell keeps its own time limits: it stops loading when the first byte of the page does not arrive within 5 s, or when the page is not running 10 s after that. The second limit doubles after each timeout, up to 40 s, so that the page also loads on a very slow network. The limit of `WKWebView` is not usable: when the page has arrived but its scripts get no answer, it reports nothing for 60 s (measured on macOS 14.5).
- The status page disappears when the page finishes loading or sends the handshake (section 5.2).
- When loading fails or no Mac is found, the shell shows “找不到 Mac” (Mac not found) and a “重试” (Retry) button, and writes the reason to the log. It keeps browsing and asks the previous address every few seconds, and connects by itself when the Mac is back. Returning to the foreground tries again at once. If the shell has never connected to a Mac, the text explains step 3 instead.
- Once the page is open, the shell leaves the connection to it: the page reconnects by itself and stays writable while it is offline (docs/protocol.md). If the page reloads itself and the load fails, the previous page is still usable and the shell does not cover it.
- When a new page starts to arrive, the shell stops sending samples until the page completes the handshake again (section 5.2).
- When the web content process terminates (usually because of low memory while the shell is in the background), the shell shows “正在连接” (Connecting) and loads the same page again, with the limits and failure handling above.
- `ConnectionPlan.swift` decides each of these steps without touching the interface or the network. Its test cases are in `ipad/Tests/main.swift`; they run on the build machine before the shell is compiled (`preBuildScripts` in `ipad/project.yml`), or on any Mac with `sh ipad/Tests/run.sh`.
- Links with a scheme other than `http`, `https`, `about`, `blob` or `data` open in the system. `window.open` opens the URL in Safari.
- On iPadOS 16.4 or later, the WKWebView is inspectable (`isInspectable = true`).

`Info.plist` contains:

| Key | Value | Purpose |
|---|---|---|
| `NSAppTransportSecurity` → `NSAllowsLocalNetworking` | `true` | Allows loading http addresses on the local network. |
| `NSLocalNetworkUsageDescription` | description text | Required for local network access since iPadOS 14. |
| `NSBonjourServices` | `["_whiteboard._tcp"]` | Required for Bonjour browsing since iPadOS 14. |
| `CFBundleURLTypes` | scheme `whiteboard-shell` | One-tap link (step 3). |
| `LSApplicationQueriesSchemes` | `["apple-magnifier"]` | TrollStore install URL (section 8.3). |
| `UIRequiresFullScreen`, `UIStatusBarHidden` | `true` | Full-screen app without status bar. |

The WKWebView fills the screen; the page does not scroll or zoom:

```swift
scrollView.isScrollEnabled = false
scrollView.bounces = false
scrollView.minimumZoomScale = 1
scrollView.maximumZoomScale = 1
scrollView.contentInsetAdjustmentBehavior = .never
```

### 4.1.1 Exporting files

The shell handles export requests as downloads and hands the file to the system share sheet.

By default, WKWebView treats a link with a `download` attribute, or a `data:` or export URL assigned to `location.href`, as a navigation. The navigation replaces the board page, the WebSocket closes, and no file is saved. The shell therefore applies these rules:

| Condition | Decision |
|---|---|
| `navigationAction.shouldPerformDownload` is true | `.download` |
| Response header `Content-Disposition` contains `attachment` (document board export) | `.download` |
| `navigationResponse.canShowMIMEType` is false | `.download` |

`WKDownloadDelegate` saves each file in its own temporary directory `export-<UUID>`, so files with the same name do not overwrite each other. An empty suggested file name becomes `whiteboard`. After the download finishes, the shell presents `UIActivityViewController`, where the user saves the file to Files or shares it. A failed download shows the alert “导出失败” (Export failed).

Requirements for the web page: every download uses a link with a `download` attribute (`downloadURL` in `exporter.js`). PNG export converts the `data:` URL to a `blob:` URL before downloading.

### 4.2 Capturing Pencil input

The shell reads Pencil touches in the window's `sendEvent(_:)`, before any gesture recognizer sees them.

> **Note**
> A gesture recognizer attached to the WKWebView does not receive complete strokes: after the page calls `preventDefault`, WebKit's internal recognizers make it fail. See section 12, Q2.

Components (`ipad/Whiteboard/PencilCapture.swift`):

| Component | Role |
|---|---|
| `ShellWindow` (`UIWindow` subclass) | Overrides `sendEvent(_:)` and passes every event to `PencilTracker` before calling `super`. |
| `PencilTracker` | Reads Pencil touches, encodes the samples (section 5.1) and emits one batch per event. |
| `EstimateRecognizer` | Receives `touchesEstimatedPropertiesUpdated` only. Attached to the WKWebView's superview, not to the WKWebView. |

Sample capture rules:

- Only touches with `type == .pencil` are read.
- A touch is tracked only if it begins on the WKWebView or one of its subviews. Touches on the status overlay or alerts are ignored.
- Touch IDs are assigned by the shell, start at 1 and increase by 1 per touch.
- Real samples come from `event.coalescedTouches(for:)`:

  | Touch phase | Phases emitted |
  |---|---|
  | `began` | first sample `down`, the rest `move` |
  | `moved` | all samples `move` |
  | `ended` / `cancelled` | last sample `up` / `cancel`, the rest `move` |
  | `stationary` | no samples |

- Predicted samples come from `event.predictedTouches(for:)`. The most recent prediction is sent with every batch, including batches that carry only updates; it becomes `null` when no Pencil touch is active.
- Coordinates use `preciseLocation(in: webView)`; azimuth uses `azimuthAngle(in: webView)`. Non-finite numbers are sent as `0`.
- The fields of each sample are listed in section 5.1.
- One batch is sent per touch event and per estimate update callback. There is no fixed send interval. Empty batches are not sent.
- Batches are sent only while the handshake is active (section 5.2).

`EstimateRecognizer` settings:

| Setting | Value |
|---|---|
| `allowedTouchTypes` | `[.pencil]` |
| `cancelsTouchesInView`, `delaysTouchesBegan`, `delaysTouchesEnded` | `false` |
| `shouldRecognizeSimultaneouslyWith` | `true` for every recognizer |
| `shouldRequireFailureOf`, `canPrevent`, `canBePrevented` | `false` |
| State | Never recognizes; fails when all its touches end or are cancelled. |

If `EstimateRecognizer` fails early, only the force correction is lost; writing is not affected. The InkProbe file `TouchLogger.swift` implements the same reading logic.

### 4.3 Suppressing system gestures

The shell turns off system behaviors that interfere with writing, in addition to the web page's own measures.

The web page keeps its existing measures (`touch-action: none`, `preventDefault` on `touchstart`, and so on). The shell adds:

| Behavior | Measure |
|---|---|
| Scribble (handwriting to text in editable areas, iPadOS 14 and later) | `UIScribbleInteraction` on the WKWebView; `scribbleInteraction(_:shouldBeginAt:)` returns `false`. |
| Long-press menu and link preview | `allowsLinkPreview = false` |
| Data detectors | `dataDetectorTypes = []` |
| Back/forward swipe | `allowsBackForwardNavigationGestures = false` |
| Screen-edge system gestures | `preferredScreenEdgesDeferringSystemGestures = .all`: an edge swipe must be repeated before the system acts on it. |
| Status bar and home indicator | Hidden. |

Whether these measures are sufficient is checked with the items in section 9.2 (section 12, Q5).

### 4.4 Checking for and installing shell updates

See section 8.

## 5. Interface between the shell and the web page

The shell and the page exchange sample batches and handshake messages through `evaluateJavaScript` and a WebKit message handler.

### 5.1 Sample batches from the shell

The shell sends one batch with:

```js
window.whiteboardShell && window.whiteboardShell.receive(<JSON>)
```

Batch structure:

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

| Field | Meaning |
|---|---|
| `bridge` | Interface version (section 6). |
| `id` | Touch ID. Constant from pen down to pen up; assigned by the shell, starting at 1. |
| `ph` | `down`, `move`, `up` or `cancel`. |
| `k` | Always `real` (real sample). Predicted samples are in `pred`, never in `samples`. |
| `t` | `UITouch.timestamp`, in seconds. |
| `x`, `y` | `preciseLocation(in: webView)`, in points. With page zoom 1 and no scrolling, equal to the page's `clientX`, `clientY`. |
| `f`, `fmax` | `force`, `maximumPossibleForce`. |
| `alt` | `altitudeAngle`, in radians. 0 means the pen lies flat on the screen; π/2 means the pen is vertical. |
| `az` | `azimuthAngle(in: webView)`, in radians. |
| `est` | Names from `estimatedPropertiesExpectingUpdates`: any of `force`, `azimuth`, `altitude`, `location`. May be empty. |
| `ui` | `estimationUpdateIndex`; `null` when `est` is empty. |
| `pred` | Predicted samples for this batch, as `{id, samples}`; each sample has `t`, `x`, `y`, `f`, `fmax`, `alt`, `az`. Each batch replaces the previous prediction completely. `null` when there is no prediction. |
| `updates` | Estimated property updates received for this batch, each `{ui, f, alt, az}`. `ui` matches a previously sent sample. |

> **Note**
> The web page itself can create batches in the same format when a 0.9.43 shell stops delivering samples (`shell-fallback.js`, section 12, Q2). Such batches carry `fallback: true` or `orphan: true`, and their samples use `k: "safari"`. The shell never sends these fields. They appear in recordings.

### 5.2 Messages from the web page to the shell

The page sends messages with `window.webkit.messageHandlers.whiteboard.postMessage(<object>)`.

| Message | When | Shell action |
|---|---|---|
| `{"type": "hello", "bridge": [min, max]}` | On page startup (`connectShell` in `shell.js`) | Replies with the handshake result. |
| `{"type": "rediscover"}` | The user taps “换一台 Mac” (Switch Mac) in the connection status panel | Searches again and lists the Macs on the network (section 4.1). No reply. |
| `{"type": "pair"}` | The user taps “配对” (Pair) | Opens the camera to scan the code and asks the Mac to show it (section 13.10). No reply. |
| `{"type": "pairSync"}` / `{"type": "pairRemove"}` / `{"type": "pairDownloads", "on": true}` | The user taps “重试” (Retry), removes the pairing, or switches “自动下载 PDF” (Download PDFs automatically) | Syncs at once; forgets the pairing and tells the Mac; remembers whether to download. The result is in `window.whiteboardApp` (section 13.10). |
| `{"type": "scribbleOff"}` / `{"type": "scribbleOn"}` | `scribbleOff` when the page loads and when text editing ends; `scribbleOn` when a text box starts being edited | Turns Scribble off or on by removing or re-adding the `UIIndirectScribbleInteraction` that WebKit attaches to WKContentView. Writing with the Pencil then no longer brings up Scribble's 字 palette in the bottom-left corner, while handwriting into a text box being edited still works. Older shells ignore these. No reply. |
| `{"type": "socket", "id", "act": "open" / "send" / "close", "text"}` | When the page carried by the shell connects to the Mac (section 13.2) | Connects for the page and reports with `whiteboardApp.socket(id, "open" / "message" / "close", text)`. Accepted only from a `wbapp:` page. |
| `{"type": "keep", "text", "whole", "aside"}` | When the outbox changes (section 13.3) | Appends to the file; with `whole` replaces it, with `aside` keeps the old one under another name. If writing fails, calls `whiteboardApp.keepFailed(reason)`. Accepted only from a `wbapp:` page. |

The shell replies to `hello` with:

```js
window.whiteboardShell && window.whiteboardShell.hello({"shellVersion": "1.3.0", "bridge": 1, "active": true})
```

| `active` | Behavior |
|---|---|
| `true` | The shell starts sending samples. |
| `false` | The shell sends no samples; the page keeps using Safari's pointer events. |

The page switches to the shell source only if `active` is `true` and the reported `bridge` is within its own range. It then sets `document.documentElement.dataset.shell` to `active` (otherwise `inactive`). Outside the shell, `window.webkit.messageHandlers.whiteboard` does not exist and the page does nothing.

### 5.3 Time

The page uses `t` only for time differences between samples of the same stroke and never compares `t` with `performance.now()`.

Logic that depends on the current time (for example `PALM_GRACE`, which rejects palm touches for 500 ms after pen up) uses `performance.now()` at the moment the batch is received.

## 6. Interface version negotiation

The shell and the page agree on an integer interface version, `bridge`, during the handshake.

| Rule | Detail |
|---|---|
| Version number | `bridge` is an integer, currently `1` (`PencilTracker.bridge`). It increases by 1 only for an incompatible change to the interface format. |
| Shell version | Equal to the Mac version; both come from the same git tag. |
| Supported range | The page declares `[min, max]`: `SHELL_BRIDGE = [1, 1]` in `input.js`. `BRIDGE` in `whiteboard/ipadshell.py` must be equal (`tests/test_ipadshell.py::test_bridge_range_matches_the_web_page`); `/ipad/version` reports it. |
| In range | The shell replies `active: true`. |
| Out of range | The shell replies `active: false`, shows the alert “外壳需要更新” (The shell needs an update) once per run, and runs the update check (section 8.3). |
| Compatibility window | When the page raises `max`, it keeps support for the previous version until the next release. A shell that is one release behind the Mac therefore continues to work. |

## 7. Web page changes

### 7.1 Input source

`input.js` converts shell samples into pointer-like events, which then follow the same path as Safari's pointer events (`onDown`, `onMove`, `onUp`, `addSample`, `startErase`, and so on).

Conversion (`shellEvent` in `input.js`):

| Event property | Value |
|---|---|
| `clientX`, `clientY` | `x`, `y` |
| `pressure` | `f / fmax`, clamped to 0–1; 0 when `fmax` is not positive |
| `tiltX`, `tiltY` | 0 (`penAltitude` then reads `altitudeAngle`) |
| `altitudeAngle` | `alt`; π/2 when missing |
| `azimuthAngle` | `az` |
| `timeStamp` | `t × 1000` (milliseconds, fractional) |
| `pointerId` | `1000000 + id` (kept apart from browser pointer IDs) |
| `pointerType` | `pen` |
| `fromShell` | `true` |

Rules:

- While the shell is `active`, Safari's `pointerType === "pen"` events on `#stage` do not draw. They still update the palm rejection timer, provide the reference for the coordinate deviation (section 7.4), and drive the fallback for 0.9.43 shells (section 12, Q2). Finger and mouse events are unchanged.
- On `down`, the page checks the point with `document.elementFromPoint`. If the element is not inside `#stage`, the whole stroke is ignored and the control handles its own click events. The Pencil can therefore tap toolbar and tool picker buttons.
- Predicted samples are drawn on the live layer only. They are never stored in the stroke or sent to other devices.
- In the shell the page is treated as an iPad: the tool picker is shown, and while it is not paired, the panel under the connection icon at the top left also has “配对” (Pair) and “换一台 Mac…” (Switch Mac), which need no permission. The “白板设置” (Board settings) button appears only with the settings permission, as in a browser.

### 7.2 Pressure

Shell pressure is `f / fmax`, without conversion.

In the four InkProbe sessions, the median of `force / maximumPossibleForce` is 0.017 to 0.084 and the 95th percentile is 0.129 to 0.398. Safari recordings report pressure between 0.007 and 0.125. The two are of the same magnitude, so Safari's pressure is assumed to be `force / maximumPossibleForce` (section 12, Q1).

The four sessions are eraser tests, not normal writing, so the assumption requires verification: write the same content in InkProbe and in the board (Safari) on the same iPad and compare the pressure distributions.

| Result | Action |
|---|---|
| Assumption holds | No conversion. The stroke format and the pressure curve (`PEN_KNEE`, `PEN_FLOOR`, `PEN_GAMMA` in `stroke.js`) stay unchanged. |
| Assumption fails | The input layer converts `f / fmax` to Safari's range before storing it. The stroke format stays unchanged; the conversion is derived from the comparison. |

Estimated property updates (phase 1):

- An update is applied only if its sample belongs to the stroke that is still being written. The page recomputes the point's pressure from the new `f` and `alt`, with the same tilt adjustment and smoothing as `addSample`, and then recomputes every later point in order.
- The `f` of a sample that is still waiting for its update is the force of about 6 samples earlier. Such samples use the last received `f` until their own update arrives. Changing a single point leaves a step in width between the corrected points and the later ones (the burrs in 1.3.2 and earlier).
- Updates that arrive after the stroke is committed are discarded and counted in the diagnostics line “抬笔后丢弃” (Discarded after lift).
- The table of pending updates is cleared when it exceeds 4096 entries.

Statistics from the four InkProbe sessions (80 Pencil strokes; 19,139 samples expecting updates, all of which received an update):

| Session | Updates | Arriving after pen up | Share | Update delay, median / 95th percentile | Force change of late updates (median `Δf / fmax`) |
|---|---|---|---|---|---|
| test1-calibr | 3862 | 128 | 3.3% | 25.4 / 39.7 ms | −0.029 |
| test2-calibr | 3388 | 203 | 6.0% | 26.0 / 39.6 ms | −0.020 |
| test3-drag | 7191 | 101 | 1.4% | 25.3 / 39.0 ms | −0.090 |
| test4-contrast | 4698 | 43 | 0.9% | 26.1 / 41.3 ms | −0.016 |

In total, 475 updates (2.5%) arrive after pen up. In every stroke they belong to the last 6 or so samples (about 25 ms), and all of them reduce the force. With their own `f`, these samples would be 0.02 to 0.09 (in `f / fmax`) too high; the page uses the last force received before pen up instead. `trimSettledTail` in the input layer usually removes the settled end points of a stroke, so the remaining effect is a slightly thicker stroke end.

### 7.3 Recording

Recordings store shell batches unchanged, so that a replay reproduces the stroke exactly.

| Item | Format |
|---|---|
| Top-level `source` | `browser` or `shell` |
| Top-level `shell` | `{version, bridge}` when `source` is `shell`; otherwise `null` |
| Shell batch entry | `{"type": "shell", "t": ..., "batch": {...}}`; `batch` is the object from section 5.1 with all fields and original values, without rounding |

Safari pen events recorded alongside do not draw during replay. Replaying a shell recording passes each batch to the input source layer (`receiveShell`); the result must equal the recording's `after`. Tests: `tests/e2e/test_shell_input.py::test_shell_recording_replays_exactly`, following `tests/e2e/test_diagnostics.py::test_recorder_replays_an_erase_exactly`. Recording format: [recording.md](recording.md).

### 7.4 Diagnostics panel

The diagnostics panel (`perf.js`) shows the input source and, in the shell, the shell's sample rates and deviation counters.

| Line | Content | Shown |
|---|---|---|
| `输入来源 <source>  外壳 <version>  bridge <n>` | Input source (`browser` or `shell`), shell version and `bridge` | Always; version part only when known |
| `外壳 <n>/s  新位置 <n>/s` | Shell samples per second and new positions per second, computed like `penHz` and `penMoveHz` | Shell version known or source `shell` |
| `坐标偏差 <d>px  对上 <n> 个  力度更新 <n>  抬笔后丢弃 <n>` | Coordinate deviation and matched samples; applied estimate updates; updates discarded after lift | Same |
| `外壳断笔 <n>  Safari 补点 <n>` | Strokes closed by the page because the shell sent no `up`; samples filled in from Safari events. Both are 0 in normal operation. | Same |

Coordinate deviation compares shell samples with Safari pen events of the same stroke; Safari pen events keep arriving while the shell is `active`:

- The two time bases are aligned at pen down, because the first sample on both sides is the same `UITouch`.
- For each Safari event, the nearest shell sample within ±25 ms (`SHELL_MATCH_MS`) is found. The deviation is the largest `|Δx|` or `|Δy|` over the stroke.
- At most 512 samples per stroke are kept for the comparison (`SHELL_TRACE`).
- Rounding alone accounts for at most 0.5 px; a larger value indicates misaligned coordinate systems.

Samples filled in from Safari events are not counted in the shell sample rate.

## 8. Build, distribution and updates

### 8.1 Building the IPA in CI

The `ipad`, `package` and `release` jobs of `.github/workflows/ci.yml` build the IPA, bundle it into the Mac app and publish both. The build steps are in `.github/actions/ipad-shell`. When the Mac app is packaged, `package` builds the IPA itself; the separate `ipad` job runs only when `ipad/**` changes and nothing is packaged (docs/design/ci-and-updates.zh-CN.md).

| Job | Runner | Steps |
|---|---|---|
| `ipad` | `macos-26`, only without `package` | Take the version from `plan`; `brew install xcodegen ldid`; `python3 ipad/make_icon.py`; `xcodegen generate`; `xcodebuild -sdk iphoneos -configuration Release` without code signing; `ldid -S` pseudo-signing; zip `Payload/` into `Whiteboard-<version>-ipad.ipa`; upload artifact `Whiteboard-ipad`. |
| `package` | `macos-26` (arm64) | Build the IPA with the same steps and copy it to `packaging/ipad/Whiteboard.ipa`; PyInstaller (`packaging/whiteboard.spec`) places it in the app resources at `whiteboard/ipad/Whiteboard.ipa`; smoke test with `packaging/smoke_ipad.py`. |
| `release` | `ubuntu-latest`, tags only, after the update is published | Publishes the Mac zip and the IPA in the GitHub Release. The IPA is also a separate asset for the first installation. Tags containing `-` are published as prereleases. |

Version numbers:

| Value | Source |
|---|---|
| Version | Tag `v1.2.3` → `1.2.3`; other runs use `<whiteboard.__version__>-alpha.<build>`, for example `1.3.0-alpha.20261119.153012`. |
| `CFBundleShortVersionString` | The numeric part of the version: `1.0.0-rc.1` → `1.0.0`, `1.3.0-alpha.20261119.153012` → `1.3.0`. Passed as `MARKETING_VERSION`. |
| `CFBundleVersion` | The build time in UTC, `YYYYMMDD.HHMMSS`, the same value as the Mac app's |


A local PyInstaller build without `packaging/ipad/Whiteboard.ipa` still succeeds; the app then contains no shell and the install page links to the Release.

### 8.2 First installation

The install page `GET /ipad` lets an iPad install the shell with TrollStore and pass the Mac's address to it. It requires no permission.

| Element | Content |
|---|---|
| Header | Version and `<host>:<port>` |
| “安装白板外壳” (Install shell) | Link to `apple-magnifier://install?url=http://<host>.local:<port>/ipad/Whiteboard.ipa`, installed by TrollStore. A note says to enable URL Scheme in TrollStore settings if nothing happens. |
| No bundled IPA (running from source) | Instead of the button: “这个版本没有附带外壳，请从 Release 下载” (This version has no bundled shell; download it from the Release) and a link to `https://github.com/<repo>/releases`. |
| “打开外壳” (Open shell) | Link to `whiteboard-shell://connect?host=<host>.local&port=<port>`, which passes this Mac's address to the shell (section 4.1, step 3). |

The host is the `host` query parameter if present, otherwise `netinfo.local_hostname()`, the same value as for `/profile.mobileconfig`. The port is the server's actual port.

The iPad reaches the install page in the same way as the configuration profile: in the “连接其他设备” (Connect other devices) panel in the Mac window, “在 iPad 上安装白板” (Install on iPad) switches the QR code to `<url>ipad`, which the iPad camera opens. The configuration profile remains available for iPads without TrollStore.

### 8.3 Updates

The shell follows the Mac: when the IPA bundled in the Mac app is newer, it hands it to TrollStore without asking (since 2026-12-21; before, it showed a prompt and stayed on the old build until the user tapped it).

Manual update: in the shell, the connection icon at the top left opens a panel with an “iPad App” row showing which build the Mac carries; “更新” (Update) is an `apple-magnifier://install?url=…/ipad/Whiteboard.ipa` link. The shell hands non-web links to the system, so shells older than this entry can update through it too. The Connection section of the library's Settings shows the same content. Without a bundled IPA (running from source) the group is not shown.

Server endpoints (no permission required, `Cache-Control: no-store`):

| Endpoint | Response |
|---|---|
| `GET /ipad/version` | `{"version": "1.3.0", "ipa": true, "bridge": [1, 1], "build": "20261122.071630", "rev": "3f9c2a1b7d4e"}`. `ipa` is `false` when running from source. `build` (`CFBundleVersion`) and `rev` (`WBShellRevision`) come from the bundled IPA's `Info.plist` and are left out when it cannot be read (logged). |
| `GET /ipad/Whiteboard.ipa` | The bundled IPA (`application/octet-stream`, `Content-Disposition: attachment`). 404 “这个版本没有附带外壳” when there is none. |

Update check:

- The shell requests `/ipad/version?build=<CFBundleVersion>&rev=<WBShellRevision>` after each page load, on each return to the foreground while a page is loaded, and after an incompatible handshake. The request ignores the cache and times out after 5 s.
- **The Mac decides whether the shell should update.** The Mac updates itself through Sparkle while the shell is installed by hand, so the rule lives on the Mac and can change without reinstalling the shell first. The reply's `update` is the decision: `true` when the bundled shell's `rev` differs from the one in the request and its `build` is newer. A shell follows `update` when it is present and otherwise (an older Mac) compares by itself as in the next two items.
- Shells from 2026-11-22 and earlier (build no later than `20261122.093530`, `ipadshell.LEGACY_LAST_BUILD`) compare only version numbers and send no parameters. The Mac recognizes them by their User-Agent (`Whiteboard/<build> CFNetwork/…`) and, when an update exists, writes `version` as the version followed by the bundled shell's build (for example `1.3.0.20261213.143131`), so that they prompt.
- The first time each kind of shell asks, and whenever the decision changes, the Mac logs one `ipadshell.answer_shell` line: the shell's build and fingerprint, the bundled build and fingerprint, and whether it offered the update (提示更新) or found the shell up to date (已是最新).
- The shell updates when `ipa` is `true` and `version` is newer than the shell's version, or, if the versions are equal as between alpha builds (all `1.3.0`), when `rev` differs from its own `WBShellRevision` and `build` is newer than its own `CFBundleVersion`. `rev` is written by `.github/actions/ipad-shell` from the git trees of `ipad/`, `whiteboard/web` and `packages/inksync/inksync/web`: the shell carries the page (section 13), so an alpha that only changes the page also updates the shell. A local build has `rev` `dev`.
- When an update is due, the shell opens `apple-magnifier://install?url=http://<host>.local:<port>/ipad/Whiteboard.ipa` without asking: the screen switches to TrollStore, which downloads and installs the IPA, and the shell is opened again afterwards. This URL install interface exists since TrollStore 1.3 and requires URL Scheme to be enabled in TrollStore settings. The check runs only after a page load and on a return to the foreground, so it never switches away in the middle of writing. While changes on the iPad have not reached this Mac, the update waits for the next check.
- Each build (the reply's `build`, or `version` from an older Mac) is installed automatically once; it is recorded as `shell_auto_update_tried` in `UserDefaults`. If the next check still asks for the same build, the install did not take, and the shell shows a prompt instead (“可以更新到 X” (X is available), or “外壳有新版本” (A new shell is available) when the versions are equal, saying the automatic update did not install) with the buttons “更新” (Update) and “稍后” (Later); “稍后” suppresses the prompt for the rest of the run.
- When the link cannot be opened, the shell shows “无法打开 TrollStore” (Cannot open TrollStore), says to turn on URL Scheme in TrollStore's settings, and clears the record, so it installs again on the next return to the foreground.
- Shells from before 2026-12-21 still ask: tapping “更新” once installs this version, and later updates are automatic.

Version comparison (`ShellVersion` in `MacAddress.swift`):

| Rule | Example |
|---|---|
| A leading `v` or `V` is removed. | `v1.2.0` equals `1.2.0` |
| Everything from the first `-` is ignored (prerelease suffix). | `1.0.0-rc.1` equals `1.0.0`; no prompt |
| Dot-separated parts are compared as numbers; non-digit characters after the digits of a part are ignored; missing parts count as 0. | `1.10.0` is newer than `1.9.3`; `1.2` equals `1.2.0` |

> **Note**
> The shell's own version (`CFBundleShortVersionString`) contains digits only. Ignoring the prerelease suffix prevents a prerelease Mac app from offering its own shell version as an update on every launch.

The shell carries the web page, so it needs an update when the page or its native code changes. Until then the two versions can differ and still sync (section 13.4).

### 8.4 Bonjour registration on the Mac

The server registers the `_whiteboard._tcp` service so that the shell can find the Mac without manual input.

| Item | Behavior |
|---|---|
| Default | Registered on macOS only (`netinfo.bonjour_default()`). `--no-bonjour` disables it. |
| Timing | Registered in a background task after the port is fixed; deregistered when the server stops. |
| macOS | `DNSServiceRegister` from libSystem through `ctypes`, handled by the system mDNSResponder. The callback is NULL, so no run loop is needed and registration works in `--headless` mode. Registration times out after 5 s. |
| Other platforms | zeroconf (`MDNSAdvertiser`). |
| Service name | The `name` field below. |
| Failure | Logged only; the server starts normally. The shell can connect through the install page instead. |

TXT record fields:

| Field | Value |
|---|---|
| `host` | The Mac's `.local` host name, equal to `netinfo.local_hostname()` |
| `port` | The port the server actually listens on (after moving to the next free port, the new value) |
| `version` | Mac app version |
| `name` | The computer name shown to users (`scutil --get ComputerName`; falls back to the host name without `.local`) |
| `source` | Service name used to choose a service (section 4.1): `whiteboard` for the whiteboard app. Absent in versions before 1.0.1; the shell treats that as `whiteboard`. |
| `path` | Page the shell opens after connecting: `/?role=ipad` for the whiteboard app. |

Other projects register the same service with `inksync.netinfo.advertise(app, port, source, path)` (see packages/inksync/README.md). It uses the same code as the whiteboard: `DNSServiceRegister` on macOS and zeroconf elsewhere.

Other projects depend on the shell for three things only, and they stay unchanged from inksync 0.2 onward: `source` and `path` in the TXT record; the shell-to-page interface in section 5 (handled by the inksync front end, so the page needs no code); and `GET /ipad/version`. The last one is optional: when the request fails, the shell does not offer an update.

> **Warning**
> On macOS, registration must go through the system mDNSResponder. Do not start a second mDNS responder. The zeroconf-based `MDNSAdvertiser` listens on the mDNS port itself and is therefore off by default on macOS (`netinfo.mdns_default()`).

The existing `_http._tcp` registration (`--mdns`, `--no-mdns`) is unchanged.

Verification on the Mac, in both window mode and `--headless` mode:

```sh
dns-sd -B _whiteboard._tcp                    # lists this Mac
dns-sd -L "<service name>" _whiteboard._tcp   # TXT record contains host, port, version, name, source, path
```

On the shell side, `MacDiscovery` browses with `NWBrowser` (`.bonjourWithTXTRecord`, peer-to-peer off) and takes host, port, `source` and `path` directly from the TXT record. If `name` is missing or empty, it uses the service name. Results are sorted by name.

## 9. Phase 1 acceptance criteria

### 9.1 Input data

| ID | Criterion | Check |
|---|---|---|
| A1 | New positions per second from the shell are at least 95% of the InkProbe value on the same iPad. | Diagnostics panel; write the same content in the shell and in InkProbe. |
| A2 | Shell sample coordinates are fractional. | Shell recording |
| A3 | Coordinate deviation between shell samples and Safari pen events is at most 1 CSS pixel. | Diagnostics line “坐标偏差” (Coordinate deviation) |
| A4 | Replaying a shell recording reproduces `after` exactly. | `tests/e2e/test_shell_input.py::test_shell_recording_replays_exactly` |

### 9.2 No regressions

Each item in the shell must behave as in Safari:

- Writing with pen, marker and highlighter.
- Object eraser and pixel eraser, including the pixel eraser diameter that follows the tilt.
- Finger pan and zoom, palm rejection, and the finger drawing switch.
- Tapping toolbar and tool picker buttons with the Pencil.
- No long-press menu, text selection or Scribble recognition during fast writing.
- Reconnection after a disconnect, and resynchronization after offline writing.

### 9.3 Browser version unaffected

- Without the shell, Safari behaves as before.
- All existing tests in `tests/` pass.

### 9.4 Connection

- With one Mac running the board on the local network, the shell opens the board on first launch without user action.
- With two Macs, the shell lists both; choosing one opens its board.
- After the Mac's port changes (for example, 8848 is in use and the server moves to 8849), the shell connects to the new port on its next launch.
- On a network that blocks Bonjour (simulated with `--no-bonjour` on the Mac), the “打开外壳” (Open shell) button on the install page opens the board without any text input.

### 9.5 Build, installation and updates

- After a tag is pushed, the Release contains the Mac zip and the iPad IPA, and the Mac app contains the IPA of the same version.
- Opening the install page in Safari on the iPad and tapping “安装白板外壳” (Install shell) installs the shell through TrollStore.
- When the Mac version is newer than the shell, the shell hands it to TrollStore on launch without a prompt; after installation, the reopened shell shows the new version.

## 10. Phase 2: native rendering of the active stroke

### 10.1 Start condition

Phase 2 starts only if, after phase 1, ink in the shell still visibly lags behind the pen.

Measurement: record writing in the shell and in InkProbe with 240 fps slow-motion video and compare the number of frames between the pen tip and the end of the ink.

### 10.2 Basic requirements

- A transparent native layer above the WKWebView draws only the stroke being written, including its prediction. On pen up, the stroke is handed to the web page for final rendering and the native layer is cleared.
- The native layer must produce the same outline as `stroke.js` in the web page; otherwise the ink shifts on pen up. This requires porting the outline computation of `stroke.js` to Swift, with point-by-point comparison. `whiteboard/freehand.py` and `tests/test_outline_parity.py` already use this method for the Python side.
- Detailed phase 2 requirements are written when phase 2 starts.

## 11. Out of scope

- Pencil double-tap and squeeze for switching tools (`UIPencilInteraction`).
- Pencil hover (requires iPadOS 16.1 or later and an iPad and Pencil that support hover).
- App Store or TestFlight distribution.
- Drawing strokes with PencilKit. Strokes must look the same on all devices, so only the web page draws them.

## 12. Questions requiring device verification

| ID | Question | Method | Impact and status |
|---|---|---|---|
| Q1 | Is Safari's pressure equal to `force / maximumPossibleForce`? | See section 7.2. | Decides whether shell pressure needs conversion. Open. |
| Q2 | Does a gesture recognizer on the WKWebView receive all Pencil touches without affecting the page's pointer events? | Print the sample counts on both sides in a shell prototype. | **Answered: no.** See below. |
| Q3 | How long does each `evaluateJavaScript` call take, and does one call per frame drop frames? | Frame interval in the diagnostics panel; the shell logs the call duration. | If too slow, send fewer batches or use another transport. Open. The shell logs the count, average and maximum duration every 5 s (`EvalStats`); read them in Console.app on the Mac. |
| Q4 | Can TrollStore download the IPA from a local http address? | Install once from the install page (section 8.2). | If not: first installation downloads the IPA in Safari and opens it with TrollStore; updates download the IPA in the shell and pass it to TrollStore through the share sheet. Open. |
| Q5 | Do the measures in section 4.3 fully prevent Scribble and the long-press menu? | Write fast, following section 9.2. | If not, another method is needed. Open. |
| Q6 | Does the installed shell keep working after a system upgrade? | Not verified by this document; read the TrollStore documentation before deciding to upgrade the iPad. | Decides whether the iPad can be upgraded. |
| Q7 | Does `NSNetService` registration need an extra run loop in headless mode? | Check with the method in section 8.4 under `--headless`. | Resolved in the implementation: registration uses `DNSServiceRegister` with a NULL callback and needs no run loop. Verification on a Mac per section 8.4 is still required. |

Q2 findings and measures:

- In the 0.9.43 recording `20260927-211825`, all three strokes received samples only for about 30 ms after pen down, followed by no `move` and no `up`. After the page calls `preventDefault`, WebKit's internal recognizer that defers other gestures makes recognizers inside the WKWebView fail.
- The shell now reads samples in the window's `sendEvent` (section 4.2). Only estimated property updates still use a gesture recognizer, attached to the WKWebView's superview.
- For 0.9.43 shells, which need to be reinstalled, the web page fills the gaps with Safari pen events (`packages/inksync/inksync/web/shell-fallback.js`). The filled strokes have Safari's precision but are complete:

  | Situation | Page action |
  |---|---|
  | The shell sent no sample for a stroke 50 ms (`SHELL_STALL_MS`) after Safari's pen down | The page starts the stroke from Safari's pen events. |
  | A shell stroke received no real sample for more than 50 ms while Safari pen events continue | The page completes the stroke with Safari's pen events. |
  | No shell `up` within 150 ms (`SHELL_ORPHAN_MS`) after Safari's pen up | The page closes the stroke. |
  | A tap during which the shell sent nothing | After 150 ms the page creates the dot from Safari's down and up. |

  Batches created this way go through `receiveShell`, so they are recorded and replay identically. A current shell never triggers this code; it can be removed together with its call sites in `input.js` when all iPads run a current shell.

## 13. The shell carries the page: writing without the Mac

The board's web page is packaged with the shell. Without the Mac, the shell still opens the last board, which can be written on, and any other board that was opened on this iPad. Boards that were never opened are dimmed, and tapping one says that a connection to the Mac is needed. When the Mac returns, whatever was not delivered is sent. Only the board's own page works this way: pages of other services ("Choosing a service by name" in section 4.1) and of apps (`/apps/…`) are still loaded from the Mac.

### 13.1 Where the page comes from

The address of the page is `wbapp://<host>/?role=ipad`, without a port, so what the page stored stays the same when the Mac app moves to another port. `PageHost.swift` handles the scheme:

| Path | Answer |
|---|---|
| `/`, `/static/…`, `/inksync/…` | `pages/` in the bundle, put there at build time by `ipad/pages.sh`. |
| `/_app/unsent` | The operations not delivered to this Mac (section 13.3). |
| `/_app/index` | Forwarded to `/?role=ipad&home=1` on the Mac; the page reads its permissions from it (`away.js`). |
| Everything else | Forwarded to the Mac with `URLSession`. Page images and covers (`/api/doc/…`, `/api/thumb/…`) are also stored in `Caches/mac-pages` and used when the Mac is away; pages that are not stored are drawn from the original (section 13.6). |

At `documentStart` the shell adds `window.whiteboardApp = {mac: {host, port, name}}`, which tells the page that the shell carries it (`appHost` in `app-host.js`).

`WKURLSchemeHandler` does not receive the content of a `Blob`, `File` or `FormData`. In the shell, the page converts files to an `ArrayBuffer` before sending them (`postFile`, `postForm`). In a browser nothing changes.

### 13.2 Connecting to the Mac

The origin of the page is `wbapp:`, so the Mac would refuse its own WebSocket as coming from another site. The shell connects for it with `URLSessionWebSocketTask`, without an `Origin`, which the 1.3.2 Mac app also accepts. On the page's side, `AppSocket` is used in the same way as the browser's `WebSocket`.

A Mac that was never connected is first asked for `/ipad/version`; the page opens only if it answers, otherwise "Mac not found" appears as in section 4.1. A Mac that was connected before opens at once, without waiting. While there is no connection, the shell looks for the same host name with Bonjour and uses the new port if it changed; the page is not reloaded. When the Mac is asleep, a connection neither fails nor closes, so the shell cannot tell. The page gives up after its own time limits (`net.js`) and tells the shell, which then treats the Mac as away and answers the page images and covers it was waiting for from the stored ones and fails the other pending `GET` requests, so the page does not wait for them.

The shell also opens pages of other services and apps. Requests are forwarded to the Mac without an `Origin`, so the Mac cannot tell who sent them, and the shell checks instead (`PageAddress.trusts`): the open page must be `wbapp://<host>/` for the current Mac, and the `Origin` must be missing or the same. Only then is a request forwarded, or the undelivered operations given out. Messages that ask for a WebSocket are checked in the same way, so while switching to another Mac the previous page cannot connect to the new one. Only the bundled page can make the shell download a file (`PageAddress.move`). From any other page, a `wbapp:` address leads back to the bundled page and nowhere else.

If the board was switched while the Mac was away, the Mac first sends its own current board after connecting. The page does not show it. It stays on the board being written on and asks the Mac to switch (`staysHere` in `pad.js`, `away.js`). Everything written meanwhile goes to this board. The switch is remembered in `localStorage`, so it still counts after the app is reopened.

| While waiting for the Mac to switch | What happens |
|---|---|
| The board was deleted on the Mac, or this device may not switch boards | No waiting. The Mac's current board is shown. Undelivered operations are sent as usual. |
| The connection is lost again | The page stays on the board and asks again after the next connection. |
| The user picks another board or creates one | That board is shown when it arrives. |
| Another device switches boards too | Not followed. The Mac switches to this board next, and both end up the same. |
| No switch after 8 seconds | This is logged and the Mac's current board is shown. |

### 13.3 Where undelivered operations are kept

From the moment it is written until the Mac confirms it, an operation has two copies:

| Copy | Place | Written | Removed |
|---|---|---|---|
| The page's | IndexedDB; `inksync:left:…` in `localStorage` when there is no time to write | When the operation enters the outbox | When it leaves the outbox |
| The shell's | `Application Support/Unsent/<host>.jsonl` (`KeptFile.swift`) | Same | Same |

The system may delete what a web page stored when it needs space. It does not delete `Application Support`.

Invariants:

1. **When the Mac has it.** An `ack` for the operation arrived, or the `applied` list of a full snapshot contains its id (`cid`). Having been sent, a closed connection or a closed page does not count.
2. **Written first, removed last.** Both copies are written when the operation enters the outbox and removed only after confirmation. An unconfirmed operation stays and is sent again each time the page opens.
3. **Sending again adds nothing.** On opening, the two copies are merged by `cid`. The server also applies each `cid` once, however often it arrives.
4. **The file only grows at the end.** One line per change, `{"put": [operation…]}` or `{"drop": [cid…]}`, with a newline before and after, followed by `fsync`. Half of an emoji in a text (a lone surrogate) is replaced with U+FFFD, because Swift's `JSONSerialization` cannot read a line that contains one. The Mac replaces it in the same way. If the power fails halfway, only that line is damaged. It is skipped when reading, and later lines are not joined to it.
5. **A rewrite replaces the file.** After 300 removed operations the file is rewritten: `.new` is written and synced, then renamed over the old one, so a complete file exists at every moment. If some lines could not be read, the old file is kept as `.bad-<time>`; until that has succeeded, every later rewrite asks for it again.
6. **No rewrite and no removal before a read.** A failed read is tried again after 0.1 and 0.4 seconds. While the file has not been read, it is only appended to. While what was left from last time is not back in the outbox, nothing is removed from the file for being absent from the outbox.
7. **A failed write is made up for.** If the file cannot be written, for example because the disk is full, this is logged and the next write rewrites the whole file. The page's copy is not affected.
8. **Copies from different moments do not conflict.** When steps are merged into one, the merged ids are listed in `covers`. If one copy has the merged step and the other still has the separate ones, the merged step is used and the old ones do not return to the outbox.
9. **Removal is stated.** Whenever the page removes operations from the file, it lists them in `drop` in the message. An operation that is not in the file and was never listed is treated as lost during the move and is appended again (section 13.5).

The shell writes on a background queue, one line per stroke, and does not block writing. What happens if the app is ended at any step:

| Ended | Result |
|---|---|
| After writing, before either copy is complete | The last stroke may be lost, as before |
| After one copy is complete | Sent on the next opening |
| The Mac has it, the `ack` did not arrive | Sent again; the server knows the `cid` |
| The `ack` arrived, the copies are still there | Same |

The server sends the `ack` before saving to disk (it saves every 3 seconds, and on a normal quit). If the Mac loses power or crashes within these seconds, the page still has the operations accepted in the last 30 seconds and sends them again after reconnecting (see the acknowledgements in docs/protocol.md). That copy is only in memory: it is lost if the app is ended at the same moment.

### 13.4 When the page and the Mac are different versions

The page in the shell is not updated with the Mac but with the shell (section 8.3), so the versions can differ.

| Case | What happens |
|---|---|
| The server supports the protocol version (negotiated in `hello`, docs/protocol.md) | Syncing works as usual. A browser reloads the page when the version differs; in the shell a reload gives the same page, so it does not reload. |
| The Mac does not know an operation and answers `invalid` | Dropped if the versions are the same. If they differ, it stays on the iPad until the versions match. |
| The protocol version is no longer supported | The server refuses the connection. The iPad can still be written on, and the operations are kept until after the update. |

The server checks data before storing it, so an old page cannot damage the data on a new Mac.

### 13.5 Moving from the old addresses

The page used to be loaded from the Mac, and what it stored belongs to `http://<host>:<port>`, which the new address cannot see. The first time a shell that carries the page opens, `OldPages.swift` moves it. The Mac is not needed: a blank page opened under the old address can read what was stored there.

The old addresses are the saved host and port, and every host and port that has stored something in the WebKit folder (`Library/WebKit`, see `PageAddress.oldPages`). The list from `WKWebsiteDataStore` cannot be used: it has no ports and leaves out `.local` hosts. The shell can also open other ink services, whose database has the same name as the whiteboard's (`inksync:`), so an address is moved only if a whiteboard left it (`whose` in `move.js`). Every version from 1.0.0 to 1.3.2 leaves two things after the page has been opened once, and either is enough:

| Left behind | Versions |
|---|---|
| Keys in `localStorage` that start with `whiteboard.`: `whiteboard.tool`, and in 1.0.x also `whiteboard.client` | 1.0.0 to 1.3.2 |
| `last` in the database (the board that was open, written only when the whiteboard app follows the Mac) | 1.0.x in the database `whiteboard`, from 1.1.0 in `inksync:` |

An address that is not recognized is neither moved nor deleted, and one line is logged. A recognized one is moved in this order (the steps are in `move.js`):

1. Undelivered operations are appended to the file for this Mac and synced to disk. The file is then read again to confirm that every one is there.
2. Boards and settings are written to the new address. What is already there is not replaced; for the same board, the one used later is kept.
3. The Mac is marked as opened.
4. The board database under the old address is deleted.

The move is marked as done only when every address is finished. If the app is ended at any step, the next launch starts again: each operation is looked up in the file. If it is not there, but the page has listed it as removed (the moved ids and the removed ones among them are recorded in `UserDefaults`), the Mac has it and it is not appended again. If neither is true it was lost, and it is appended again.

If a step takes more than 20 seconds, the page opens first and the move is tried again at the next launch. The seconds are counted, so time during which the system has suspended the app is not included. Results that arrive after that are ignored, and neither the file nor the old database is touched: the open page does not know about operations appended later and would lose them at its next rewrite.

Not moved, and left under the old address without being deleted:

- Feedback that was not submitted (the `whiteboard-feedback` database).
- The 1.0.x database (`whiteboard`). Pages from 1.1.0 on migrate it into `inksync:` when they first open, so it exists only if no whiteboard of version 1.1.0 or later was ever opened on this iPad.

### 13.6 PDFs without the Mac

Every page of a document board that was opened on this iPad is sharp without the Mac, including pages that were never turned to. The shell keeps the original, not an image of each page: an original is usually a few MB, while one sharp image per page takes 1 to 2 MB.

- When the shell gets any page of a document board from the Mac, it downloads `GET /api/doc/{board}/original` in the background, one at a time and at a lower priority than ink and page images (`Originals.swift`). A download that is cut off starts again the next time the board is seen.
- Originals are stored in `Application Support/Originals/<host>/<board>`. The system does not delete them when it frees space, and they are left out of iCloud backups. They take at most 2 GB; above that, the ones seen longest ago are deleted first.
- Without the Mac, a page image comes from `Caches/mac-pages` if it is stored there, and is otherwise drawn from the original (`PageDrawing.swift`, PDFKit). The visible area, the rotation, annotations and filled-in form fields are the same as in the Mac's image. Fonts that are not embedded are replaced by each system, so letter shapes can differ slightly.
- The Mac app 1.3.7 and earlier has no such endpoint. Only pages whose images are stored can be seen then.

### 13.7 Limits

- There is one store for each Mac, by host name. If the Mac is renamed, undelivered operations are sent when it is connected under the old name again.
- While not paired, a board that was never opened on this iPad cannot be opened without the Mac, and creating, renaming, deleting and importing need the Mac. Section 13.10 describes pairing.
- While not paired, exporting needs the Mac.

### 13.8 Checks

`tests/e2e/test_ipad_away.py` checks the page's half with a fake shell. `tools/ipad_offline/check.sh` checks the real scheme handler, connection, file and move in the iOS simulator. The debug build has two switches for this only: the launch argument `-shell_no_browse YES` does not look for Macs on the local network, and the environment variable `WB_JS` runs a script after the page opens. Two more environment variables are for the move: `WB_STOP_MOVE` ends the app after a step, and `WB_SLOW_MOVE` makes a step return late.

### 13.9 The iPad's own library

On a paired iPad (section 13.10), the library kept on this iPad answers the page while the Mac is away. With the launch argument `-shell_own_boards YES` the shell uses only that library and does not look for a Mac; this is for checks, and an iPad without a Mac has no way in yet. The page is the same one, at `wbapp://this-ipad/`. `OwnLibrary.swift` hands its messages and requests to the sync kernel (`kernel/src/host.rs`), which answers in the same words as the Mac app (docs/protocol.md).

- Boards are in `Application Support/Boards`, which the system does not clear. Accepted changes are on disk within a second, and at once when the app goes to the background.
- Boards can be created, renamed, filed, ordered, duplicated, moved to the trash and restored. Sketches and embedded apps are missing; they are left out of the permissions in the index page, so the page does not show them.
- PDFs and pictures can be imported (with a choice of pages), and pictures can be placed on a board. The kernel does not know these files: the shell counts and measures the pages and draws them for the page (`OwnFiles.swift`, `PageDrawing.swift`). Originals are in `Boards/docs`, named as in the Mac's storage folder. Files waiting for a choice of pages are in `Boards/incoming` and are dropped after an hour or when the app starts again. A PDF with a password cannot be opened.
- Boards can be exported as PDF, PNG and WBZ. The kernel gives the board file. For the other formats `POST /api/export/{board}` and `GET /api/export/{board}/pages` answer 501; the page then splits the board itself (`own-pages.js`, tested against the same samples as `whiteboard/pagination.py`), works out what each page shows and sends it to `POST /api/export/{board}/drawn` (the format is described at the top of `own-export.js`), where `Exporting.swift` draws it with the system. Ink on a PDF is drawn as a file of its own, which the kernel joins to the pages of the original (`kernel/src/pdf.rs`), so the original's text, links and form fields stay. Every page that comes from the original, written on or not, is then compared with what the screen shows. A page of a damaged original that comes out different is drawn again as a whole, and its form fields can no longer be filled in. Several PNG pages are drawn one at a time and packed by the page. If the original is not downloaded yet, the answer is 404 and the page shows 连接 Mac 后可导出 (Connect to the Mac to export).
- Kernel addresses that start with `own/` are for the shell only: of the page's requests, only those that start with `/api/` are passed on.
- `ipad/kernel.sh` compiles the kernel when the shell is built. It needs `rustup`.

### 13.10 Pairing and sync

docs/protocol.md, "Pairing and sync", has the interface and the rules for merging. In the shell, `PairLink.swift` decides when to sync and which side the page talks to, `Paired.swift` has the code, the stored key and the pace, and `PairRequest.swift` and `PairViewController.swift` scan the code or take the digits.

- **The code** is `http://<host>:<port>/#pair=<key>`. The Whiteboard app pairs with it. The system camera opens the page, which removes everything after `#` from the address at once and, on an iPad, offers 在白板 App 中打开 (Open in the Whiteboard app): `whiteboard-shell://connect?host=…&port=…&pair=…`.
- **The page talks to one side.** Its address never changes; the shell sends each connection and request to the Mac or to the iPad's own library. When the page wants to connect, the shell first syncs for at most 1.5 seconds. If that finishes, the page gets the Mac; if not, or if the Mac is away, it gets the iPad's own library.
- **Pace.** While connected to the Mac: about 1.5 seconds after the pen stops, every 10 seconds at most during long writing, and every 15 seconds when idle. While the Mac is away, the shell asks after 5, 10, 20 and then every 30 seconds, and at once when the app comes to the front, the network changes or the Mac is found. After a successful sync and about 2 seconds without writing, the page goes back to the Mac. It stays while a board holds ink that the Mac could not take (its disk is full, or it cannot read all of that board); the panel then says how many boards could not be synced. If the user changed boards or wrote on the iPad while the Mac was away, the Mac follows the iPad's board when the page goes back; this is saved and still holds after the app is closed and opened again.
- **PDFs** are downloaded one by one after the boards, and stop when less than 500 MB is free.
- **What the page is told** is in `window.whiteboardApp`: `own` (there is no Mac, only the iPad's library) and `paired` (`null` when not paired; otherwise `name`, `here`, `synced`, `seen`, `total`, `left`, `full`, `downloads` and `held`). The shell calls `changed()` after a change and `pairedNow()` right after pairing. Shells without `paired` are older, and the page does not offer pairing there.
- The key and the boards travel unencrypted on the local network, as with the web page. Do not use this on a network you do not trust.
- The steps of `tools/ipad_offline/check.sh` that start with `pair` check this in the simulator: pairing, writing offline, changes on both sides, going back to the Mac, and removing.

## 14. Phase 1 implementation map

| Part | Location |
|---|---|
| Shell (section 4) | `ipad/Whiteboard/`: `AppDelegate.swift` (window, URL scheme, foreground), `PencilCapture.swift` (4.2, 5.1), `ConnectionPlan.swift` (the steps of 4.1; tests in `ipad/Tests/`), `ShellViewController.swift` (4.1, 4.1.1, 4.3, 5.2, 8.3), `StatusView.swift` (search, list, error screens), `PageHost.swift`, `PageAddress.swift`, `KeptFile.swift`, `Originals.swift`, `PageDrawing.swift`, `OldPages.swift`, `OwnLibrary.swift`, `move.js` (section 13), `MacDiscovery.swift` (Bonjour browsing, update check), `MacAddress.swift` (address, saved settings, version comparison), `Settings.bundle` (“重新查找 Mac”, version, current Mac), `Info.plist`; `ipad/project.yml`, `ipad/make_icon.py` |
| Web page (section 7) | `input.js` shell input section (input source, coordinate deviation, estimate updates, prediction), `shell-fallback.js` (fallback for 0.9.43 shells), `shell.js` (handshake), `recorder.js` (7.3), `perf.js` (7.4), `ui.js` (tool picker in the shell), `ui-settings.js` (install page QR code in the Connect iPad panel, connection status and “换一台 Mac” on the iPad), `exporter.js` (4.1.1) |
| Mac server (section 8) | `whiteboard/ipadshell.py` (`/ipad`, `/ipad/version`, `/ipad/Whiteboard.ipa`), routes in `whiteboard/routes/shell.py`, `netinfo.BonjourService` (8.4), `runner.py`, `run.py` (`--no-bonjour`) |
| Build (section 8.1) | `ipad` and `package` jobs in `.github/workflows/ci.yml`; `packaging/whiteboard.spec`; `packaging/smoke_ipad.py` (checks that the packaged app serves the IPA and the install page) |
| Tests | `tests/e2e/test_shell_input.py` (web page, including A2 and A4), `tests/test_ipadshell.py` (install page, version endpoint, Bonjour registration, bridge range, download handling) |

Checks that require a real device: A1 and A3 in section 9.1, all of section 9.2, section 9.4, installation and updates in section 9.5, and Q1 to Q5 and Q7 in section 12.
