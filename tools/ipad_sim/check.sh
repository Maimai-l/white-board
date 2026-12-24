#!/bin/bash
# 在 iPad 模拟器里检查界面，在测试 Mac 上跑：bash tools/ipad_sim/check.sh <一份 PDF> [Python]
#
# CI 里的 WebKit 是最新的，用户的 iPad 停在 iPadOS 15.6：同一份样式两边排出来可能不一样。这里在 iOS 15 和
# 最新的模拟器里各走一遍主要界面（tour.js），比每个控件的大小（compare.py），
# 每个界面各截一张图拼成对照图（sheet.png，左边旧、右边新）：多出来的图标、颜色不对这些比大小比不出来，要看一遍。
# 结果在 test-results/ipad-sim/。
# 服务端是自己起的，数据在临时目录里，不碰这台机器上的白板。模拟器怎么装见 docs/agent/pitfalls/devices.zh-CN.md。
set -euo pipefail
pdf=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); python=${2:-python3}
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../.." && pwd); cd "$root"
out=$root/test-results/ipad-sim; rm -rf "$out"; mkdir -p "$out/T.app" "$out/home"
port=18950; server=; booted=()
finish() {
  [ -z "$server" ] || { kill "$server" && wait "$server"; } 2>/dev/null || true
  for device in ${booted[@]+"${booted[@]}"}; do xcrun simctl shutdown "$device" 2>/dev/null || true; done
}
trap finish EXIT

cp "$here/Info.plist" "$out/T.app/"
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios15.0-simulator -o "$out/T.app/T" "$here/main.swift"
codesign -s - -f "$out/T.app" 2>/dev/null

HOME=$out/home CFFIXED_USER_HOME=$out/home "$python" run.py --headless --no-mdns --no-bonjour --port $port \
  --data-dir "$out/home/data" >"$out/server.txt" 2>&1 &
server=$!
for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$port/api/boards" >/dev/null && break; sleep .5; done
curl -sf --data-binary "@$pdf" "http://127.0.0.1:$port/api/doc?name=ipad-sim.pdf" >/dev/null

# 名字、机型、系统：两台的屏幕都是 820×1180。没有就新建，建过的留着用
device() { # <名字> <机型> <系统的正则>
  local id; id=$(xcrun simctl list devices | sed -nE "s/^ *$1 \(([0-9A-F-]{36})\).*/\1/p" | head -1)
  if [ -z "$id" ]; then
    local runtime; runtime=$(xcrun simctl list runtimes | grep -E "$3" | tail -1 | sed -E 's/.* - //')
    [ -n "$runtime" ] || { echo "没有装这个系统的模拟器：$3" >&2; return 1; }
    id=$(xcrun simctl create "$1" "com.apple.CoreSimulator.SimDeviceType.$2" "$runtime")
  fi
  echo "$id"
}
run() { # <结果的名字> <设备号>
  xcrun simctl boot "$2"; booted+=("$2"); xcrun simctl bootstatus "$2" >/dev/null
  xcrun simctl install "$2" "$out/T.app"
  : >"$out/$1.txt" # 下面一开始就读它
  SIMCTL_CHILD_WB_URL="http://127.0.0.1:$port/?role=ipad" SIMCTL_CHILD_WB_JS="$(base64 <"$here/tour.js" | tr -d '\n')" \
    perl -e 'alarm 120; exec @ARGV' xcrun simctl launch --console-pty "$2" local.whiteboard.webtest >"$out/$1.txt" 2>&1 &
  local app=$!
  local taken=0 name
  for _ in $(seq 1 400); do
    name=$(sed -nE 's/^@@ SHOT ([a-z-]+).*/\1/p' "$out/$1.txt" | sed -n "$((taken + 1))p")
    if [ -n "$name" ]; then
      xcrun simctl io "$2" screenshot "$out/$1-$name.png" >/dev/null 2>&1; taken=$((taken + 1))
    else
      grep -qE "^@@ (OK|FAIL)" "$out/$1.txt" && break; sleep .25
    fi
  done
  xcrun simctl terminate "$2" local.whiteboard.webtest 2>/dev/null || true
  kill $app 2>/dev/null || true
  grep -a "^@@ iOS" "$out/$1.txt"
  xcrun simctl shutdown "$2"
}
old=$(device wb-old iPad-Air--4th-generation- '^iOS 15'); new=$(device wb-new iPad-Air-11-inch-M2 '^iOS')
run old "$old"; run new "$new"
"$python" "$here/sheet.py" "$out"
"$python" "$here/compare.py" "$out/old.txt" "$out/new.txt"
