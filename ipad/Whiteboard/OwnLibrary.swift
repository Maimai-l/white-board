import Foundation

/// iPad 自己的白板库：页面的消息和请求由同步内核（kernel/src/host.rs）回答，白板存成这台 iPad 上的文件。
///
/// 内核只收发文字，不管连接；这里在一条线程上按先后交给它，再把它要说的带回主线程。
/// 还没有入口：启动参数 ``-shell_own_boards YES`` 才打开（docs/backlog/041-ipad-standalone-steps.md 第 3 步）。
final class OwnLibrary {
    /// 页面的地址里要有个主机名。不是网络上的地址，不会真的去连。
    static let address = MacAddress(host: "this-ipad", port: 1, name: "iPad")!

    static var wanted: Bool { UserDefaults.standard.bool(forKey: "shell_own_boards") }

    struct Reply {
        let status: Int
        let type: String
        let body: Data
    }

    /// 一条连接上要告诉页面的，在主线程上。nil 是断开它。
    var onMessage: ((_ socket: String, _ text: String?) -> Void)?

    /// 收下之后最多过这么久落盘。页面自己也留着最近几秒写的，App 在这之前没了会再发一次（net.js 的 _bringBack）
    private static let saveAfter: TimeInterval = 1

    private let queue = DispatchQueue(label: "whiteboard.own", qos: .userInitiated)
    private let host: OpaquePointer
    // 下面几样只在 queue 上碰
    private var sockets: [UInt64: String] = [:]
    private var timer: DispatchSourceTimer?

    init(folder: URL) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let version = ShellVersion.current
        let about: [String: Any] = [
            "server": ["name": "whiteboard", "version": version, "build": version],
            "info": ["version": version, "hostname": "iPad"],
        ]
        let words = String(decoding: try JSONSerialization.data(withJSONObject: about), as: UTF8.self)
        var problem = wbk_result()
        let opened = wbk_host_open(folder.path, words, &problem)
        _ = try OwnLibrary.take(problem)
        guard let opened = opened else { throw OwnLibrary.failure("无法打开白板库") }
        host = opened
        // 没有改动时也要调：同一个调用里还清理回收站、放开没有声音的设备占着的文字框
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + OwnLibrary.saveAfter, repeating: OwnLibrary.saveAfter)
        timer.setEventHandler { [weak self] in self?.save() }
        timer.resume()
        self.timer = timer
    }

    deinit {
        timer?.cancel()
        wbk_host_close(host)
    }

    // MARK: - 页面的连接

    func open(_ socket: String) {
        queue.async { [self] in sockets[wbk_host_connect(host)] = socket }
    }

    func receive(_ text: String, from socket: String) {
        queue.async { [self] in
            guard let conn = sockets.first(where: { $0.value == socket })?.key else { return }
            check("receive", wbk_host_receive(host, conn, text))
            speak()
        }
    }

    func close(_ socket: String) {
        queue.async { [self] in
            guard let conn = sockets.first(where: { $0.value == socket })?.key else { return }
            sockets[conn] = nil
            check("gone", wbk_host_gone(host, conn))
            speak()
        }
    }

    // MARK: - 页面的请求

    /// ``path`` 可以带查询参数。回答在主线程上给。
    func ask(_ method: String, _ path: String, _ body: Data, done: @escaping (Reply) -> Void) {
        queue.async { [self] in
            var status: UInt16 = 500
            let name = path.split(separator: "?", maxSplits: 1).first.map(String.init) ?? path
            let result = body.withUnsafeBytes { bytes in
                wbk_host_request(host, method, name, bytes.bindMemory(to: UInt8.self).baseAddress, bytes.count, &status)
            }
            let answer = check("request \(name)", result) ?? Data()
            // 「类型、换行、内容」
            let parts = answer.split(separator: 10, maxSplits: 1, omittingEmptySubsequences: false)
            let type = parts.first.map { String(decoding: $0, as: UTF8.self) } ?? ""
            let reply = Reply(status: Int(status), type: type, body: parts.count == 2 ? Data(parts[1]) : Data())
            speak()
            DispatchQueue.main.async { done(reply) }
        }
    }

    // MARK: - 存盘

    /// 都写下了再调 ``done``，在主线程上。
    func saveNow(done: @escaping () -> Void) {
        queue.async { [self] in
            save()
            DispatchQueue.main.async(execute: done)
        }
    }

    private func save() {
        if check("flush", wbk_host_flush(host)) == nil {
            NSLog("白板外壳：OwnLibrary.save 有白板没有存上，过一会儿再存")
        }
        speak()
    }

    // MARK: - 内核

    /// 内核攒着要说的都带给页面。
    private func speak() {
        var conn: UInt64 = 0
        while let data = check("next", wbk_host_next(host, &conn)) {
            guard let socket = sockets[conn] else { continue }
            let text = data.isEmpty ? nil : String(decoding: data, as: UTF8.self)
            if text == nil { sockets[conn] = nil }
            DispatchQueue.main.async { [weak self] in self?.onMessage?(socket, text) }
        }
    }

    /// 出错的写进日志，当成没有。
    @discardableResult
    private func check(_ what: String, _ result: wbk_result) -> Data? {
        do {
            return try OwnLibrary.take(result)
        } catch {
            NSLog("白板外壳：OwnLibrary.%@ 出错 %@", what, error.localizedDescription)
            return nil
        }
    }

    private static func take(_ result: wbk_result) throws -> Data? {
        defer { wbk_free(result) }
        let data = result.len == 0 ? Data() : Data(bytes: result.data, count: result.len)
        if result.status == Int32(WBK_FAILED) { throw failure(String(decoding: data, as: UTF8.self)) }
        return result.status == Int32(WBK_OK) ? data : nil
    }

    private static func failure(_ why: String) -> Error {
        NSError(domain: "whiteboard.own", code: 1, userInfo: [NSLocalizedDescriptionKey: why])
    }
}
