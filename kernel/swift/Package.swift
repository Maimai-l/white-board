// swift-tools-version:5.9
// 同步内核的 Swift 包（原型）。怎么编译见 kernel/README.zh-CN.md。
import Foundation
import PackageDescription

let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
// swift/xcframework.sh 做出来的：Mac、iPad、模拟器各一份。没有它时用本机 cargo 编译的那份（只能给本机用）
let framework = "build/WhiteboardKernel.xcframework"
let packaged = FileManager.default.fileExists(atPath: here.appendingPathComponent(framework).path)

let package = Package(
    name: "WhiteboardKernel",
    platforms: [.macOS(.v11), .iOS(.v15)],
    products: [.library(name: "WhiteboardKernel", targets: ["WhiteboardKernel"])],
    targets: [
        packaged
            ? .binaryTarget(name: "CWhiteboardKernel", path: framework)
            : .systemLibrary(name: "CWhiteboardKernel"),
        .target(name: "WhiteboardKernel", dependencies: ["CWhiteboardKernel"]),
        .executableTarget(name: "Demo", dependencies: ["WhiteboardKernel"]),
    ]
)
