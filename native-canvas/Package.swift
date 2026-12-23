// swift-tools-version:5.5
// 画布的计算和绘制，不含 App（App 用 project.yml 生成工程）。Linux 上只编译、测试 CanvasCore。
import PackageDescription

var targets: [Target] = [
    .target(name: "CanvasCore"),
    .testTarget(name: "CanvasCoreTests", dependencies: ["CanvasCore"]),
]
#if os(macOS)
targets += [
    .target(name: "CanvasRender", dependencies: ["CanvasCore"]),
    // 逐像素平均，调试版慢几十倍
    .target(name: "CanvasReference", dependencies: ["CanvasRender"], swiftSettings: [.unsafeFlags(["-O"])]),
    .executableTarget(name: "CanvasBench", dependencies: ["CanvasReference"]),
    .testTarget(name: "CanvasRenderTests", dependencies: ["CanvasReference"]),
]
#endif

let package = Package(name: "native-canvas", platforms: [.iOS(.v15), .macOS(.v11)], targets: targets)
