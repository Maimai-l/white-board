#!/bin/bash
# 在 Mac 上运行（要 Xcode 和 rustup）：给 Mac、iPad、模拟器各编译一份，合成一个 xcframework，Package.swift 会用它。
#
#     kernel/swift/xcframework.sh
set -euo pipefail
cd "$(dirname "$0")/.."
targets=(aarch64-apple-darwin x86_64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim)
target_dir="${CARGO_TARGET_DIR:-$PWD/target}"
# 和两个应用的最低系统一致
export MACOSX_DEPLOYMENT_TARGET=11.0 IPHONEOS_DEPLOYMENT_TARGET=15.0

rustup target add "${targets[@]}"
for target in "${targets[@]}"; do
    cargo rustc --locked --release --lib --crate-type staticlib --target "$target"
done

out=swift/build
rm -rf "$out"
mkdir -p "$out/include" "$out/mac"
cp include/whiteboard_kernel.h "$out/include/"
printf 'module CWhiteboardKernel {\n    header "whiteboard_kernel.h"\n    export *\n}\n' > "$out/include/module.modulemap"
lib=release/libwhiteboard_kernel.a
lipo -create -output "$out/mac/libwhiteboard_kernel.a" \
    "$target_dir/aarch64-apple-darwin/$lib" "$target_dir/x86_64-apple-darwin/$lib"
xcodebuild -create-xcframework \
    -library "$out/mac/libwhiteboard_kernel.a" -headers "$out/include" \
    -library "$target_dir/aarch64-apple-ios/$lib" -headers "$out/include" \
    -library "$target_dir/aarch64-apple-ios-sim/$lib" -headers "$out/include" \
    -output "$out/WhiteboardKernel.xcframework"
