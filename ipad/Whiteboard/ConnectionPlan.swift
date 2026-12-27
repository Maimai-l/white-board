import Foundation

/// 外壳连 Mac 的每一步怎么走（docs/ipad-shell.md 4.1 节）。
///
/// 只有判断，不碰界面、网络和计时器：发生了什么交给下面的方法，返回接着要做的事，由
/// ShellViewController 去做。Mac 没开、睡着、换了端口、页面载入到一半没了，各种顺序都能在
/// ipad/Tests/main.swift 里直接验（编译外壳时先跑一遍，见 project.yml）。
///
/// 每一步都有时限：没有哪种情况会一直转圈，也没有哪种失败要用户点了才再试。
struct ConnectionPlan {
    enum Screen: Equatable {
        /// 状态页收起来，看到的是网页
        case page
        case connecting(MacAddress)
        case searching
        case notFound
        case list([MacAddress])
    }

    enum Timer: Hashable {
        /// 当前这一步的时限
        case step
        /// 找不到 Mac 时，隔一会儿再问一次
        case probe
    }

    enum Action: Equatable {
        case load(MacAddress)
        case stopLoading
        /// 重新开始用 Bonjour 查找
        case browse
        case stopBrowsing
        /// 问这几台有没有回音：有一台应答就报 ``answered``，都没有就报 ``silent``
        case probe([MacAddress])
        /// ``nil`` 是取消。同一种计时器只有一个，新的顶掉旧的
        case timer(Timer, TimeInterval?)
        /// ``cancel``：给不给「取消」，回到还开着的网页
        case show(Screen, cancel: Bool)
    }

    enum Phase: Equatable {
        case idle
        case loading
        case searching
        case notFound
        case listing
        case open
    }

    /// 从开始载入到收到页面的第一个字节
    static let answerLimit: TimeInterval = 5
    /// 收到页面之后，到页面跑起来。慢网上每次超时加倍，免得永远载不完
    static let pageLimit: TimeInterval = 10
    static let pageLimitMax: TimeInterval = 40
    /// 没有存过地址，只能等 Bonjour
    static let searchLimit: TimeInterval = 5
    /// 存的地址刚试过不行，再找一小会儿就说找不到（后台接着找）
    static let shortSearchLimit: TimeInterval = 2
    /// 第一台出现之后稍等一下，看还有没有别的跟着出现，免得有两台时直接连上先报到的那台
    static let settleDelay: TimeInterval = 1
    static let probeInterval: TimeInterval = 2

    private(set) var phase = Phase.idle
    /// 正在连或最后一次要连的那台
    private(set) var target: MacAddress?
    /// 网页现在是哪一台的
    private(set) var opened: MacAddress?
    /// 网页还在、还能写字（哪怕连不上 Mac 了）
    private(set) var pageAlive = false
    /// 用户在页面里要换一台：只有一台也列出来，不自动连
    private var switching = false
    /// 刚找到一台，等一下就去问它
    private var settling = false
    private var committed = false
    private var slowLoads = 0
    private var found: [MacAddress] = []
    private var matches: [MacAddress] = []

    // MARK: - 用户和系统要做的

    /// 连这一台：保存的地址、一键链接、列表里点的。
    mutating func open(_ mac: MacAddress) -> [Action] {
        target = mac
        phase = .loading
        switching = false
        committed = false
        return [
            .stopBrowsing,
            .timer(.probe, nil),
            .show(.connecting(mac), cancel: false),
            .load(mac),
            .timer(.step, ConnectionPlan.answerLimit),
        ]
    }

    /// 从头查找。``switching``：页面里点了「换一台 Mac」。
    mutating func search(switching: Bool = false) -> [Action] {
        self.switching = switching
        target = nil
        return seek(limit: ConnectionPlan.searchLimit)
    }

    /// 「重试」，以及找不到 Mac 时回到前台：马上再问一次、重新查找。
    mutating func retry() -> [Action] {
        guard phase == .notFound || phase == .searching else { return [] }
        return seek(limit: ConnectionPlan.searchLimit)
    }

    /// 「取消」：回到还开着的网页。网页这期间被系统收走了就重新载入。
    mutating func cancel() -> [Action] {
        guard let mac = opened else { return [] }
        guard pageAlive else { return open(mac) }
        target = mac
        return showPage()
    }

    // MARK: - 网页的动静

    /// 新页面开始到了，原来的网页已经被换掉。
    mutating func pageCommitted() -> [Action] {
        guard phase == .loading else { return [] }
        pageAlive = false
        committed = true
        let limit = min(ConnectionPlan.pageLimitMax, ConnectionPlan.pageLimit * pow(2, Double(slowLoads)))
        return [.timer(.step, limit)]
    }

    /// 页面能用了：载入完成，或者网页自己来握手了。
    mutating func pageReady() -> [Action] {
        guard phase == .loading else {
            return []
        }
        opened = target
        pageAlive = true
        slowLoads = 0
        return showPage()
    }

    /// 载入失败。``pageKept``：新页面一个字节都没到，原来的网页还在。在 macOS 14.5 的 WKWebView 上试过：
    /// 重新载入没有回音、再 stopLoading，原来的网页内容和计时器都还在，外壳发起的和网页自己发起的都一样。
    mutating func pageFailed(pageKept: Bool) -> [Action] {
        switch phase {
        case .loading:
            return lost()
        case .open where !pageKept:
            pageAlive = false
            return lost()
        default:
            // 网页自己重新载入没成（Mac 刚好没了）：旧网页还在、还能写，不拿状态页盖住它
            return []
        }
    }

    /// 系统收走了网页的进程（内存不够，多半发生在后台）：网页没了，重新连。
    mutating func pageTerminated() -> [Action] {
        pageAlive = false
        guard phase == .open || phase == .loading, let mac = target ?? opened else { return [] }
        return open(mac)
    }

    /// 开着的那台换了端口（Mac 应用重开之后端口变了）。页面是 App 自己带的，不用重新载入，之后的请求走新的。
    /// 不是同一台、没有变就返回 false。
    mutating func moved(to mac: MacAddress) -> Bool {
        guard phase == .open, let now = opened, now.host.lowercased() == mac.host.lowercased(),
              now.source == mac.source, now.port != mac.port
        else { return false }
        opened = mac
        target = mac
        return true
    }

    /// 配对的 Mac 换了地址、刚刚配好对、取消了配对：页面不动，之后算是这一台的。
    mutating func relocated(to mac: MacAddress) {
        guard phase == .open else { return }
        opened = mac
        target = mac
    }

    // MARK: - 查找

    /// Bonjour 找到的有变化。``matches`` 是其中符合「设置」里来源的。
    mutating func discovered(_ found: [MacAddress], matches: [MacAddress]) -> [Action] {
        self.found = found
        self.matches = matches
        switch phase {
        case .listing:
            return found.isEmpty ? seek(limit: ConnectionPlan.searchLimit) : list()
        case .searching, .notFound:
            if matches.isEmpty {
                return []
            }
            if switching || matches.count > 1 {
                return list()
            }
            // 只有一台：先问它有没有回音再连。Mac 睡着之后 Bonjour 还会报上一阵子
            settling = true
            return [.timer(.probe, ConnectionPlan.settleDelay)]
        default:
            return []
        }
    }

    mutating func answered(_ mac: MacAddress) -> [Action] {
        guard phase == .searching || phase == .notFound, !switching else { return [] }
        return open(mac)
    }

    mutating func silent() -> [Action] {
        // 正等着问新找到的那台：原来的地址没有回音，不能把它往后推
        guard phase == .searching || phase == .notFound, !switching, !settling else { return [] }
        return [.timer(.probe, ConnectionPlan.probeInterval)]
    }

    mutating func fired(_ timer: Timer) -> [Action] {
        switch (timer, phase) {
        case (.step, .loading):
            if committed {
                slowLoads += 1
            }
            return [.stopLoading] + lost()
        case (.step, .searching):
            // 没有「设置」里要的那个来源：把找到的都列出来，让用户自己选
            if matches.isEmpty && !found.isEmpty {
                return list()
            }
            phase = .notFound
            return [.show(.notFound, cancel: canCancel)]
        case (.probe, .searching), (.probe, .notFound):
            settling = false
            return ask()
        default:
            return []
        }
    }

    // MARK: -

    private var canCancel: Bool { opened != nil && (pageAlive || switching) }

    private mutating func showPage() -> [Action] {
        phase = .open
        switching = false
        return [.stopBrowsing, .timer(.step, nil), .timer(.probe, nil), .show(.page, cancel: false)]
    }

    /// 要连的那台没有回音：接着问它，同时用 Bonjour 找（它可能换了端口）。
    private mutating func lost() -> [Action] {
        seek(limit: ConnectionPlan.shortSearchLimit)
    }

    private mutating func seek(limit: TimeInterval) -> [Action] {
        phase = .searching
        // 重新开始查找：以前找到的可能已经不在了，还在的会再报一次
        found = []
        matches = []
        settling = false
        return [.browse, .show(.searching, cancel: canCancel), .timer(.probe, nil), .timer(.step, limit)] + ask()
    }

    private func ask() -> [Action] {
        guard !switching else { return [] }
        var macs = target.map { [$0] } ?? []
        if let only = matches.first, matches.count == 1, !macs.contains(only) {
            macs.append(only)
        }
        return macs.isEmpty ? [] : [.probe(macs)]
    }

    private mutating func list() -> [Action] {
        phase = .listing
        return [
            .timer(.step, nil),
            .timer(.probe, nil),
            .show(.list(matches.isEmpty ? found : matches), cancel: canCancel),
        ]
    }
}
