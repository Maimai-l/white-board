// 两台「设备」各开一个目录，离线时各改各的，再互相同步。给一个 .wbz 的路径就再试导入导出。
import Foundation
import WhiteboardKernel

func check(_ ok: Bool, _ what: String) {
    print(ok ? "对  " : "错  ", what)
    if !ok { exit(1) }
}

let root = FileManager.default.temporaryDirectory.appendingPathComponent("wbk-demo-\(UUID().uuidString)")
defer { try? FileManager.default.removeItem(at: root) }

func words(_ kernel: Kernel) throws -> String {
    let strokes = try kernel.snapshot("b")?["strokes"] as? [[String: Any]] ?? []
    return strokes.compactMap { $0["x"] as? String }.joined()
}

func sync(_ one: Kernel, _ other: Kernel) throws {
    for (from, to) in [(one, other), (other, one)] {
        if let changes = try from.changes(for: to.have()) {
            check(try to.merge(changes).isEmpty, "收到的都合进去了")
        }
    }
}

let mac = try Kernel(directory: root.appendingPathComponent("mac"))
let pad = try Kernel(directory: root.appendingPathComponent("pad"))
_ = try mac.open("b", create: ["name": "示例"])
let box: [String: Any] = [
    "id": "t", "tool": "text", "color": "#112233", "w": 1, "dev": "mac", "fs": 18, "x": "买牛奶",
    "p": [0, 0, 0, 200, 40, 0],
]
check(try mac.apply("b", cid: "c1", op: ["op": "add", "strokes": [box]]).status == "applied", "新建文字框")
try sync(mac, pad)
check(try words(pad) == "买牛奶", "另一台看得到")

try mac.type("b", cid: "c2", box: "t", at: 1, delete: 0, insert: "两盒")
try pad.type("b", cid: "c3", box: "t", at: 3, delete: 0, insert: "和鸡蛋")
try sync(mac, pad)
check(try words(mac) == "买两盒牛奶和鸡蛋" && words(pad) == words(mac), "离线各打各的，都留下：\(try words(mac))")
check(try mac.apply("b", cid: "c2", op: ["op": "clear"]).status == "unchanged", "同一个 cid 只做一次")
check(try mac.apply("b", cid: "c4", op: ["op": "nonsense"]).status == "rejected", "不合法的拒绝")

check(try mac.flush().isEmpty, "存盘")
let saved = try mac.takeEvents().contains { if case .saved("b", _) = $0 { return true } else { return false } }
check(saved, "说存好了")
do {
    _ = try Kernel(directory: root.appendingPathComponent("mac"))
    check(false, "同一个目录不能开两次")
} catch {
    check(true, "同一个目录不能开两次：\(error)")
}

if let path = CommandLine.arguments.dropFirst().first {
    try mac.importFile("old", Data(contentsOf: URL(fileURLWithPath: path)))
    let first = try mac.snapshot("old")?["strokes"] as? NSArray
    guard let file = try mac.exportFile("old") else { fatalError("导不出来") }
    try pad.importFile("again", file)
    check(first == (try pad.snapshot("again")?["strokes"] as? NSArray), "\(path) 导入再导出，\(first?.count ?? 0) 笔一样")
}
print("全部通过")
