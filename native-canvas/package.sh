#!/bin/sh
# 编译原生画布并打成 .tipa（伪签名，用 TrollStore 装）。做法同 .github/actions/ipad-shell。
# 先跑过 materials.py 和 xcodegen generate；要有 Xcode 和 ldid。
set -eu
cd "$(dirname "$0")"
xcodebuild -project NativeCanvas.xcodeproj -target NativeCanvas -configuration Release -sdk iphoneos \
  SYMROOT="$PWD/build" CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build
app=build/Release-iphoneos/NativeCanvas.app
ldid -S "$app/NativeCanvas"
rm -rf build/ipa build/NativeCanvas.tipa
mkdir -p build/ipa/Payload
cp -R "$app" build/ipa/Payload/
(cd build/ipa && env -u ZIP -u ZIPOPT zip -qry ../NativeCanvas.tipa Payload)
ls -l build/NativeCanvas.tipa
