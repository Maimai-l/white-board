#!/bin/sh
# 给外壳编译同步内核的静态库：sh ipad/kernel.sh <iphoneos|iphonesimulator> <放库的目录>。编译外壳时由 Xcode 跑（project.yml）。
# 要 rustup。编译过、源码没变就几乎不花时间。
# env -i：Xcode 的环境里 SDK 是 iPad 的，会被 cargo 拿去编译在这台 Mac 上跑的那几样。
set -eu
here="$(cd "$(dirname "$0")/../kernel" && pwd)"
case "$1" in
  iphoneos) target=aarch64-apple-ios ;;
  iphonesimulator) target=aarch64-apple-ios-sim ;;
  *) echo "ipad/kernel.sh：不认识 $1" >&2; exit 1 ;;
esac
mkdir -p "$2"
cd "$here"
set -- "$2" PATH="$HOME/.cargo/bin:/opt/homebrew/opt/rustup/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" HOME="$HOME" \
  TMPDIR="${TMPDIR:-/tmp}" IPHONEOS_DEPLOYMENT_TARGET=15.0 ${DEVELOPER_DIR:+DEVELOPER_DIR="$DEVELOPER_DIR"} \
  ${CARGO_TARGET_DIR:+CARGO_TARGET_DIR="$CARGO_TARGET_DIR"}
out="$1"; shift
env -i "$@" rustup target add "$target"
env -i "$@" cargo rustc --locked --release --lib --crate-type staticlib --target "$target"
cp "${CARGO_TARGET_DIR:-$here/target}/$target/release/libwhiteboard_kernel.a" "$out/"
