import Foundation

// ConnectionPlan 的用例：在 Mac 上直接编译运行，不要 iPad 模拟器。编译外壳时先跑（project.yml 的
// preBuildScripts），也可以单独跑：sh ipad/Tests/run.sh

typealias Plan = ConnectionPlan
let mac = MacAddress(host: "studio.local", port: 8000)!
let moved = MacAddress(host: "studio.local", port: 8001)!
let other = MacAddress(host: "air.local", port: 8000)!

var failures = 0

func check(_ condition: Bool, _ what: String, line: Int = #line) {
    if condition { return }
    failures += 1
    // Xcode 认这个格式，会标在构建日志里
    print("ipad/Tests/main.swift:\(line): error: \(what)")
}

/// 一边照做一边记下结果的假外壳：屏幕上是什么、哪些计时器在走、在问谁、在载入谁。
struct Shell {
    var plan = Plan()
    var screen: Plan.Screen?
    var cancel = false
    var timers: [Plan.Timer: TimeInterval] = [:]
    var probing: [MacAddress] = []
    var browsing = false
    var loading: MacAddress?
    var loads = 0
    /// 从开始到现在过了多久（只算走掉的计时器）
    var clock: TimeInterval = 0

    mutating func run(_ step: (inout Plan) -> [Plan.Action]) {
        for action in step(&plan) {
            switch action {
            case let .load(target):
                loading = target
                loads += 1
            case .stopLoading: loading = nil
            case .browse: browsing = true
            case .stopBrowsing:
                browsing = false
                probing = []
            case let .probe(macs): probing = macs
            case let .timer(timer, delay): timers[timer] = delay
            case let .show(screen, cancel):
                self.screen = screen
                self.cancel = cancel
            }
        }
    }

    /// 走到最先到点的那个计时器；正在问的都没有回音。
    mutating func tick() {
        if !probing.isEmpty {
            probing = []
            run { $0.silent() }
        }
        // 同时到点的先走 step：字典没有顺序，不定下来结果会时好时坏
        guard let next = timers.min(by: { ($0.value, $0.key == .step ? 0 : 1) < ($1.value, $1.key == .step ? 0 : 1) })
        else { return }
        clock += next.value
        for key in timers.keys { timers[key]! -= next.value }
        timers[next.key] = nil
        run { $0.fired(next.key) }
    }

    mutating func openPage(_ target: MacAddress) {
        run { $0.open(target) }
        run { $0.pageCommitted() }
        run { $0.pageReady() }
    }
}

/// Mac 睡着了（连得上、不回应，或者主机名查不到）：存着地址启动。
func macAsleepAtStart() {
    var shell = Shell()
    shell.run { $0.open(mac) }
    check(shell.screen == .connecting(mac), "先显示正在连接")
    while shell.screen != .notFound, shell.clock < 60 { shell.tick() }
    check(shell.clock <= 8, "几秒内要说找不到 Mac，用了 \(shell.clock) 秒")
    check(shell.loading == nil, "没有回音的载入要停掉")
    check(shell.browsing, "后台接着找")
    // 一直没有人碰它：每隔几秒问一次，屏幕不来回闪
    for _ in 0..<20 {
        shell.tick()
        check(shell.screen == .notFound, "没有回音时屏幕停在找不到 Mac")
        check(shell.probing == [mac] || shell.timers[.probe] != nil, "一直有下一次")
        check((shell.timers[.probe] ?? 0) <= 3, "隔得不久")
    }
    while shell.probing.isEmpty { shell.tick() }
    shell.run { $0.answered(mac) }
    check(shell.loading == mac && shell.screen == .connecting(mac), "Mac 回来了自动连上")
    shell.run { $0.pageCommitted() }
    shell.run { $0.pageReady() }
    check(shell.screen == .page && !shell.browsing && shell.timers.isEmpty, "连上之后都停下")
}

/// 应用没开（马上被拒绝）、重开之后端口顺延了：靠 Bonjour 找到新的端口。
func portMoved() {
    var shell = Shell()
    shell.run { $0.open(mac) }
    shell.run { $0.pageFailed(pageKept: true) }
    check(shell.screen == .searching && shell.probing == [mac], "马上接着找，也接着问原来的地址")
    shell.run { $0.discovered([moved], matches: [moved]) }
    shell.tick()
    check(shell.probing == [mac, moved], "新找到的也先问一声")
    shell.run { $0.answered(moved) }
    check(shell.loading == moved, "连新的端口")
}

/// Bonjour 还报着一台已经睡着的 Mac：不能一遍遍地载入、超时。
func staleBonjourRecord() {
    var shell = Shell()
    shell.run { $0.search() }
    check(shell.probing.isEmpty, "没存过地址，没有谁可问")
    shell.run { $0.discovered([mac], matches: [mac]) }
    for _ in 0..<20 { shell.tick() }
    check(shell.loads == 0, "没有回音就不载入")
    check(shell.screen == .notFound, "停在找不到 Mac")
}

func firstTimeWithoutAMac() {
    var shell = Shell()
    shell.run { $0.search() }
    shell.tick()
    check(shell.screen == .notFound && shell.clock == Plan.searchLimit && shell.browsing, "5 秒没找到就说，接着找")
    shell.run { $0.discovered([mac], matches: [mac]) }
    shell.tick()
    check(shell.probing == [mac], "后来找到的先问一声")
    shell.run { $0.answered(mac) }
    check(shell.loading == mac, "自动连上")
}

/// 页面到了一半 Mac 没了：以前要等一分钟，一直显示正在连接。
func pageStallsHalfway() {
    var shell = Shell()
    shell.run { $0.open(mac) }
    shell.run { $0.pageCommitted() }
    check(shell.timers[.step] == Plan.pageLimit, "页面开始到了，时限放宽")
    shell.tick()
    check(shell.loading == nil && shell.screen == .searching, "到点就停，不一直转圈")
    check(!shell.cancel, "原来没有页面，没有可退回的地方")
    // 其实是网慢：下一次多等一会儿
    shell.run { $0.answered(mac) }
    shell.run { $0.pageCommitted() }
    check(shell.timers[.step] == Plan.pageLimit * 2, "又超时就等得更久，慢网也载得完")
    for _ in 0..<10 {
        shell.tick()
        shell.run { $0.answered(mac) }
        shell.run { $0.pageCommitted() }
    }
    check(shell.timers[.step] == Plan.pageLimitMax, "有上限")
}

/// 开着的白板断线：外壳不出面，网页自己重连，照样能写。
func openPageStaysUsable() {
    var shell = Shell()
    shell.openPage(mac)
    shell.run { $0.pageFailed(pageKept: true) }
    check(shell.screen == .page, "网页自己重新载入没成，旧页面还在，不能盖住")
    shell.run { $0.retry() }
    check(shell.screen == .page && shell.loads == 1, "回到前台也不打断它")
}

func contentProcessKilled() {
    var shell = Shell()
    shell.openPage(mac)
    shell.run { $0.pageTerminated() }
    check(shell.screen == .connecting(mac) && shell.loading == mac, "网页没了就重新连，不留一块白屏")
    shell.tick()
    check(shell.screen == .searching && !shell.cancel, "页面已经没了，不能退回去")
    while shell.screen != .notFound { shell.tick() }
    check(shell.clock <= 8, "几秒内说找不到")
    shell.run { $0.retry() }
    check(shell.screen == .searching && shell.probing == [mac], "点重试马上问")
}

/// 「换一台 Mac」时 Mac 都不在：以前会停在找不到，退不回还能写的白板。
func switchingCanAlwaysGoBack() {
    var shell = Shell()
    shell.openPage(mac)
    shell.run { $0.search(switching: true) }
    check(shell.screen == .searching && shell.cancel, "一开始就能取消")
    shell.tick()
    check(shell.screen == .notFound && shell.cancel, "没找到也能取消")
    shell.run { $0.discovered([mac], matches: [mac]) }
    check(shell.screen == .list([mac]) && shell.cancel, "只有一台也列出来")
    shell.run { $0.cancel() }
    check(shell.screen == .page && !shell.browsing && shell.loads == 1, "回到原来的页面，不重新载入")

    // 选了一台连不上的：原来的页面还在，照样能退回去
    shell.run { $0.search(switching: true) }
    shell.run { $0.discovered([mac, other], matches: [mac, other]) }
    shell.run { $0.open(other) }
    shell.tick()
    check(shell.screen == .searching && shell.cancel, "连不上另一台时能退回去")
    shell.run { $0.cancel() }
    check(shell.screen == .page && shell.plan.opened == mac, "回到原来那台")

    // 找的时候网页被系统收走了：取消就重新载入
    shell.run { $0.search(switching: true) }
    shell.run { $0.pageTerminated() }
    check(shell.screen == .searching, "不打断查找")
    shell.run { $0.cancel() }
    check(shell.loading == mac && shell.screen == .connecting(mac), "网页没了就重新载入")
}

func severalMacsAndSources() {
    var shell = Shell()
    shell.run { $0.search() }
    shell.run { $0.discovered([mac], matches: [mac]) }
    shell.run { $0.discovered([mac, other], matches: [mac, other]) }
    check(shell.screen == .list([mac, other]), "有两台就让用户选")
    shell.run { $0.discovered([other], matches: [other]) }
    check(shell.screen == .list([other]), "名单跟着变，不自动连")
    shell.run { $0.discovered([], matches: []) }
    check(shell.screen == .searching, "都走了就接着找")

    shell = Shell()
    shell.run { $0.search() }
    shell.run { $0.discovered([other], matches: []) }
    check(shell.screen == .searching, "不是设置里要的来源，先等等")
    shell.tick()
    check(shell.screen == .list([other]), "到点还没有，把找到的都列出来")
}

macAsleepAtStart()
portMoved()
staleBonjourRecord()
firstTimeWithoutAMac()
pageStallsHalfway()
openPageStaysUsable()
contentProcessKilled()
switchingCanAlwaysGoBack()
severalMacsAndSources()

if failures > 0 {
    print("ConnectionPlan：\(failures) 处不对")
    exit(1)
}
print("ConnectionPlan：全部通过")
