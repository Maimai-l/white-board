// 不用手写的几项检查。每个函数返回要显示的文字，出错就抛。
import UIKit
import WebKit

let buildNumber = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"
let environment = ProcessInfo.processInfo.environment

func now() -> String {
    let format = DateFormatter()
    format.locale = Locale(identifier: "zh_CN")
    format.dateFormat = "yyyy-MM-dd HH:mm:ss"
    return format.string(from: Date())
}

@MainActor
struct Checks {
    let parent: UIView
    let loopback: Loopback

    /// 把 checks.js 整份放进页面，再跑一句。
    private func run(_ web: Web, _ call: String, _ arguments: [String: Any] = [:]) async throws -> String {
        let source = String(decoding: try Assets.read("checks.js").0, as: UTF8.self)
        return try await web.run(source + "\nreturn await \(call);", arguments)
    }

    /// 一步出错不挡住后面的，错误写在那一行。
    private func attempt(_ name: String, _ work: () async throws -> String) async -> String {
        do { return "\(name)：\(try await work())" } catch { return "\(name)：失败，\(error.localizedDescription)" }
    }

    // MARK: 1 覆盖安装

    /// 每个构建第一次打开时各写一行；先读后写，显示的是打开那一刻已经有的。
    func survival() async -> String {
        let line = "构建 \(buildNumber) 写于 \(now())"
        func next(_ old: String) -> String? {
            old.split(separator: "\n").contains { $0.hasPrefix("构建 \(buildNumber) ") } ? nil : old.isEmpty ? line : old + "\n" + line
        }
        var found: [(String, String)] = []
        for (name, folder) in [("Documents", FileManager.SearchPathDirectory.documentDirectory), ("Application Support", .applicationSupportDirectory)] {
            do {
                let directory = try FileManager.default.url(for: folder, in: .userDomainMask, appropriateFor: nil, create: true)
                let file = directory.appendingPathComponent("probe-marks.txt")
                let old = FileManager.default.fileExists(atPath: file.path) ? try String(contentsOf: file, encoding: .utf8) : ""
                try next(old).map { try $0.write(to: file, atomically: true, encoding: .utf8) }
                found.append((name, old))
            } catch { found.append((name, "失败，\(error.localizedDescription)")) }
        }
        let old = UserDefaults.standard.string(forKey: "probe-marks") ?? ""
        if let text = next(old) { UserDefaults.standard.set(text, forKey: "probe-marks") }
        found.append(("UserDefaults", old))
        do {
            let web = Web(in: parent)
            defer { web.close() }
            try await web.open(ownOrigin + "/blank.html")
            let data = Data(try await run(web, "marks(build, line)", ["build": buildNumber, "line": line]).utf8)
            let read = try JSONDecoder().decode([String: String].self, from: data)
            found.append(("网页 IndexedDB", read["idb"] ?? "?"))
            found.append(("网页 localStorage", read["ls"] ?? "?"))
        } catch { found.append(("网页的库", "失败，\(error.localizedDescription)")) }
        let other = "构建 "
        return found.map { name, text in
            let before = text.split(separator: "\n").filter { $0.hasPrefix(other) && !$0.hasPrefix("构建 \(buildNumber) ") }
            let verdict = text.hasPrefix("失败") ? "" : text.isEmpty ? "没有记录" : before.isEmpty ? "只有这个构建自己写的" : "还在，读到别的构建写的"
            return "\(name)：\(verdict)\n" + (text.isEmpty ? "" : "    " + text.replacingOccurrences(of: "\n", with: "\n    ") + "\n")
        }.joined() + "App 的数据目录 \(NSHomeDirectory())"
    }

    // MARK: 2 存在哪里

    func places() async -> String {
        let home = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true)
        let keys: Set<URLResourceKey> = [.isPurgeableKey, .isExcludedFromBackupKey]
        func describe(_ path: String) -> String {
            let url = home.appendingPathComponent(path)
            guard FileManager.default.fileExists(atPath: url.path) else { return "\(path)：还没有" }
            do {
                let values = try url.resourceValues(forKeys: keys)
                let purge = values.isPurgeable.map { $0 ? "是" : "否" } ?? "系统没说"
                let skip = values.isExcludedFromBackup.map { $0 ? "是" : "否" } ?? "系统没说"
                return "\(path)：可清除 \(purge)，不备份 \(skip)"
            } catch { return "\(path)：失败，\(error.localizedDescription)" }
        }
        var lines = ["Documents", "Library/Application Support", "Library/Preferences", "Library/WebKit", "Library/Caches", "tmp"].map(describe)
        // 网页的库真正在哪些文件里
        let files = FileManager.default.enumerator(atPath: home.path + "/Library")?.compactMap { $0 as? String } ?? []
        let stores = files.filter { $0.hasSuffix(".sqlite3") || $0.hasSuffix(".localstorage") }
        lines.append("网页的库的文件 \(stores.count) 个")
        lines += stores.sorted().prefix(12).map { describe("Library/" + $0) }
        lines.append(await attempt("网页自己说的") {
            let web = Web(in: parent)
            defer { web.close() }
            try await web.open(ownOrigin + "/blank.html")
            return "\n" + (try await run(web, "quota()"))
        })
        do {
            let free = try home.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage ?? 0
            lines.append("还能用的空间 \(free / 1_000_000) MB")
        } catch { lines.append("还能用的空间：失败，\(error.localizedDescription)") }
        return lines.joined(separator: "\n")
    }

    /// 附带：页面换成自定义协议以后，POST 和 WebSocket 还能不能用。
    func extras() async -> String {
        await attempt("自定义协议的页面") {
            try await loopback.start()
            let web = Web(in: parent)
            defer { web.close() }
            try await web.open(ownOrigin + "/blank.html")
            var sockets = ["ws://127.0.0.1:\(loopbackPort + 1)/"]
            if let old = environment["WB_OLD"] { sockets.append(old.replacingOccurrences(of: "http:", with: "ws:") + "/ws") }
            var text = try await run(web, "extras(sockets)", ["sockets": sockets])
            // 由 App 自己连（不带来源），看真的服务收不收
            for address in sockets {
                text += "\n" + (await attempt("App 自己连 \(address)") {
                    let task = URLSession.shared.webSocketTask(with: URL(string: address)!)
                    task.resume()
                    defer { task.cancel(with: .goingAway, reason: nil) }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 5) { task.cancel() } // 一直没有回音也要有结果
                    try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
                        task.sendPing { error in if let error = error { done.resume(throwing: error) } else { done.resume() } }
                    }
                    return "连上了"
                })
            }
            await loopback.stop()
            return "\n" + text
        }
    }

    // MARK: 4 搬没发出去的笔迹

    /// 旧地址用 127.0.0.1 的小服务代替 Mac；WB_OLD 可以换成别的地址（只在模拟器里用）。
    func move(strokes: Int = 1000) async -> String {
        let old = environment["WB_OLD"] ?? loopbackOrigin
        let blank = "<!DOCTYPE html><meta charset=utf-8><title>旧地址</title>"
        var lines: [String] = []
        func step(_ name: String, _ work: (Web) async throws -> String) async {
            let start = Date()
            let web = Web(in: parent)
            let text = await attempt(name) { try await work(web) }
            web.close()
            lines.append(text + "（\(Int(Date().timeIntervalSince(start) * 1000)) 毫秒）")
        }
        func summary(_ json: String) -> String {
            struct Dump: Decodable { let origin: String, ls: [String: String] }
            let count = json.components(separatedBy: "\"op:c").count - 1
            let part = (try? JSONDecoder().decode(Dump.self, from: Data(json.utf8)))?.ls.keys.filter { $0.contains("left:") }.count
            return "待发 \(count) 笔，localStorage 里 \(part.map(String.init) ?? "读不出") 份，共 \(json.utf8.count / 1000) KB"
        }

        await step("开始前旧地址里有的（上次跑剩下的）") { web in
            try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: old)) }
            return summary(try await run(web, "dump()"))
        }
        await step("旧地址连得上时写队列") { web in
            if environment["WB_OLD"] == nil { try await loopback.start() }
            // 只要这个来源的一个空文档：404 也是。它写明是 UTF-8，iOS 15.5 上不写明的话 import 进来的中文会读坏
            try await web.open(old + "/nothing")
            return try await run(web, "seed(base, count)", ["base": old, "count": strokes])
        }
        if environment["WB_OLD"] == nil { await loopback.stop() } else {
            // 真的白板服务会查来源：旧地址的页面连得上，自定义协议的连不上（见「附」那一段）
            await step("旧地址的页面用 App 里带的代码，连真的服务") { web in
                try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: old)) }
                return try await run(web, "socket(url)", ["url": old.replacingOccurrences(of: "http:", with: "ws:") + "/ws"])
            }
            await waitUntilGone(old)
        }
        await step("旧地址停掉以后，照常打开它") { web in
            try await web.open(old + "/nothing")
            return "居然打开了"
        }
        await step("自定义协议的页面直接读（应当没有）") { web in
            try await web.open(ownOrigin + "/blank.html")
            _ = try await run(web, "wipe()")
            return try await run(web, "readBack(base)", ["base": ownOrigin])
        }
        await step("同一台、端口不同（应当没有）") { web in
            try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: "http://127.0.0.1:18970")) }
            return summary(try await run(web, "dump()"))
        }
        lines.append("让自定义协议顶替 http：WKWebView \(WKWebView.handlesURLScheme("http") ? "已经自己管 http，登记会直接崩" : "允许登记 http")")
        await step("办法甲 loadHTMLString 加旧地址") { web in
            try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: old)) }
            return summary(try await run(web, "dump()"))
        }
        await step("办法乙 loadSimulatedRequest") { web in
            try await web.load { _ = $0.loadSimulatedRequest(URLRequest(url: URL(string: old)!), responseHTML: blank) }
            return summary(try await run(web, "dump()"))
        }
        await step("办法丙 旧地址的页面用 App 里带的代码") { web in
            try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: old)) }
            return try await run(web, "readBack(base)", ["base": ownOrigin])
        }
        for time in ["搬过去", "再搬一次（应当一样）"] {
            await step(time) { web in
                try await web.load { _ = $0.loadHTMLString(blank, baseURL: URL(string: old)) }
                let json = try await run(web, "dump()")
                let target = Web(in: parent)
                defer { target.close() }
                try await target.open(ownOrigin + "/blank.html")
                return try await run(target, "take(text, base)", ["text": json, "base": ownOrigin])
            }
        }
        let types: Set<String> = [WKWebsiteDataTypeIndexedDBDatabases]
        let records = await WKWebsiteDataStore.default().dataRecords(ofTypes: types)
        lines.append("WebKit 列出的来源：" + records.map(\.displayName).sorted().joined(separator: " "))
        return lines.joined(separator: "\n")
    }

    /// 模拟器里用：告诉外面的脚本停掉旧服务，等它真的停了再往下走。
    private func waitUntilGone(_ old: String) async {
        say("STOP")
        while (try? await URLSession.shared.data(from: URL(string: old + "/nothing")!)) != nil {
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
    }
}

/// 给跑模拟器的脚本看的一行。
func say(_ text: String) {
    print("@@ " + text.replacingOccurrences(of: "\n", with: "\n@@ "))
    fflush(stdout)
}
