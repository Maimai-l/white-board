#!/bin/bash
# 原生画布和网页画布做一样的动作，在同一台模拟器里比：bash native-canvas/compare/run.sh <Python> <几次> [系统，默认 iOS-15-5]
#
# 要 Mac、Xcode、xcodegen（不在 PATH 里就设 XCODEGEN），先跑过 materials.py。
# 模拟器用这台 Mac 的显卡，屏幕固定 60 帧，触摸由程序生成：只看两边差多少、哪里掉帧，不当真机的数字，
# 延迟只能比两边差几帧。设了 NO_LAG 就不量延迟。服务端是自己起的，数据在临时目录里；模拟器用完就删。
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
mkdir -p "$out/L.app"
sed 's/webtest/lagtest/; s/>T</>L</g' "$root/tools/ipad_sim/Info.plist" >"$out/L.app/Info.plist"
xcrun -sdk iphonesimulator swiftc -parse-as-library -target arm64-apple-ios15.0-simulator -o "$out/L.app/L" "$here/lag-web.swift"
codesign -s - -f "$out/L.app" 2>/dev/null
swiftc -O -o "$out/lag-read" "$here/lag-read.swift"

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
xcrun simctl install "$device" "$out/L.app"

pids() { ps -axo pid,command | grep "$device\|RuntimeRoot" | grep -E "$processes" | grep -v grep | awk '{print $1}'; }
# 这几个进程一共占多少内存（MB）、到现在一共用了多少处理器时间（秒）
memory() {
  pids | while read -r pid; do footprint -p "$pid" 2>/dev/null | sed -nE 's/.*Footprint: ([0-9.]+) ([KMG]B).*/\1 \2/p'; done \
    | awk '{ sum += $2 == "KB" ? $1 / 1024 : $2 == "GB" ? $1 * 1024 : $1 } END { printf "%.0f", sum }'
}
cpu() { ps -o time= -p "$(pids | paste -sd, -)" | awk -F: '{ for (s = i = 0; ++i <= NF;) s = s * 60 + $i; sum += s } END { print sum }'; }
one() { # <记到哪里> <bundle id> <做完的标志> [启动参数…]；每个动作开始和结束时各看一次处理器时间
  local log=$1 app=$2 mark=$3 seen=0 line start=0; shift 3
  : >"$log"
  xcrun simctl launch --console-pty --terminate-running-process "$device" "$app" "$@" >"$log" 2>&1 &
  for _ in $(seq 1 2400); do
    line=$(grep -aoE "(开始|结束) [^ ：]+" "$log" | sed -n "$((seen + 1))p" | tr -d '\r' || true)
    if [ -n "$line" ]; then
      seen=$((seen + 1))
      if [[ $line == 开始* ]]; then start=$(cpu)
      else echo "${line#* } 用处理器 $(echo "$(cpu) $start" | awk '{ printf "%.0f", ($1 - $2) / 4 * 100 }')%"; fi
    else
      grep -qaE "$mark" "$log" && break; sleep .05
    fi
  done
}
for i in $(seq 1 "$times"); do
  echo "== 原生 第 $i 次"
  processes='NativeCanvas.app'
  one "$out/native-$i.txt" local.whiteboard.native-canvas "Replay 翻页：" -replay
  grep -aoE "(写字|荧光笔|拖动|缩放|翻页)：.*" "$out/native-$i.txt" || tail -5 "$out/native-$i.txt"
  echo "内存 $(memory) MB"
  xcrun simctl terminate "$device" local.whiteboard.native-canvas
  echo "== 网页 第 $i 次"
  processes='T.app/T|WebKit.(WebContent|GPU|Networking)'
  SIMCTL_CHILD_WB_URL="http://127.0.0.1:$port/?role=ipad" SIMCTL_CHILD_WB_JS="$(base64 <"$here/page.js" | tr -d '\n')" \
    one "$out/web-$i.txt" local.whiteboard.webtest "^@@ (OK|FAIL)"
  sleep 1
  grep -aE "FAIL|：" "$out/web-$i.txt" || tail -5 "$out/web-$i.txt"
  echo "内存 $(memory) MB"
  xcrun simctl io "$device" screenshot "$out/web-$i.png" >/dev/null 2>&1
  xcrun simctl terminate "$device" local.whiteboard.webtest
done

# 延迟：录下两边匀速写的三条线，看墨迹比同时挪的竖条晚多少
lag() { # <名字> <bundle id> [启动参数…]
  local name=$1 app=$2 log=$out/lag-$1.txt recorder; shift 2
  xcrun simctl io "$device" recordVideo --codec=h264 --force "$out/lag-$name.mp4" >/dev/null 2>&1 &
  recorder=$!
  SIMCTL_CHILD_WB_URL="http://127.0.0.1:$port/?role=ipad" \
    xcrun simctl launch --console-pty --terminate-running-process "$device" "$app" "$@" >"$log" 2>&1 &
  for _ in $(seq 1 240); do grep -qaE "Lag (写完|失败)" "$log" && break; sleep .25; done
  grep -a "Lag 失败" "$log" || true
  kill -INT "$recorder"; wait "$recorder" || true
  xcrun simctl terminate "$device" "$app"
  echo "延迟 $name $("$out/lag-read" "$out/lag-$name.mp4" 2>&1 | tail -1)"
}
[ -z "${NO_LAG:-}" ] || exit 0
for i in $(seq 1 "$times"); do
  lag "原生-$i" local.whiteboard.native-canvas -lag
  lag "网页-$i" local.whiteboard.lagtest
done
