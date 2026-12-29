import Foundation

/// iPad 自己的白板库：页面的消息和请求由同步内核（kernel/src/host.rs）回答，白板存成这台 iPad 上的文件。
///
/// 内核只收发文字，不管连接；这里在一条线程上按先后交给它，再把它要说的带回主线程。
/// 和 Mac 配对之后打开（PairLink.swift）；没有 Mac 时单独用还没有入口，启动参数 ``-shell_own_boards YES`` 才打开
/// （docs/backlog/041-ipad-standalone-steps.md）。
final class OwnLibrary {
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
    /// 看文件、画页面：大文件要好一会儿，不能让写字等着
    private let reading = DispatchQueue(label: "whiteboard.own.files", qos: .userInitiated)
    /// 导出一份长的要好几秒，不能让翻页等着
    private let exporting = DispatchQueue(label: "whiteboard.own.export", qos: .userInitiated)
    private let files: OwnFiles
    private let documents: URL
    private let host: OpaquePointer
    // 下面几样只在 queue 上碰
    private var sockets: [UInt64: String] = [:]
    private var timer: DispatchSourceTimer?

    init(folder: URL) throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        files = OwnFiles(folder: folder)
        documents = folder.appendingPathComponent("docs")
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

    /// 存着的 PDF 和图片原件一共多少字节，在主线程上答。
    func documentSize(_ done: @escaping (Int) -> Void) {
        let folder = documents
        reading.async {
            // 忽略：一份也没有时没有这个目录
            let names = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.fileSizeKey])) ?? []
            let bytes = names.reduce(0) { $0 + ((try? $1.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0) }
            DispatchQueue.main.async { done(bytes) }
        }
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
    ///
    /// 内核不认识 PDF 和图片，要看内容、要画出来的在这里做，别的都由它回答。
    func ask(_ method: String, _ path: String, _ body: Data, done: @escaping (Reply) -> Void) {
        let parts = URLComponents(string: path)
        let names = (parts?.path ?? "").split(separator: "/").map(String.init)
        let query = { (name: String) in parts?.queryItems?.first { $0.name == name }?.value }
        let span = query("w").flatMap(Int.init)
        // ``own/`` 开头的只由这里自己问（kernel/src/host/files.rs）
        guard names.first == "api" else { return done(Reply(status: 404, type: "text/plain", body: Data())) }

        if method == "POST", names == ["api", "doc"] || names == ["api", "doc", "stage"] {
            return take(body, name: query("name") ?? "", folder: query("folder"), stage: names.count == 3, done)
        }
        if method == "POST", names == ["api", "pictures"] {
            return takePicture(body, named: query("src") ?? "", done)
        }
        if method == "GET", names.count == 3, names[1] == "pictures" {
            return read(done) { [files] in
                guard let file = files.picture(names[2]) else { return nil }
                let view = try OwnFiles.view(of: file, span: span ?? 4096)
                return Reply(status: 200, type: view.type, body: view.data)
            }
        }
        if method == "GET", names.count == 5, names[1] == "doc", names[2] == "stage", let page = Int(names[4]) {
            return draw(names[3], staged: true, page: page, width: span ?? 240, done)
        }
        if method == "GET", let sheet = PageAddress.sheet(path) {
            return draw(sheet.board, staged: false, page: sheet.index, width: sheet.width, done)
        }
        if method == "POST", names.count == 4, names[1] == "export", names[3] == "drawn" { return export(body, done) }
        kernel(method, path, body) { [self] reply in
            guard reply.status == 307 else { return done(reply) } // 去要另一个地址
            ask("GET", String(decoding: reply.body, as: UTF8.self), Data(), done: done)
        }
    }

    // MARK: - 文件

    private static let missing = Reply(status: 404, type: "text/plain", body: Data())

    private static func refusal(_ status: Int, _ why: String) -> Reply {
        Reply(status: status, type: "text/plain; charset=utf-8", body: Data(why.utf8))
    }

    /// 在另一条线程上做，回主线程回答。nil 是没有。出错的写进日志：``refused`` 是文件用不了，507 是这台 iPad 存不下。
    private func read(refused: Int = 422, _ done: @escaping (Reply) -> Void, _ work: @escaping () throws -> Reply?) {
        reading.async {
            let reply = autoreleasepool { () -> Reply in
                do {
                    return try work() ?? OwnLibrary.missing
                } catch let error as OwnFiles.Refused {
                    NSLog("白板外壳：OwnLibrary 用不了这个文件：%@", error.why)
                    return OwnLibrary.refusal(refused, error.why)
                } catch is OwnFiles.Incomplete {
                    NSLog("白板外壳：OwnLibrary 图片没有传完整，等页面再传")
                    return OwnLibrary.refusal(400, "图片没有传完整")
                } catch {
                    NSLog("白板外壳：OwnLibrary 文件读写出错 %@", error.localizedDescription)
                    return OwnLibrary.refusal(507, "无法保存文件")
                }
            }
            DispatchQueue.main.async { done(reply) }
        }
    }

    private func draw(_ id: String, staged: Bool, page: Int, width: Int, _ done: @escaping (Reply) -> Void) {
        read(done) { [files] in
            guard id.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }),
                  let file = files.original(id, staged: staged)
            else { return nil }
            guard let data = PageDrawing.jpeg(of: file, page: page, width: width) else {
                NSLog("白板外壳：画不出 %@ 的第 %d 页", id, page + 1)
                return nil
            }
            return Reply(status: 200, type: "image/jpeg", body: data)
        }
    }

    /// 导入 PDF 或图片：存下、看过有几页，再交给内核建板，或者等着选页（``stage``）。
    private func take(_ body: Data, name: String, folder: String?, stage: Bool, _ done: @escaping (Reply) -> Void) {
        let id = UUID().uuidString.lowercased()
        let told = { [self] (reply: Reply) in
            guard reply.status == 200 else { return done(reply) }
            kernel("POST", "own/file", reply.body, done: done)
        }
        read(refused: 400, told) { [files] in
            let look = try files.take(body, as: id)
            let info: [String: Any] = [
                "id": id, "ext": look.ext, "name": (name as NSString).lastPathComponent, "type": look.type,
                "pages": look.pages, "total": look.total, "open": !stage, "folder": folder ?? "",
            ]
            return Reply(status: 200, type: "application/json", body: try JSONSerialization.data(withJSONObject: info))
        }
    }

    private func takePicture(_ body: Data, named: String, _ done: @escaping (Reply) -> Void) {
        let told = { [self] (reply: Reply) in
            done(reply)
            if reply.status == 200 { kernel("POST", "own/picture", reply.body) { _ in } }
        }
        read(told) { [files] in
            let picture = try files.takePicture(body, named: named)
            let answer: [String: Any] = ["src": picture.src, "width": picture.width, "height": picture.height]
            return Reply(status: 200, type: "application/json", body: try JSONSerialization.data(withJSONObject: answer))
        }
    }

    /// 导出：网页算好了每一页画什么，这里画出来。
    private func export(_ body: Data, _ done: @escaping (Reply) -> Void) {
        exporting.async { [files] in
            let reply = autoreleasepool { () -> Reply in
                do {
                    let work = try Exporting(body, original: { files.original($0) }, picture: { files.picture($0) })
                    if work.order.format == "png" { return Reply(status: 200, type: "image/png", body: try work.png()) }
                    return Reply(status: 200, type: "application/pdf", body: try work.pdf(OwnLibrary.merge))
                } catch Exporting.Problem.noOriginal {
                    NSLog("白板外壳：OwnLibrary.export 原件还没有下载")
                    return OwnLibrary.missing
                } catch {
                    NSLog("白板外壳：OwnLibrary.export 出错 %@", String(describing: error))
                    return OwnLibrary.refusal(500, "导出失败")
                }
            }
            DispatchQueue.main.async { done(reply) }
        }
    }

    private static func merge(_ original: Data, _ drawn: Data, _ pages: String) throws -> Data {
        let result = original.withUnsafeBytes { old in
            drawn.withUnsafeBytes { new in
                wbk_pdf_export(
                    old.bindMemory(to: UInt8.self).baseAddress, old.count,
                    new.bindMemory(to: UInt8.self).baseAddress, new.count, pages
                )
            }
        }
        guard let data = try take(result) else { throw failure("没有拼成") }
        return data
    }

    private func kernel(_ method: String, _ path: String, _ body: Data, done: @escaping (Reply) -> Void) {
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

    // MARK: - 和 Mac 同步

    /// 和一台 Mac 同步到哪里了，存在 ``folder``（kernel/src/peer.rs）。用完它的那一轮结束才放掉。
    final class Peer {
        fileprivate let pointer: OpaquePointer

        init(folder: URL) throws {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var problem = wbk_result()
            let opened = wbk_peer_open(folder.path, &problem)
            _ = try OwnLibrary.take(problem)
            guard let opened = opened else { throw OwnLibrary.failure("无法打开同步的记录") }
            pointer = opened
        }

        deinit {
            wbk_peer_close(pointer)
        }

        /// 这一轮看过几块白板，一共几块。
        var progress: (seen: Int, total: Int) {
            var total = 0
            let seen = wbk_peer_progress(pointer, &total)
            return (seen, total)
        }
    }

    struct Round: Decodable {
        /// 要到了几个文件
        let files: Int
        /// 还缺几个
        let left: Int
        /// 没有同步成的白板和原因
        let failed: [String: String]
        /// 其中自己这边写了、那边还没有的
        let held: [String]
    }

    typealias Ask = (_ method: String, _ path: String, _ body: Data) -> (Int, Data)

    /// 同步一轮。要等好几个请求，在后台线程上调；``ask`` 也在那条线程上，等到回答才返回，连不上返回 0。
    /// 内核自己管先后，页面的消息不用等它。
    func sync(_ peer: Peer, files: Int, ask: @escaping Ask) throws -> Round {
        let box = AskBox(ask)
        let result = withExtendedLifetime(box) {
            wbk_host_sync(host, peer.pointer, files, { context, method, path, body, length, answer in
                guard let context = context, let method = method, let path = path else { return 0 }
                let box = Unmanaged<AskBox>.fromOpaque(context).takeUnretainedValue()
                let sent = body.map { Data(bytes: $0, count: length) } ?? Data()
                let (status, data) = autoreleasepool { box.ask(String(cString: method), String(cString: path), sent) }
                data.withUnsafeBytes { wbk_answer(answer, $0.bindMemory(to: UInt8.self).baseAddress, $0.count) }
                return UInt16(clamping: status)
            }, Unmanaged.passUnretained(box).toOpaque())
        }
        queue.async { [weak self] in self?.speak() } // 页面开着的白板改了
        guard let data = try OwnLibrary.take(result) else { throw OwnLibrary.failure("同步没有结果") }
        return try JSONDecoder().decode(Round.self, from: data)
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

/// 从内核的 C 回调里找回 Swift 的闭包。
private final class AskBox {
    let ask: OwnLibrary.Ask

    init(_ ask: @escaping OwnLibrary.Ask) {
        self.ask = ask
    }
}
