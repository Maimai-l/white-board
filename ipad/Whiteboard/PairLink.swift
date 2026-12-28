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
    /// Mac 换了地址或者名字
    var onMoved: (() -> Void)?
    /// Mac 上移除了这台 iPad
    var onRemoved: (() -> Void)?

    /// 页面等着连：这么久还没有同步好，先用自己的
    private static let patience: TimeInterval = 1.5
    /// Mac 有没有回音。睡着的不会报错，只能等
    private static let knock: TimeInterval = 2.5
    /// 空间少于这么多就不接着下载 PDF
    private static let spare: Int64 = 500 << 20

    private let own: OwnLibrary
    private let peer: OwnLibrary.Peer
    private let covers: Covers
    private var pace: SyncPace {
        didSet {
            guard pace.led != paired.led, !gone else { return }
            paired.led = pace.led
            paired.save()
        }
    }
    private let rounds = DispatchQueue(label: "whiteboard.sync", qos: .userInitiated)
    private let loading = DispatchQueue(label: "whiteboard.sync.files", qos: .utility)
    private var running = false
    private var loader = false
    private var gone = false
    /// 等下一轮的结果。``Bool`` 是同步成了没有
    private var waiting: [(Bool) -> Void] = []
    /// 还没有同步完过：自己的白板库里还不全。Mac 一有回音就先连它，不让人看到一片空白
    private var first: (() -> Void)?
    private var timer: Timer?
    private let paths = NWPathMonitor()
    private let discovery = MacDiscovery()

    private var progress: (seen: Int, total: Int) = (0, 0)
    /// 还没下载的 PDF 和图片
    private var left = 0
    private var full = false
    private var reachable = false
    /// 有几块白板写在这边、Mac 没有收下（存不下、在那边读不全）。有的话页面留在自己这边，不然刚写的看不到
    private var held = 0

    private let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.httpMaximumConnectionsPerHost = 4
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    init(_ paired: Paired, own: OwnLibrary, folder: URL) throws {
        self.paired = paired
        pace = SyncPace(led: paired.led)
        self.own = own
        peer = try OwnLibrary.Peer(folder: folder)
        covers = Covers(own: own, library: paired.library)
        covers.ask = { [weak self] method, path, body, done in self?.send(method, path, body, done) }
        timer = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.tick() }
        paths.pathUpdateHandler = { [weak self] _ in self?.pace.poke() }
        paths.start(queue: .main)
        discovery.onChange = { [weak self] macs in self?.found(macs) }
        discovery.start()
    }

    deinit {
        session.finishTasksAndInvalidate()
    }

    /// 取消配对、换一台时调。正在同步的那一轮等它自己结束。
    func stop() {
        gone = true
        timer?.invalidate()
        paths.cancel()
        discovery.stop()
        // 不能在这里作废 session：后台那一轮可能正要用它发请求，作废之后再发会崩
        session.getAllTasks { $0.forEach { $0.cancel() } }
        let asking = waiting
        waiting = []
        asking.forEach { $0(false) }
    }

    // MARK: - 页面

    /// 页面要一条连接。先和 Mac 同步到一样，成了就连它；等太久、没有回音就用自己的。
    /// ``lead``：连过去时说「跟着我看的这块」。
    func opening(_ done: @escaping (_ side: Side, _ lead: Bool) -> Void) {
        var answered = false
        let answer: (Side) -> Void = { [weak self] side in
            guard let self = self, !answered else { return }
            answered = true
            NSLog("白板外壳：PairLink 页面连到%@", side == .mac ? " Mac" : " iPad 自己的白板库")
            let lead = self.pace.take(side)
            done(side, lead)
            self.onState?()
        }
        if pace.isFresh(PairLink.now) { return answer(.mac) }
        if paired.synced == 0 {
            if reachable { return answer(.mac) }
            first = { answer(.mac) }
        }
        waiting.append { ok in answer(ok ? .mac : .own) }
        if !running { start() }
        DispatchQueue.main.asyncAfter(deadline: .now() + PairLink.patience) { answer(.own) }
    }

    /// 页面和 Mac 的连接断了。
    func lost() {
        reachable = false
        pace.lost()
    }

    /// 页面说的话经过这里：写了字、换了白板，都要记着去同步。
    func said(_ text: String) {
        guard let kind = PairLink.kind(of: text) else { return }
        switch kind {
        case "live":
            pace.moving(PairLink.now)
        case "op", "sel", "newboard", "delboard", "rename", "folder", "order", "duplicate", "restore", "purge", "emptytrash",
             "newfolder", "delfolder", "renamefolder", "pages":
            pace.changed(PairLink.now, mine: true)
        default:
            break
        }
    }

    /// Mac 告诉页面的：别的设备改了。
    func heard(_ text: String) {
        guard let kind = PairLink.kind(of: text), kind == "op" || kind == "boards" else { return }
        pace.changed(PairLink.now, mine: false)
    }

    /// 消息的种类，写在最前面（net.js、server.py）。一条消息可能有十几 MB，不整个读
    private static func kind(of text: String) -> Substring? {
        let head = text.prefix(32)
        for mark in ["{\"t\":\"", "{\"t\": \""] where head.hasPrefix(mark) {
            return head.dropFirst(mark.count).prefix { $0 != "\"" }
        }
        return nil
    }

    /// 页面的请求改了东西：导入、插页、封面。
    func posted(_ path: String) {
        let names = path.split(separator: "?")[0].split(separator: "/")
        if names.count == 3, names[1] == "thumb" {
            covers.drew(String(names[2]))
        } else {
            pace.changed(PairLink.now, mine: true)
        }
    }

    /// 回到前台，或者用户点了「重试」。
    func wake() {
        pace.poke()
    }

    /// 切到后台之前再同步一次。
    func finish(_ done: @escaping () -> Void) {
        guard reachable, !gone else { return done() }
        waiting.append { _ in done() }
        if !running { start() }
    }

    /// 告诉 Mac 不再配对。Mac 不在时它那边还列着，下次用户在 Mac 上移除。
    func leave(_ done: @escaping () -> Void) {
        send("POST", "/api/pair/leave", Data()) { status, _ in
            if status != 200 { NSLog("白板外壳：PairLink.leave Mac 没有收到，回答 %d", status) }
            done()
        }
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
        rounds.async { [weak self, own, peer] in
            let round = Result { try own.sync(peer, files: 0) { self?.ask($0, $1, $2) ?? (0, Data()) } }
            DispatchQueue.main.async { self?.ended(round, mine) }
        }
    }

    private func ended(_ round: Result<OwnLibrary.Round, Error>, _ mine: [(Bool) -> Void]) {
        running = false
        guard !gone else { return mine.forEach { $0(false) } }
        var ok = false
        switch round {
        case let .success(round):
            ok = true
            held = round.held.count
            if !round.failed.isEmpty {
                NSLog("白板外壳：PairLink 有 %d 块白板没有同步成，其中 %d 块这边写了 Mac 还没有", round.failed.count, held)
            }
            left = round.left
            paired.synced = Date().timeIntervalSince1970
            paired.save()
            progress = (0, 0)
        case let .failure(error):
            if reachable { NSLog("白板外壳：PairLink 同步断了 %@", error.localizedDescription) }
        }
        reachable = ok
        let same = ok && held == 0
        pace.ended(PairLink.now, ok: same)
        mine.forEach { $0(same) }
        if waiting.isEmpty { first = nil }
        onState?()
        if ok {
            load()
            covers.fetch()
        }
        if !waiting.isEmpty { start() }
    }

    /// 替内核发一个请求，在它的线程上等。连不上是 0。
    private func ask(_ method: String, _ path: String, _ body: Data) -> (Int, Data) {
        // Mac 可能刚换了端口、改了名：每次都用现在的
        let made: URLRequest? = DispatchQueue.main.sync { gone ? nil : authorized(method, path) }
        guard let request = made else { return (0, Data()) }
        let answered = DispatchSemaphore(value: 0)
        var answer = (0, Data())
        run(request, body) { status, data in
            answer = (status, data)
            answered.signal()
        }
        answered.wait()
        if answer.0 == 401 {
            DispatchQueue.main.async { [weak self] in self?.refused(PairLink.library(answer.1)) }
            return answer
        }
        if path == "/api/sync", answer.0 == 200, let library = PairLink.library(answer.1) {
            DispatchQueue.main.async { [weak self] in self?.belongs(to: library) }
        }
        DispatchQueue.main.async { [weak self] in self?.answered(path, answer.0) }
        return answer
    }

    /// 自己要问的，回答在主线程上给。
    private func send(_ method: String, _ path: String, _ body: Data, _ done: @escaping (Int, Data) -> Void) {
        guard !gone, let request = authorized(method, path) else { return done(0, Data()) }
        run(request, body) { status, data in
            DispatchQueue.main.async { done(status, data) }
        }
    }

    private func authorized(_ method: String, _ path: String) -> URLRequest? {
        guard paired.isActive else { return nil }
        var request = URLRequest(url: paired.address.url(path))
        request.httpMethod = method
        request.timeoutInterval = path == "/api/sync" ? PairLink.knock : 30
        request.setValue(paired.authorization, forHTTPHeaderField: "Authorization")
        return request
    }

    private func run(_ request: URLRequest, _ body: Data, _ done: @escaping (Int, Data) -> Void) {
        let took = { (data: Data?, response: URLResponse?, error: Error?) in
            guard error == nil, let http = response as? HTTPURLResponse else { return done(0, Data()) }
            done(http.statusCode, data ?? Data())
        }
        if request.httpMethod == "GET" {
            session.dataTask(with: request, completionHandler: took).resume()
        } else {
            session.uploadTask(with: request, from: body, completionHandler: took).resume()
        }
    }

    private static func library(_ body: Data) -> String? {
        ((try? JSONSerialization.jsonObject(with: body)) as? [String: Any])?["library"] as? String
    }

    /// 认得这台 iPad 的 Mac 换了存储目录：白板库的编号变了，之后按新的认它。
    private func belongs(to library: String) {
        guard !gone, library != paired.library else { return }
        NSLog("白板外壳：配对的 Mac 换了白板库")
        paired.library = library
        paired.save()
    }

    /// 它说没有配对。同一个地址上可能是另一个白板应用（例如那台 Mac 上别的用户开的）：
    /// 是配对的那个白板库说的才算移除，不是的话当成 Mac 不在，等 Bonjour 找到它。
    private func refused(_ library: String?) {
        guard !gone else { return }
        guard library == paired.library else {
            NSLog("白板外壳：%@ 上的不是配对的那台 Mac", paired.address.label)
            return
        }
        NSLog("白板外壳：Mac 上移除了这台 iPad")
        onRemoved?()
    }

    private func answered(_ path: String, _ status: Int) {
        guard !gone else { return }
        if path == "/api/sync", status == 200 {
            reachable = true
            first?()
            first = nil
        }
        guard paired.synced == 0 else { return }
        let seen = peer.progress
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
        guard PairLink.downloads, !loader, !gone, left > 0 else { return }
        full = PairLink.free < PairLink.spare
        if full { return }
        loader = true
        loading.async { [weak self, own, peer] in
            let round = Result { try own.sync(peer, files: 1) { self?.ask($0, $1, $2) ?? (0, Data()) } }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.loader = false
                guard case let .success(round) = round else { return } // 下一轮同步成了再接着
                let before = self.left
                self.left = round.left
                if before != round.left { self.onState?() }
                if round.files > 0 { self.load() }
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
        guard let mac = macs.first(where: { $0.library == paired.library }) ?? macs.first(where: paired.matches) else { return }
        let before = paired
        (paired.host, paired.port) = (mac.host, mac.port)
        if let name = mac.name, !name.isEmpty { paired.name = name }
        if paired != before {
            NSLog("白板外壳：配对的 Mac 现在是 %@", mac.label)
            paired.save()
            onMoved?()
            onState?()
        }
        if !reachable { pace.poke() }
    }

    /// 给页面看的。
    var state: [String: Any] {
        [
            "name": paired.name, "here": side == .mac, "synced": paired.synced, "seen": progress.seen,
            "total": progress.total, "left": left, "full": full, "downloads": PairLink.downloads, "held": held,
        ]
    }
}

/// 白板库里的封面。封面是画出来的，不是白板的内容，所以不在同步里：自己画的发给 Mac，Mac 画的拿过来，
/// Mac 不在时才看得到。少一张只是一块空白，出错了等下一轮。
final class Covers {
    typealias Done = (Int, Data) -> Void

    /// 问 Mac
    var ask: ((_ method: String, _ path: String, _ body: Data, _ done: @escaping Done) -> Void)?

    /// 刚改过的白板，Mac 上的封面可能还没画好：过了这么久才算数，之前每轮都再要一次
    private static let settled: TimeInterval = 120

    private let own: OwnLibrary
    private let knownKey: String
    private let drawnKey: String
    /// 白板 → 拿封面时它是什么时候改的
    private var known: [String: Double]
    /// 自己画了、还没发过去的
    private var drawn: Set<String>
    private var busy = false

    init(own: OwnLibrary, library: String) {
        self.own = own
        knownKey = "covers.\(library)"
        drawnKey = "covers.drawn.\(library)"
        known = UserDefaults.standard.dictionary(forKey: knownKey) as? [String: Double] ?? [:]
        drawn = Set(UserDefaults.standard.stringArray(forKey: drawnKey) ?? [])
    }

    func drew(_ board: String) {
        drawn.insert(board)
        save()
    }

    func fetch() {
        guard !busy else { return }
        busy = true
        own.ask("GET", "/api/boards", Data()) { [weak self] reply in
            guard let self = self else { return }
            let answer = try? JSONSerialization.jsonObject(with: reply.body) as? [String: Any]
            var changed: [String: Double] = [:]
            for board in answer?["boards"] as? [[String: Any]] ?? [] {
                guard let id = board["id"] as? String, let updated = board["updated"] as? Double,
                      (board["data"] as? [String: Any])?["doc"] == nil // 文档板的封面是第一页，自己会画
                else { continue }
                if self.drawn.contains(id) || self.known[id] != updated { changed[id] = updated }
            }
            self.next(changed)
        }
    }

    private func next(_ rest: [String: Double]) {
        var rest = rest
        guard let (id, updated) = rest.popFirst(), let ask = ask else {
            busy = false
            return save()
        }
        let path = "/api/thumb/\(id)"
        let done: (Bool) -> Void = { [weak self] went in
            guard let self = self else { return }
            if went, Date().timeIntervalSince1970 - updated > Covers.settled { self.known[id] = updated }
            self.next(rest)
        }
        if drawn.contains(id) {
            own.ask("GET", path, Data()) { [weak self] reply in
                ask("POST", path, reply.body) { status, _ in
                    if status == 200 { self?.drawn.remove(id) }
                    done(status == 200)
                }
            }
            return
        }
        ask("GET", path, Data()) { [weak self] status, body in
            // 还没有封面时 Mac 给的是一张几十字节的白图
            guard let self = self, status == 200, body.starts(with: [0x89, 0x50, 0x4E, 0x47]), body.count > 200 else {
                return done(status == 200)
            }
            self.own.ask("POST", path, body) { done($0.status == 200) }
        }
    }

    private func save() {
        UserDefaults.standard.set(known, forKey: knownKey)
        UserDefaults.standard.set(Array(drawn), forKey: drawnKey)
    }
}
