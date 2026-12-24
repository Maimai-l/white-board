#!/bin/bash
# 编译小测试 App，在测试 Mac 上跑：bash tools/ipad_probe/build.sh <输出目录> <构建号> [sim]
#
# 有 sim 时编译模拟器用的 Probe.app；没有时编译真机版，伪签名后打成 Probe-<构建号>.tipa（做法和
# .github/actions/ipad-shell 一样）。xcodegen 和 ldid 不在 PATH 里时用 XCODEGEN、LDID 指定。
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../.." && pwd)
mkdir -p "$1"; out=$(cd "$1" && pwd); build=$2; sdk=iphoneos
[ "${3:-}" = sim ] && sdk=iphonesimulator
src=$out/src; rm -rf "$src"; mkdir -p "$src"
cp -R "$here/App" "$here/web" "$here/project.yml" "$here/Info.plist" "$src/"
cp "$root/ipad/Whiteboard/PencilCapture.swift" "$src/App/"           # 采样的代码和正式外壳是同一份
cp -R "$root/packages/inksync/inksync/web" "$src/web/inksync"         # 手写板和正式的是同一份
echo 'export const VERSION = "probe"; export const BUILD = "probe";' >"$src/web/inksync/version.js"
(cd "$src" && "${XCODEGEN:-xcodegen}" generate -q)
xcodebuild -quiet -project "$src/Probe.xcodeproj" -target Probe -configuration Release -sdk $sdk -arch arm64 \
  SYMROOT="$out/build" OBJROOT="$out/obj" CURRENT_PROJECT_VERSION="$build" \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build
app=$out/build/Release-$sdk/Probe.app
if [ $sdk = iphonesimulator ]; then
  codesign -s - -f "$app"; echo "$app"; exit
fi
"${LDID:-ldid}" -S "$app/Probe"
rm -rf "$out/ipa"; mkdir -p "$out/ipa/Payload"; cp -R "$app" "$out/ipa/Payload/"
tipa=$out/Probe-$build.tipa; rm -f "$tipa"
(cd "$out/ipa" && env -u ZIP -u ZIPOPT zip -qry "$tipa" Payload)
shasum -a 256 "$tipa"
