#!/bin/bash
# 在 iPad 模拟器里检查界面，在测试 Mac 上跑：bash tools/ipad_sim/check.sh <一份 PDF> [Python]
#
# CI 里的 WebKit 是最新的，用户的 iPad 停在 iPadOS 15.6：同一份样式两边排出来可能不一样。这里在 iOS 15 和
# 最新的模拟器里各走一遍主要界面（tour.js），比每个控件的大小（compare.py），
# 每个界面各截一张图拼成对照图（sheet.png，左边旧、右边新）：多出来的图标、颜色不对这些比大小比不出来，要看一遍。
# 结果在 test-results/ipad-sim/。
#
# 发正式版之前比两版：check.sh <一份 PDF> <Python> <候选的 Whiteboard.app> <上一个正式版的 Whiteboard.app> [<认领文件>]
# 两个安装包在 iOS 15 上各走一遍同样的界面，截图逐张比，列出所有变了的地方（compare_screens.py，并排图在 diff/）。
# 每处都要写明为什么变，否则返回值不是 0。Python 要有 Pillow。
#
# 服务端是自己起的，数据在临时目录里，不碰这台机器上的白板。模拟器怎么装见 docs/agent/pitfalls/devices.zh-CN.md。
set -euo pipefail
pdf=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); python=${2:-python3}
app_new=${3:-}; app_old=${4:-}; claims=${5:-}
[ -z "$claims" ] || claims=$(cd "$(dirname "$claims")" && pwd)/$(basename "$claims")
for app in "$app_new" "$app_old"; do
  [ -z "$app" ] || [ -x "$app/Contents/MacOS/Whiteboard" ] || { echo "不是安装包：$app" >&2; exit 2; }
done
[ -z "$app_new" ] || [ -n "$app_old" ] || { echo "还要给上一个正式版的安装包" >&2; exit 2; }
[ -z "$app_new" ] || { app_new=$(cd "$app_new" && pwd); app_old=$(cd "$app_old" && pwd); }
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../.." && pwd); cd "$root"
out=$root/test-results/ipad-sim; rm -rf "$out"; mkdir -p "$out/T.app"
port=18950; server=; booted=()
stop_server() {
  [ -z "$server" ] || { kill "$server" && wait "$server"; } 2>/dev/null || true
  server=
}
finish() {
  stop_server
  for device in ${booted[@]+"${booted[@]}"}; do xcrun simctl shutdown "$device" 2>/dev/null || true; done
}
trap finish EXIT

cp "$here/Info.plist" "$out/T.app/"
xcrun -sdk iphonesimulator swiftc -target arm64-apple-ios15.0-simulator -o "$out/T.app/T" "$here/main.swift"
codesign -s - -f "$out/T.app" 2>/dev/null

serve() { # <命令…>：数据每次从头建，里面只有那份 PDF
  stop_server
  rm -rf "$out/home"; mkdir -p "$out/home"
  HOME=$out/home CFFIXED_USER_HOME=$out/home "$@" --headless --no-mdns --no-bonjour --port $port \
    --data-dir "$out/home/data" >"$out/server.txt" 2>&1 &
  server=$!
  for _ in $(seq 1 60); do curl -sf "http://127.0.0.1:$port/api/boards" >/dev/null && break; sleep .5; done
  curl -sf --data-binary "@$pdf" "http://127.0.0.1:$port/api/doc?name=ipad-sim.pdf" >/dev/null
}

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
  xcrun simctl bootstatus "$2" -b >/dev/null; booted+=("$2")
  xcrun simctl status_bar "$2" override --time 9:41 # 两次截的图里时间一样
  xcrun simctl install "$2" "$out/T.app"
  : >"$out/$1.txt" # 下面一开始就读它
  rm -rf "$out/taken"; mkdir "$out/taken"
  SIMCTL_CHILD_WB_TAKEN="$out/taken" SIMCTL_CHILD_WB_URL="http://127.0.0.1:$port/?role=ipad" SIMCTL_CHILD_WB_JS="$(base64 <"$here/tour.js" | tr -d '\n')" \
    perl -e 'alarm 300; exec @ARGV' xcrun simctl launch --console-pty "$2" local.whiteboard.webtest >"$out/$1.txt" 2>&1 &
  local app=$!
  local taken=0 name
  for _ in $(seq 1 1000); do
    name=$(sed -nE 's/^@@ SHOT ([a-z-]+).*/\1/p' "$out/$1.txt" | sed -n "$((taken + 1))p")
    if [ -n "$name" ]; then
      xcrun simctl io "$2" screenshot "$out/$1-$name.png" >/dev/null 2>&1; : >"$out/taken/$name"; taken=$((taken + 1))
    else
      grep -qE "^@@ (OK|FAIL)" "$out/$1.txt" && break; sleep .25
    fi
  done
  xcrun simctl terminate "$2" local.whiteboard.webtest 2>/dev/null || true
  kill $app 2>/dev/null || true
  grep -a "^@@ iOS" "$out/$1.txt"
  xcrun simctl shutdown "$2"
}
old=$(device wb-old iPad-Air--4th-generation- '^iOS 15')
if [ -n "$app_new" ]; then
  for side in old new; do
    app=app_$side; serve "${!app}/Contents/MacOS/Whiteboard"; run $side "$old"
    grep -q "^@@ OK" "$out/$side.txt" || { echo "没走完，没法比：" >&2; tail -3 "$out/$side.txt" >&2; exit 2; }
    mkdir "$out/$side"
    for shot in "$out/$side"-*.png; do mv "$shot" "$out/$side/${shot##*/"$side"-}"; done
    # 屏幕最下面那条横线是系统画的，过一会儿自己变淡，深浅只看截图的时刻：两版都涂掉再比
    "$python" - "$out/$side" <<'PY'
import sys
from pathlib import Path

from PIL import Image

for path in Path(sys.argv[1]).glob("*.png"):
    shot = Image.open(path).convert("RGB")
    wide, high = shot.size
    shot.paste((128, 128, 128), (wide // 3 - 2, high - 28, wide * 2 // 3 + 2, high - 12))
    shot.save(path)
PY
  done
  "$python" tools/compare_screens.py "$out/old" "$out/new" "$out/diff" ${claims:+"$claims"}
  exit
fi
# iPadOS 18 的状态栏和 15 一样高；26 的高 8 点，每个界面都会差这 8 点
new=$(device wb-new iPad-Air-11-inch-M2 '^iOS 18')
serve "$python" run.py
run old "$old"; run new "$new"
"$python" "$here/sheet.py" "$out"
"$python" "$here/compare.py" "$out/old.txt" "$out/new.txt"
