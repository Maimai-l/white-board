#!/bin/bash
# 原生画布和网页画布做一样的动作，在同一台模拟器里比：bash native-canvas/compare/run.sh <Python> <几次> [系统，默认 iOS-15-5]
#
# 要 Mac、Xcode、xcodegen（不在 PATH 里就设 XCODEGEN），先跑过 materials.py。
# 模拟器用这台 Mac 的显卡，屏幕固定 60 帧，触摸由程序生成：只看两边差多少、哪里掉帧，不当真机的数字，
# 延迟量不出来。服务端是自己起的，数据在临时目录里；模拟器用完就删。
set -euo pipefail
python=$1; times=$2; system=${3:-iOS-15-5}
here=$(cd "$(dirname "$0")" && pwd); canvas=$(dirname "$here"); root=$(dirname "$canvas")
out=$canvas/build/compare; rm -rf "$out"; mkdir -p "$out/T.app" "$out/home/data/boards"
port=18951; server=; device=
finish() {
  [ -z "$server" ] || { kill "$server" && wait "$server"; } 2>/dev/null || true
  [ -z "$device" ] || { xcrun simctl shutdown "$device"; xcrun simctl delete "$device"; } 2>/dev/null || true
}
trap finish EXIT

cd "$canvas"
"${XCODEGEN:-xcodegen}" generate >/dev/null
xcodebuild build -project NativeCanvas.xcodeproj -scheme NativeCanvas -configuration Release -sdk iphonesimulator \
  -destination "generic/platform=iOS Simulator" -derivedDataPath "$out/derived" ARCHS=arm64 CODE_SIGNING_ALLOWED=NO >"$out/build.log" 2>&1 \
  || { grep error: "$out/build.log"; exit 1; }
cp "$root/tools/ipad_sim/Info.plist" "$out/T.app/"
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios15.0-simulator -o "$out/T.app/T" "$root/tools/ipad_sim/main.swift"
codesign -s - -f "$out/T.app" 2>/dev/null

cp "$canvas/materials/写满笔迹.wbz" "$out/home/data/boards/canvas-comparison.wbz"
cd "$root"
HOME=$out/home CFFIXED_USER_HOME=$out/home "$python" run.py --headless --no-mdns --no-bonjour --port $port \
  --data-dir "$out/home/data" >"$out/server.txt" 2>&1 &
server=$!
for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$port/api/boards" >/dev/null && break; sleep .5; done
curl -sf --data-binary "@$canvas/materials/40 页论文.pdf" "http://127.0.0.1:$port/api/doc?name=40%20%E9%A1%B5%E8%AE%BA%E6%96%87.pdf" >/dev/null

device=$(xcrun simctl create canvas-compare com.apple.CoreSimulator.SimDeviceType.iPad-Air--4th-generation- "com.apple.CoreSimulator.SimRuntime.$system")
xcrun simctl bootstatus "$device" -b >/dev/null
xcrun simctl install "$device" "$out/derived/Build/Products/Release-iphonesimulator/NativeCanvas.app"
xcrun simctl install "$device" "$out/T.app"

# 占多少内存：这个模拟器里几个进程的 footprint（MB）
memory() { # <进程名的正则>
  ps -axo pid,command | grep "$device\|RuntimeRoot" | grep -E "$1" | grep -v grep | awk '{print $1}' \
    | while read -r pid; do footprint -p "$pid" 2>/dev/null | sed -nE 's/.*Footprint: ([0-9.]+) ([KMG]B).*/\1 \2/p'; done \
    | awk '{ sum += $2 == "KB" ? $1 / 1024 : $2 == "GB" ? $1 * 1024 : $1 } END { printf "%.0f", sum }'
}
one() { # <记到哪里> <bundle id> <做完的标志> [启动参数…]
  local log=$1 app=$2 mark=$3; shift 3
  : >"$log"
  xcrun simctl launch --console-pty --terminate-running-process "$device" "$app" "$@" >"$log" 2>&1 &
  local launched=$!
  for _ in $(seq 1 480); do grep -qE "$mark" "$log" && break; sleep .25; done
}
for i in $(seq 1 "$times"); do
  echo "== 原生 第 $i 次"
  one "$out/native-$i.txt" local.whiteboard.native-canvas "Replay 翻页" -replay
  grep -aoE "(写字|拖动|缩放|翻页)：.*" "$out/native-$i.txt" || tail -5 "$out/native-$i.txt"
  echo "内存 $(memory 'NativeCanvas.app') MB"
  xcrun simctl terminate "$device" local.whiteboard.native-canvas
  echo "== 网页 第 $i 次"
  SIMCTL_CHILD_WB_URL="http://127.0.0.1:$port/?role=ipad" SIMCTL_CHILD_WB_JS="$(base64 <"$here/page.js" | tr -d '\n')" \
    one "$out/web-$i.txt" local.whiteboard.webtest "^@@ (OK|FAIL)"
  sleep 1
  grep -aE "FAIL|：" "$out/web-$i.txt" || tail -5 "$out/web-$i.txt"
  echo "内存 $(memory 'T.app/T|WebKit.(WebContent|GPU|Networking)') MB"
  xcrun simctl io "$device" screenshot "$out/web-$i.png" >/dev/null 2>&1
  xcrun simctl terminate "$device" local.whiteboard.webtest
done
