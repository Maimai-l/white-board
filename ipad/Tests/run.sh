#!/bin/sh
# 在 Mac 上编译并运行外壳连接逻辑的用例（main.swift）。编译外壳时由 Xcode 先跑一遍（project.yml）。
# env -i：Xcode 的环境里 SDK 是 iPad 的，这里要的是给 Mac 自己跑的程序。
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
out="$(mktemp -d)"
trap 'rm -rf "$out"' EXIT
env -i PATH="/usr/bin:/bin" HOME="$HOME" TMPDIR="${TMPDIR:-/tmp}" ${DEVELOPER_DIR:+DEVELOPER_DIR="$DEVELOPER_DIR"} \
  xcrun --sdk macosx swiftc -o "$out/tests" \
  "$here/../Whiteboard/MacAddress.swift" "$here/../Whiteboard/ConnectionPlan.swift" \
  "$here/../Whiteboard/PageAddress.swift" "$here/../Whiteboard/KeptFile.swift" \
  "$here/../Whiteboard/PageDrawing.swift" "$here/../Whiteboard/Exporting.swift" "$here/../Whiteboard/OwnFiles.swift" "$here/../Whiteboard/Paired.swift" \
  "$here/../Whiteboard/PairRequest.swift" \
  "$here/main.swift"
"$out/tests"
