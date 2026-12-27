import Foundation
import Network

/// 和配对的 Mac 同步，并且决定页面现在连哪一边（``SyncPace``）。
///
/// 都在主线程上，只有同步的那几轮在后台：内核（kernel/src/peer.rs）把请求交过来，在它的线程上等到回答。
final class PairLink {
    typealias Side = SyncPace.Side

    private(set) var paired: Paired
    var side: Side { pace.side }
    /// 可以换到 Mac 那边了：断开页面和自己的连接，它会再来要
    var onLeave: (() -> Void)?
    /// 状态变了，告诉页面
    var onState: (() -> Void)?
    /// Mac 上移除了这台 iPad
    var onRemoved: (() -> Void)?

    /// 页面等着连：这么久还没有同步好，先用自己的
    private static let patience: TimeInterval = 1.5
    /// Mac 有没有回音。睡着的不会报错，只能等
    private static let knock: TimeInterval = 2.5
    /// 空间少于这么多就不接着下载 PDF
    private static let spare: Int64 = 500 << 20

    private let own: OwnLibrary
    private let peer: OpaquePointer
    private var pace = SyncPace()
    private let rounds = DispatchQueue(label: "whiteboard.sync", qos: .userInitiated)
    private let loading = DispatchQueue(label: "whiteboard.sync.files", qos: .utility)
    private var running = false
    private var loader = false
    /// 等下一轮的结果。``Bool`` 是同步成了没有
    private var waiting: [(Bool) -> Void] = []
    private var timer: Timer?
    private let paths = NWPathMonitor()
    private let discovery = MacDiscovery()
    private var gone = false

    private(set) var progress: (seen: Int, total: Int) = (0, 0)
    /// 还没下载的 PDF 和图片
    private(set) var left = 0
    private(set) var full = false
    private(set) var reachable = false

    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpMaximumConnectionsPerHost = 4
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    init(_ paired: Paired, own: OwnLibrary, folder: URL) throws {
        self.paired = paired
        self.own = own
        // 编号是 Mac 给的，要当目录名
        let name = paired.library.filter { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }
        peer = try OwnLibrary.peer(at: folder.appendingPathComponent(name.isEmpty ? "mac" : name))
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.tick() }
        paths.pathUpdateHandler = { [weak self] _ in self?.pace.poke() }
        paths.start(queue: .main)
        discovery.onChange = { [weak self] macs in self?.found(macs) }
        discovery.start()
    }

    /// 取消配对、换一台时调。正在同步的那一轮等它自己结束。
    func stop() {
        gone = true
        timer?.invalidate()
        paths.cancel()
        discovery.stop()
        session.invalidateAndCancel()
        for done in waiting { done(false) }
        waiting = []
        let (peer, loading) = (peer, loading)
        rounds.async { loading.async { wbk_peer_close(peer) } }
    }

    // MARK: - 页面

    /// 页面要一条连接。先和 Mac 同步到一样，成了就连它；等太久、没有回音就用自己的。
    /// ``lead``：连过去时说「跟着我看的这块」。
    func opening(_ done: @escaping (_ side: Side, _ lead: Bool) -> Void) {
        var answered = false
        let answer = { [weak self] (side: Side) in
            guard let self = self, !answered else { return }
            answered = true
            NSLog("白板外壳：PairLink 页面连到%@", side == .mac ? " Mac" : " iPad 自己的白板库")
            let lead = self.pace.take(side)
            done(side, lead)
            self.onState?()
        }
        waiting.append { ok in answer(ok ? .mac : .own) }
        first = paired.synced == 0 ? { answer(.mac) } : nil
        if !running { start() }
        DispatchQueue.main.asyncAfter(deadline: .now() + PairLink.patience) { answer(.own) }
    }

    /// 还没有同步完过：自己的白板库是空的。Mac 一有回音就先连它，不让人看到一片空白
    private var first: (() -> Void)?

    /// 页面和这边说的话经过这里：写了字、换了白板，都要记着去同步。
    func passed(_ text: String, mine: Bool) {
        let head = text.prefix(24)
        let kinds = mine
            ? ["op", "sel", "newboard", "delboard", "rename", "folder", "order", "duplicate", "restore", "purge", "emptytrash",
               "newfolder", "delfolder", "renamefolder"]
            : ["op", "boards"]
        guard kinds.contains(where: { head.hasPrefix("{\"t\":\"\($0)\"") }) else { return }
        pace.touch(PairLink.now, mine: mine)
    }

    /// 回到前台。
    func wake() {
        pace.poke()
    }

    /// 切到后台之前再同步一次。
    func finish(_ done: @escaping () -> Void) {
        guard reachable else { return done() }
        waiting.append { _ in done() }
        if !running { start() }
    }

    // MARK: - 一轮一轮地同步

    private static var now: TimeInterval { ProcessInfo.processInfo.systemUptime }

    private func tick() {
        guard !running, !gone else { return }
        if !waiting.isEmpty || pace.due(PairLink.now) {
            start()
        } else if pace.mayLeave(PairLink.now) {
            onLeave?()
        }
    }

    private func start() {
        guard !gone else { return }
        running = true
        pace.began(PairLink.now)
        let mine = waiting
        waiting = []
        let (own, peer) = (own, peer)
        rounds.async { [weak self] in
            let round = Result { try own.sync(peer, files: 0) { self?.ask($0, $1, $2) ?? (0, Data()) } }
            DispatchQueue.main.async { self?.ended(round, mine) }
        }
    }

    private func ended(_ round: Result<OwnLibrary.Round, Error>, _ mine: [(Bool) -> Void]) {
        running = false
        var ok = false
        switch round {
        case let .success(round):
            ok = true
            if !round.failed.isEmpty {
                NSLog("白板外壳：PairLink 有 %d 块白板没有同步成", round.failed.count)
            }
            paired.synced = Date().timeIntervalSince1970
            paired.save()
            progress = (0, 0)
            load()
        case let .failure(error):
            if reachable { NSLog("白板外壳：PairLink 同步断了 %@", error.localizedDescription) }
        }
        reachable = ok
        pace.ended(ok: ok)
        first = nil
        mine.forEach { $0(ok && !gone) }
        onState?()
    }

    /// 替内核发一个请求，在它的线程上等。连不上是 0。
    private func ask(_ method: String, _ path: String, _ body: Data) -> (Int, Data) {
        // Mac 可能刚换了端口、改了名：每次都用现在的
        let (now, stopped) = DispatchQueue.main.sync { (paired, gone) }
        guard !stopped, let mac = now.mac else { return (0, Data()) }
        var request = URLRequest(url: mac.url(path))
        request.httpMethod = method
        request.timeoutInterval = path == "/api/sync" ? PairLink.knock : 30
        request.setValue(now.authorization, forHTTPHeaderField: "Authorization")
        let answered = DispatchSemaphore(value: 0)
        var answer = (0, Data())
        let took = { (data: Data?, response: URLResponse?, error: Error?) in
            if error == nil, let http = response as? HTTPURLResponse { answer = (http.statusCode, data ?? Data()) }
            answered.signal()
        }
        if method == "GET" {
            session.dataTask(with: request, completionHandler: took).resume()
        } else {
            session.uploadTask(with: request, from: body, completionHandler: took).resume()
        }
        answered.wait()
        DispatchQueue.main.async { [weak self] in self?.answered(path, answer.0) }
        return answer
    }

    private func answered(_ path: String, _ status: Int) {
        guard !gone else { return }
        if status == 401 {
            NSLog("白板外壳：Mac 上移除了这台 iPad")
            onRemoved?()
            return
        }
        if path == "/api/sync", status == 200 {
            reachable = true
            first?()
            first = nil
        }
        guard paired.synced == 0 else { return }
        let seen = OwnLibrary.progress(of: peer)
        if seen != progress {
            progress = seen
            onState?()
        }
    }

    // MARK: - 下载 PDF 和图片

    static var downloads: Bool {
        get { UserDefaults.standard.object(forKey: "download_documents") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "download_documents") }
    }

    /// 一个一个地要，写的字不用等它。
    func load() {
        guard PairLink.downloads, !loader, !gone else { return }
        full = PairLink.free < PairLink.spare
        if full { return }
        loader = true
        let (own, peer) = (own, peer)
        loading.async { [weak self] in
            let round = Result { try own.sync(peer, files: 1) { self?.ask($0, $1, $2) ?? (0, Data()) } }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.loader = false
                guard case let .success(round) = round else { return } // 下一轮同步成了再接着
                let before = self.left
                self.left = round.left
                if before != round.left { self.onState?() }
                if round.files > 0 && round.left > 0 { self.load() }
            }
        }
    }

    private static var free: Int64 {
        let home = URL(fileURLWithPath: NSHomeDirectory())
        let found = try? home.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        return found?.volumeAvailableCapacityForImportantUsage ?? .max
    }

    // MARK: - Mac 换了地方

    private func found(_ macs: [MacAddress]) {
        guard let mac = macs.first(where: { $0.library == paired.library })
            ?? macs.first(where: { $0.host.lowercased() == paired.host.lowercased() && $0.source == MacAddress.defaultSource })
        else { return }
        if mac.host != paired.host || mac.port != paired.port {
            NSLog("白板外壳：配对的 Mac 换了地址，改用 %@", mac.label)
            (paired.host, paired.port) = (mac.host, mac.port)
            paired.save()
        }
        if let name = mac.name, !name.isEmpty, name != paired.name {
            paired.name = name
            paired.save()
            onState?()
        }
        if !reachable { pace.poke() }
    }

    /// 给页面看的。
    var state: [String: Any] {
        [
            "name": paired.name, "host": paired.host, "port": paired.port, "here": side == .mac,
            "synced": paired.synced, "seen": progress.seen, "total": progress.total, "left": left, "full": full,
            "downloads": PairLink.downloads,
        ]
    }
}
