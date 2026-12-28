#!/bin/bash
# 真的 iPad 外壳在模拟器里：Mac 不在时打开、写、补发、文件副本、更新、搬家（docs/ipad-shell.md 第 13 节）。
#
#   PYTHON=… XCODEGEN=… bash tools/ipad_offline/check.sh <输出目录> [旧版源码的目录]
#
# 在测试 Mac 上跑。白板服务是自己起的，数据在输出目录里；外壳用调试构建，地址由启动参数写死，不找局域网里的 Mac
# （shell_no_browse），第一步就验证它真的不找。给了第二个参数（例如 1.3.2 的 worktree），服务用那一份代码跑：新外壳连旧 Mac。
# SPEED=60 只量快慢，不查别的。
# 模拟器用 wb-old（iOS 15）和 wb-new（见 tools/ipad_sim/check.sh），用完卸掉外壳。
set -euo pipefail
mkdir -p "$1"; out=$(cd "$1" && pwd)
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../.." && pwd)
mac=${2:-$root}; mac=$(cd "$mac" && pwd); python=${PYTHON:-python3}
port=18960; host=127.0.0.1; id=local.whiteboard.shell; server=; app=; device=; passed=; booted=(); other=
say() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*"; }
# 像用户退出 Mac 应用那样停：先把内存里的存完。直接 kill 会丢掉最后几秒（自动保存每 3 秒一次）已经回执、还没落盘的，那是 Mac 端
# 一直就有的窗口，这里不查它
stop_other() { [ -z "$other" ] || { kill "$other" && wait "$other"; } 2>/dev/null || true; other=; }
stop_mac() { [ -z "$server" ] || { kill -INT "$server" && wait "$server"; } 2>/dev/null || true; server=; }
quit() { # 划掉外壳：先到后台，再结束
  [ -n "$device" ] || return 0
  xcrun simctl launch "$device" com.apple.Preferences >/dev/null 2>&1 || true; sleep 1.5
  kill_app
}
kill_app() { xcrun simctl terminate "$device" $id 2>/dev/null || true; [ -z "$app" ] || wait "$app" 2>/dev/null || true; app=; }
finish() {
  [ -z "$server" ] || kill -CONT "$server" 2>/dev/null || true # 睡着的那一步停在半路
  stop_mac; stop_other
  for one in ${booted[@]+"${booted[@]}"}; do
    xcrun simctl terminate "$one" $id 2>/dev/null || true
    xcrun simctl uninstall "$one" $id 2>/dev/null || true
    xcrun simctl shutdown "$one" 2>/dev/null || true
  done
  [ -n "$passed" ] || exit 1 # 中途停下的，不管怎么停的都不算过（macOS 的 bash 3.2 遇到没定义的变量会带着 0 退出）
}
trap finish EXIT

# 后台命令默认不理 SIGINT，Python 就不会装上自己的处理：装回去
run='import runpy, signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.path.insert(0, "."); sys.argv[0] = "run.py"
runpy.run_path("run.py", run_name="__main__")'
start_mac() {
  mkdir -p "$out/home"
  (cd "$mac" && exec env HOME="$out/home" CFFIXED_USER_HOME="$out/home" WHITEBOARD_GH= "$python" -c "$run" --headless --no-mdns \
    --no-bonjour --port $port --data-dir "$data") >>"$out/server.txt" 2>&1 &
  server=$!
  for _ in $(seq 1 100); do curl -sf "http://127.0.0.1:$port/ipad/version" >/dev/null && return; sleep .1; done
  echo "白板服务没起来，见 $out/server.txt" >&2; exit 1
}

# 别的手写服务（examples/qb-server），和白板同一个主机名、另一个端口
start_service() {
  (cd "$root" && exec "$python" -c 'import sys; sys.path[:0] = ["packages/inksync", "examples/qb-server"]
import server; from pathlib import Path; from aiohttp import web
web.run_app(server.create_app(Path(sys.argv[1])), port=int(sys.argv[2]))' "$data/service" $((port + 5))) >>"$out/service.txt" 2>&1 &
  other=$!
  for _ in $(seq 1 100); do curl -s "http://127.0.0.1:$((port + 5))/" >/dev/null && return; sleep .1; done
  echo "刷题服务没起来，见 $out/service.txt" >&2; exit 1
}
heard() { # <正则>：等外壳说这一句
  for _ in $(seq 1 240); do grep -qaE "^@@ $1" "$log" && return; sleep .25; done
  say "没过：没等到 $1"; tail -30 "$log"; exit 1
}

# 打开外壳跑一步，等结果；说 FAIL 就停。old：页面照升级之前那样从 Mac 载入（入口路径不是默认的，外壳就不用自带的）
launch() { # <自带|Mac 的|刷题> <一步>
  local path='/?role=ipad' port=$port
  local own=NO; [ "$1" != 自己 ] || own=YES # iPad 自己的白板库，不连 Mac
  case $1 in 自带 | 自己) ;; 刷题) path=/; port=$((port + 5)) ;; *) path='/?role=ipad&home=1' ;; esac
  log="$out/$name-$(printf '%.60s' "$2" | tr -c 'a-z0-9' -)-$(date +%s).txt"; : >"$log"
  SIMCTL_CHILD_WB_STEP="$2" SIMCTL_CHILD_WB_JS="$(base64 <"$here/steps.js" | tr -d '\n')" \
    perl -e 'alarm 150; exec @ARGV' xcrun simctl launch --console-pty "$device" $id \
    -mac.host "$host" -mac.port $port -mac.source whiteboard -mac.path "$path" -shell_source whiteboard \
    -shell_no_browse YES -shell_own_boards $own >"$log" 2>&1 &
  app=$!
}
result() {
  for _ in $(seq 1 480); do grep -qaE '^@@ (OK|FAIL)' "$log" && break; sleep .25; done
  if ! grep -qa '^@@ OK' "$log"; then
    say "没过：$1"; tail -30 "$log"; xcrun simctl io "$device" screenshot "$out/failed.png" >/dev/null 2>&1 || true; exit 1
  fi
  answer=$(grep -a '^@@ OK' "$log" | head -1 | tr -d '\r' | cut -c7-)
  say "  $1：$answer"
}
step() { launch "$1" "$2"; result "$3"; }
arrived() { # <白板> <几笔>
  local got; got=$("$python" "$here/count.py" $port "$1")
  [ "$got" = "$2 $2" ] || { say "没过：Mac 上的 $1 应该有 $2 笔、不重复，实际（总数、不重复的）是 $got"; exit 1; }
  say "  Mac 上 $1 有 $2 笔，没有重复"
}
downloads() { (cd "$(container)/tmp" && find . -path '*export-*' -type f -exec stat -f '%z' {} \; | sort -n | tr '\n' ' '); } # 每个多大
container() { xcrun simctl get_app_container "$device" $id data; }

if [ -z "${APP:-}" ]; then
  say "编译外壳"
  [ -f "$root/ipad/Whiteboard/Assets.xcassets/AppIcon.appiconset/icon.png" ] || "$python" "$root/ipad/make_icon.py" >/dev/null
  (cd "$root/ipad" && "${XCODEGEN:-xcodegen}" generate -q)
  xcodebuild -quiet -project "$root/ipad/WhiteboardShell.xcodeproj" -target Whiteboard -configuration Debug \
    -sdk iphonesimulator -arch arm64 SYMROOT="$out/build" OBJROOT="$out/build/obj" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build >"$out/build.txt" 2>&1 ||
    { tail -30 "$out/build.txt"; exit 1; }
  APP=$out/build/Debug-iphonesimulator/Whiteboard.app
  codesign -s - -f "$APP" 2>/dev/null
fi

paper() { # 一份三页的 PDF
  (cd "$root" && "$python" -c 'import sys; sys.path.insert(0, "tests"); from fixtures.paper_pdf import paper_pdf
open(sys.argv[1], "wb").write(paper_pdf(3))' "$out/paper.pdf")
}
import_pdf() { # 导入三页的 PDF，说出文档板的编号
  paper
  curl -sf --data-binary "@$out/paper.pdf" "http://127.0.0.1:$port/api/doc?name=paper.pdf" |
    "$python" -c 'import json, sys; print(json.load(sys.stdin)["board"]["id"])'
}

# SPEED=<几笔>：只量连着 Mac 时快不快，Mac 的页面（以前的走法）和自己带的页面轮着各量三次
speed() {
  ready "$1"; start_mac
  local doc; doc=$(import_pdf)
  local turn page
  for turn in 1 2 3; do for page in "Mac 的" 自带; do
    step "$page" "speed $SPEED /api/doc/$doc/0?w=1600" "第 $turn 次（毫秒，中位/95 分位）"; quit
  done; done
  stop_mac; xcrun simctl uninstall "$device" $id; xcrun simctl shutdown "$device"; device=
}

ready() { # <名字>：干净的模拟器、装好外壳、空的数据目录
  name=$1
  device=$(xcrun simctl list devices | sed -nE "s/^ *$1 \(([0-9A-F-]{36})\).*/\1/p" | head -1)
  [ -n "$device" ] || { echo "没有模拟器 $1，先跑 tools/ipad_sim/check.sh" >&2; exit 1; }
  data=$out/data-$name; rm -rf "$data"; mkdir -p "$data"
  xcrun simctl bootstatus "$device" -b >/dev/null; booted+=("$device")
  xcrun simctl uninstall "$device" $id 2>/dev/null || true
  xcrun simctl install "$device" "$APP"
  say "$name $(xcrun simctl getenv "$device" SIMULATOR_RUNTIME_VERSION)，Mac 端是 $(sed -n 's/^__version__ = //p' "$mac/whiteboard/__init__.py")"
}

pairing() { # 和 Mac 配对，两边同步。用自己的数据和刚装的外壳，和别的步骤互不影响
  local data=$out/data-$name-pair doc secret first second made board total way
  xcrun simctl uninstall "$device" $id; xcrun simctl install "$device" "$APP"
  rm -rf "$data"; start_mac; doc=$(import_pdf)
  secret=$(curl -sf -X POST "http://127.0.0.1:$port/api/pair/code" | "$python" -c 'import json, sys; print(json.load(sys.stdin)["secret"])')
  step 自带 "pair http://$host:$port/#pair=$secret" "配对，第一次同步"; read -r first second <<<"$answer"; quit
  stop_mac
  step 自带 "pairoff $second $first $doc" "配对的 Mac 不在"; made=$answer; quit
  start_mac
  step 自带 "pairback $made 2" "Mac 回来，写的都过去"; quit
  arrived "$second" 7; arrived "$first" 5; arrived "$made" 2
  for way in 退出 睡着; do # 开着页面，Mac 走了又回来
    launch 自带 "pairlive $first"; heard "PAIR ON"
    if [ $way = 退出 ]; then stop_mac; else kill -STOP "$server"; fi
    heard "PAIR AWAY"
    if [ $way = 退出 ]; then start_mac; else kill -CONT "$server"; fi
    result "开着页面，Mac ${way}又回来"; read -r board total <<<"$answer"; quit
    arrived "$board" "$total"
  done
  step 自带 pairend "移除"; quit
  [ "$(curl -sf "http://127.0.0.1:$port/api/pair/devices" | tr -d ' ')" = '{"paired":[]}' ] || { say "没过：Mac 上还列着这台 iPad"; exit 1; }
  stop_mac
  xcrun simctl uninstall "$device" $id; xcrun simctl install "$device" "$APP"
}

check() { # <名字>
  ready "$1"
  # 没有 Mac、也没连过：停在找不到 Mac，不去找局域网里别人的
  launch 自带 again
  # 等它说不找，不固定等几秒：机器慢时起来要十几秒。说之前就打开了页面的，马上停
  for _ in $(seq 1 240); do grep -qaE 'shell_no_browse|^@@ ' "$log" && break; sleep .25; done
  grep -qa 'shell_no_browse' "$log" || { say "没过：外壳可能在找局域网里的 Mac，不往下跑"; kill_app; exit 1; }
  sleep 3 # 说完不找之后，也没有打开页面
  ! grep -qaE '^@@ ' "$log" || { say "没过：没有 Mac 却打开了页面"; exit 1; }
  kill_app; say "  不找局域网里的 Mac；没连过时不打开空页面"

  # iPad 自己的白板库：没有 Mac 也能新建、改名、归类、删除。写完马上划掉、直接结束、更新外壳，都不能少
  local own files
  step 自己 "own 5" "自己的白板库，新建、写 5 笔、改名、归类、删除"; own=$answer; quit
  step 自己 "ownagain $own 5" "划掉再打开"
  files=$(cd "$(container)/Library/Application Support/Boards" && find . -type f | wc -l | tr -d ' ')
  [ "$files" -ge 3 ] || { say "没过：白板没有存成 App 自己的文件，只有 $files 个"; exit 1; }
  sleep 2; kill_app # 不到后台，直接结束
  step 自己 "ownagain $own 8" "直接结束之后再打开"; quit
  rm -rf "$(container)/Library/WebKit"; xcrun simctl install "$device" "$APP"
  step 自己 "ownagain $own 11" "清掉网页的库、更新外壳之后"; quit
  paper
  step 自己 "ownfiles $(base64 <"$out/paper.pdf" | tr -d '\n')" "自己的白板库，导入图片和 PDF，选页"; own=$answer; quit
  step 自己 "ownfilesagain $own" "导入的划掉再打开"; quit
  step 自己 "ownexport $own" "没有 Mac 时导出 PDF 和图片，再导入回来核对"
  # 正常的 PDF 要由内核拼进原件；整页重画也看得见，但是链接、表单和能选中的字都没了
  ! grep -a 'Exporting\|OwnLibrary.export' "$log" || { say "没过：导出时有页面拼坏了，或者出了错"; exit 1; }
  [ -n "$(downloads)" ] || { say "没过：导出的文件没有交给系统"; exit 1; }
  quit
  if [ -f "$mac/whiteboard/pairing.py" ]; then pairing; fi

  start_mac
  local doc; doc=$(import_pdf)
  step 自带 "files $doc" "导出"
  local got; got=$(downloads)
  [ "$(wc -w <<<"$got")" -eq 2 ] && [ "${got%% *}" -eq 9 ] || { say "没过：应该下载到两个文件，实际大小是 $got"; exit 1; }
  say "  下载到两个文件，${got}字节"; quit
  step 自带 online "连着 Mac 写"; read -r first second <<<"$answer"; quit

  # 别的网页借 App 的协议找 Mac：都要被拒
  mkdir -p "$out/stranger"; cp "$here/stranger.html" "$out/paper.pdf" "$out/stranger/"
  # 不用 python -m http.server：它启动时要反查主机名，在 GitHub 的机器上几十秒都不应答
  (cd "$out/stranger" && exec "$python" -c 'import http.server, socketserver, sys
socketserver.ThreadingTCPServer.allow_reuse_address = True
socketserver.ThreadingTCPServer(("127.0.0.1", int(sys.argv[1])), http.server.SimpleHTTPRequestHandler).serve_forever()' \
    $((port + 6))) >"$out/stranger.txt" 2>&1 &
  other=$!
  curl -sf --retry 40 --retry-delay 1 --retry-connrefused -m 60 "http://127.0.0.1:$((port + 6))/stranger.html" >/dev/null ||
    { say "没过：测试用的网页没有起来"; cat "$out/stranger.txt"; exit 1; }
  step 自带 "stranger http://127.0.0.1:$((port + 6))/stranger.html?mac=$host" "打开别的网页"
  heard STRANGER; stop_other
  grep -qa '^@@ STRANGER 成了 0 样' "$log" || { say "没过：$(grep -a '^@@ STRANGER' "$log")"; exit 1; }
  ! grep -rqa stranger "$data" || { say "没过：别的网页往 Mac 上导入了东西"; exit 1; }
  [ "$(downloads)" = "$got" ] || { say "没过：别的网页让外壳下载了东西，现在有 $(downloads)"; exit 1; }
  grep -qa '别的网页要从 Mac 拿' "$log" || { say "没过：别的网页没有要过下载，这一步没有意义"; exit 1; }
  say "  别的网页找不到 Mac，也不能让外壳下载"; quit

  # Mac 睡着：连得上，什么都不答
  step 自带 "covers $first $second" "白板库"; quit
  kill -STOP "$server"
  step 自带 "asleep $first $second" "Mac 睡着，没有回音"
  grep -qa '没有回音' "$log" || { say "没过：外壳不知道 Mac 没有回音"; exit 1; }
  kill -CONT "$server"; heard 'POST 200'; say "  睡着时发的封面，醒来收到了"; quit

  # 看过的 PDF：原件跟着存下来，Mac 不在时没看过的页也有（1.3.7 和更早的 Mac 应用没有这个接口）
  local whole=
  if grep -q handle_doc_original "$mac/whiteboard/routes/docs.py"; then whole=1; fi
  if [ -n "$whole" ]; then
    step 自带 "look $doc" "看 PDF"
    local kept; kept="$(container)/Library/Application Support/Originals"
    for _ in $(seq 1 120); do cmp -s "$out/paper.pdf" "$kept/$host/$doc" && break; sleep .25; done
    cmp "$out/paper.pdf" "$kept/$host/$doc" || { say "没过：原件没有存下来"; exit 1; }
    quit
  fi

  stop_mac
  if [ -n "$whole" ]; then step 自带 "sheets $doc" "Mac 不在，看 PDF"; quit; fi
  step 自带 "away $second $first" "Mac 不在，写 20 笔，换一块再写 3 笔"; quit
  step 自带 "again $first 5" "划掉再打开"; quit
  xcrun simctl install "$device" "$APP"
  step 自带 "again $first 5" "更新外壳之后"
  start_mac; quit
  step 自带 back "Mac 回来"; quit
  arrived "$first" 5; arrived "$second" 22

  stop_mac
  local board total
  step 自带 "more 5" "Mac 又不在，写 5 笔"; read -r board total <<<"$answer"; quit
  local store; store=$(container)
  find "$store/Library/WebKit" -name '*.sqlite3' | grep -q . || { say "没过：网页的库不在以为的地方，这一步没有意义"; exit 1; }
  rm -rf "$store/Library/WebKit" "$store/Library/Caches/WebKit"; [ -d "$store/Library/Application Support/Unsent" ]
  start_mac
  step 自带 back "清掉网页的库之后"; quit
  arrived "$board" "$total"
  step 自带 back "再打开一次"; quit
  arrived "$board" "$total"

  # 搬家：先照升级之前那样，页面从 Mac 载入。用真的 .local 主机名，之后 Mac 换一个端口：旧地址不是正在用的那个，
  # 要自己找出来
  stop_mac; local after=$port; host=$(scutil --get LocalHostName).local; port=$((port + 1)); start_mac
  xcrun simctl uninstall "$device" $id; xcrun simctl install "$device" "$APP"
  launch "Mac 的" before
  for _ in $(seq 1 120); do grep -qa '^@@ BOARD' "$log" && break; sleep .25; done
  local moved; moved=$(sed -nE 's/^@@ BOARD ([0-9a-z-]+).*/\1/p' "$log" | head -1); [ -n "$moved" ] || { tail -20 "$log"; exit 1; }
  stop_mac; result "升级之前，Mac 不在时写 5 笔，和一个有半个表情的文字框"; quit; port=$after

  # 以前也用外壳打开过别的手写服务，那边也有没送到的：不搬、不删
  start_service; launch 刷题 "service 3 3"; heard SERVICE; stop_other; result "刷题页，服务不在时写 3 笔"; quit

  # 搬家超时，页面先开了，看旧库的那一步才回来：不能再往文件里接，更不能删旧的
  start_mac
  SIMCTL_CHILD_WB_SLOW_MOVE="look 26" launch 自带 "late 12"; result "搬家超时，先写着"; quit
  grep -qa '^@@ LATE look' "$log" || { say "没过：晚到的那一步没有回来，这一步没有意义"; exit 1; }
  grep -qa '没搬成.*CancellationError' "$log" || { say "没过：超时之后还在搬"; exit 1; }
  arrived "$moved" 14; stop_mac
  local point
  for point in kept written cleared; do # 接进文件之后、写进新地址之后、删掉旧的之后，都当场结束
    SIMCTL_CHILD_WB_STOP_MOVE=$point launch 自带 again
    for _ in $(seq 1 60); do grep -qa '^@@ STOPPED' "$log" && break; sleep .25; done
    grep -qa "^@@ STOPPED $point" "$log" || { say "没过：搬家没走到 $point"; tail -20 "$log"; exit 1; }
    kill_app
  done
  step 自带 "again $moved 20" "升级之后，搬家搬到一半被结束过三次"; quit
  start_mac
  step 自带 back "搬过来的送到 Mac"; quit
  arrived "$moved" 20
  step 自带 back "再打开一次"; quit
  arrived "$moved" 20
  stop_mac; start_service
  step 刷题 "service 0 3" "刷题服务回来，那边写的还在、送到了"; quit; stop_other
  host=127.0.0.1
  xcrun simctl uninstall "$device" $id; xcrun simctl shutdown "$device"; device=
}
for one in ${DEVICES:-wb-old wb-new}; do if [ -n "${SPEED:-}" ]; then speed "$one"; else check "$one"; fi; done
passed=1; say "都过了"
