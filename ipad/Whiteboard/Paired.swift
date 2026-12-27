import Foundation

/// 配对好的那台 Mac，记在这台 iPad 上（docs/backlog/032 的「配对」）。
struct Paired: Codable, Equatable {
    /// 页面地址里的主机名，配对时是什么以后就一直是什么：网页存的东西按它分开，Mac 改了名也不能变
    var origin: String
    var host: String
    var port: Int
    var name: String
    /// Mac 的白板库的编号。同步的记录按它分开，取消配对再配回来接着用
    var library: String
    /// Mac 给的密钥。空的是已经移除了，白板都还在这台 iPad 上
    var key: String
    /// 上次和 Mac 一样是什么时候（1970 年起的秒数），0 是还没有同步完过
    var synced: Double = 0

    var mac: MacAddress? { MacAddress(host: host, port: port, name: name) }

    /// 每个请求带的 ``Authorization`` 头（whiteboard/pairing.py）
    var authorization: String { "Whiteboard \(Paired.device).\(key)" }

    // MARK: - 存着的

    private static let storeKey = "paired"
    private static let deviceKey = "device"

    /// 这台 iPad 的编号，第一次要的时候定下来。
    static var device: String {
        if let known = UserDefaults.standard.string(forKey: deviceKey) { return known }
        let made = UUID().uuidString.lowercased()
        UserDefaults.standard.set(made, forKey: deviceKey)
        return made
    }

    static func saved() -> Paired? {
        guard let data = UserDefaults.standard.data(forKey: storeKey) else { return nil }
        do {
            return try JSONDecoder().decode(Paired.self, from: data)
        } catch {
            NSLog("白板外壳：配对的记录读不出来 %@", String(describing: error))
            return nil
        }
    }

    func save() {
        do {
            UserDefaults.standard.set(try JSONEncoder().encode(self), forKey: Paired.storeKey)
        } catch {
            NSLog("白板外壳：配对的记录存不下 %@", String(describing: error))
        }
    }
}

/// Mac 上显示的二维码和「在白板 App 中打开」的链接。
struct PairCode: Equatable {
    let mac: MacAddress
    let secret: String

    init?(_ url: URL) {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        let found: (MacAddress?, String?)
        if url.scheme == "whiteboard-shell" {
            found = (MacAddress(connectURL: url), parts.queryItems?.first { $0.name == "pair" }?.value)
        } else if url.scheme == "http", let host = parts.host, let mark = parts.fragment, mark.hasPrefix("pair=") {
            found = (MacAddress(host: host, port: parts.port ?? 80), String(mark.dropFirst("pair=".count)))
        } else {
            return nil
        }
        guard let mac = found.0, let secret = found.1, !secret.isEmpty else { return nil }
        self.mac = mac
        self.secret = secret
    }
}

/// 和配对的 Mac 什么时候同步一轮、页面什么时候换到另一边。只有判断，时间由外面给，用例在 ipad/Tests/main.swift。
///
/// 页面同一时间只连一边：Mac 在就连它，不在就由 iPad 自己的白板库接着回答。
struct SyncPace {
    enum Side {
        case own
        case mac
    }

    /// 停笔这么久就同步
    static let rest: TimeInterval = 1.5
    /// 一直在写，也最多隔这么久
    static let longest: TimeInterval = 10
    /// 连着 Mac、什么都没写：只是看看别的白板有没有变
    static let idle: TimeInterval = 15
    /// Mac 不在，或者等着换过去
    static let soon: TimeInterval = 5
    static let rare: TimeInterval = 30
    /// 换边会重新连一次：等手停下来
    static let still: TimeInterval = 2

    private(set) var side = Side.own
    /// 自己接手以后用户换过白板、写过字：连回去时 Mac 跟着看这一块
    private(set) var led = false
    private var touchedAt = -TimeInterval.infinity
    /// 上一轮开始之后第一次动
    private var changedAt: TimeInterval?
    private var startedAt = -TimeInterval.infinity
    private var misses = 0
    private var same = false

    /// 白板上有动静。``mine`` 是用户在这台 iPad 上做的。
    mutating func touch(_ now: TimeInterval, mine: Bool) {
        if mine {
            touchedAt = now
            if side == .own { led = true }
        }
        changedAt = changedAt ?? now
    }

    mutating func began(_ now: TimeInterval) {
        startedAt = now
        changedAt = nil
        same = false
    }

    mutating func ended(ok: Bool) {
        same = ok
        misses = ok ? 0 : misses + 1
    }

    /// 网络变了、回到前台、查到了这台 Mac：马上再试。
    mutating func poke() {
        startedAt = -TimeInterval.infinity
        misses = 0
    }

    func due(_ now: TimeInterval) -> Bool {
        let since = now - startedAt
        if misses > 0 {
            return since >= min(SyncPace.rare, SyncPace.soon * pow(2, Double(misses - 1)))
        }
        if let changed = changedAt, now - max(changed, touchedAt) >= SyncPace.rest || now - changed >= SyncPace.longest {
            return true
        }
        return since >= (side == .own ? SyncPace.soon : SyncPace.idle)
    }

    /// 两边一样、手也停了：可以换到 Mac 那边。
    func mayLeave(_ now: TimeInterval) -> Bool {
        side == .own && same && changedAt == nil && now - touchedAt >= SyncPace.still
    }

    /// 页面连到了这一边。返回连过去时要不要说「跟着我看的这块」。
    mutating func take(_ side: Side) -> Bool {
        let lead = side == .own ? self.side == .mac : led
        if side != self.side { led = false }
        self.side = side
        return lead
    }
}
