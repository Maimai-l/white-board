import CoreGraphics
import Foundation
import ImageIO
import PDFKit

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

/// 页面是 App 自己带的：Mac 换了端口不用重新载入，换一台才算另一台。
func portMovedWhileOpen() {
    var shell = Shell()
    shell.openPage(mac)
    check(!shell.plan.moved(to: mac), "没变")
    check(!shell.plan.moved(to: other), "别的 Mac 不能自己换过去")
    check(shell.plan.moved(to: moved) && shell.plan.opened == moved && shell.plan.target == moved, "同一台换了端口")
    check(shell.screen == .page && shell.loads == 1, "页面不动")
}

func pageAddresses() {
    typealias Page = PageAddress
    let target = { (text: String) in Page.target(of: URL(string: text)!) }
    check(Page.home(MacAddress(host: "Studio.local", port: 8848)!).absoluteString == "wbapp://studio.local/?role=ipad", "同一台 Mac 一个来源，不带端口")
    check(target("wbapp://studio.local/?role=ipad") == .file("index.html"), "首页")
    check(target("wbapp://studio.local/static/js/app.js?v=1") == .file("static/js/app.js"), "包里的文件")
    check(target("wbapp://studio.local/static/%2E%2E/%2E%2E/Info.plist") == .file("不存在"), "不能走出 pages")
    check(target("wbapp://studio.local/_app/unsent") == .unsent, "没送到的")
    check(target("wbapp://studio.local/_app/space") == .space, "PDF 占多大")
    check(target("wbapp://studio.local/_app/index") == .mac("/?role=ipad&home=1"), "Mac 的首页")
    check(target("wbapp://studio.local/api/doc?name=%E5%9B%BE%2B1.png&folder=") == .mac("/api/doc?name=%E5%9B%BE%2B1.png&folder="), "转给 Mac 的原样带着参数")

    check(Page.sheet("/api/doc/8879e9793f0c/12?w=1600&v=2") == Page.Sheet(board: "8879e9793f0c", index: 12, width: 1600), "文档板的一页")
    for other in ["/api/doc/a/1/text", "/api/doc/a/text-sizes", "/api/doc/a/original", "/api/doc/stage/3", "/api/doc/../3", "/api/doc/a/-1", "/api/thumb/a"] {
        check(Page.sheet(other) == nil, "\(other) 不是一页")
    }

    let at = MacAddress(host: "studio.local", port: 8848)!
    let own = URL(string: "wbapp://studio.local/?role=ipad")!
    let move = { (text: String, download: Bool) in Page.move(to: URL(string: text)!, download: download, from: own, mac: at) }
    check(move("wbapp://studio.local/?role=ipad", false) == .allow, "自己的页面")
    check(move("wbapp://studio.local/apps/qb/", false) == .mac("/apps/qb/"), "应用的页面从 Mac 来")
    check(move("wbapp://studio.local/profile.mobileconfig", false) == .download("/profile.mobileconfig"), "描述文件")
    check(move("http://studio.local:8848/?home=1", false) == .home, "从应用回白板")
    check(move("http://studio.local:8848/apps/qb/", false) == .allow, "应用里面")
    check(move("http://air.local:8848/", false) == .allow, "别的 Mac")
    for from in ["http://studio.local:8900/", "wbapp://air.local/", nil] { // 别的网页让外壳弹出下载
        let stray = { (path: String, download: Bool) in
            Page.move(to: URL(string: "wbapp://studio.local\(path)")!, download: download, from: from.flatMap(URL.init(string:)), mac: at)
        }
        check(stray("/api/export/1?format=pdf", true) == .refuse && stray("/api/export/1", false) == .refuse, "\(from ?? "不知道哪个")网页要下载")
        check(stray("/apps/qb/", false) == .refuse && stray("/?role=ipad", false) == .allow, "别的网页只能回自带的页面")
    }
    check(!Page.carries(MacAddress(host: "a.local", port: 1, source: "qb", path: "/")!), "别的服务用它自己的页面")
    let trusts = { (document: String?, origin: String?) in
        Page.trusts(document: document.flatMap(URL.init(string:)), origin: origin, library: "studio.local")
    }
    check(trusts(own.absoluteString, nil) && trusts("wbapp://Studio.local/", "wbapp://studio.local"), "自己的页面")
    check(!trusts("http://studio.local:8900/", nil), "别的服务的页面，没带来源")
    check(!trusts("http://studio.local:8900/", "wbapp://studio.local"), "主文档不是自带的页面")
    check(!trusts(own.absoluteString, "http://studio.local:8900") && !trusts(own.absoluteString, "null"), "自带的页面里嵌着别人的")
    check(!trusts("wbapp://air.local/", nil) && !trusts("wbapp://air.local/", "wbapp://air.local"), "刚才那台 Mac 的页面")
    check(!trusts(nil, nil), "说不出是哪个页面")
    check(!Page.passes(header: "Origin") && Page.passes(header: "Content-Type"), "来源不带给 Mac")
}

/// 以前用过的每个地址都要找到，连端口。WebKit 自己列的名单里没有 .local 的，所以看它存东西的目录。
func oldAddresses() {
    let web = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("web-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: web) }
    let text = { (value: String) in Data([UInt8(value.utf8.count), 0, 0, 0, 1]) + Data(value.utf8) }
    let origin = { (scheme: String, host: String, port: UInt16?) -> Data in
        text(scheme) + text(host) + (port.map { Data([1, UInt8($0 & 255), UInt8($0 >> 8)]) } ?? Data([0]))
    }
    do {
        let make = { (path: String, data: Data?) in
            let url = web.appendingPathComponent(path)
            let folder = data == nil ? url : url.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try data?.write(to: url)
        }
        // iOS 15：目录名、文件名里就有
        try make("WebsiteData/IndexedDB/v1/http_studio.local_8850/9B93", nil)
        try make("WebsiteData/LocalStorage/http_192.168.1.5_8848.localstorage", Data())
        try make("WebsiteData/IndexedDB/v1/https_example.com_0", nil)
        // iOS 17 起：目录名是乱码，旁边的 origin 文件里写着
        try make("WebsiteData/Default/ZQG/ZQG/origin", origin("http", "air.local", 8850) + origin("http", "air.local", 8850))
        try make("WebsiteData/Default/ABC/ABC/origin", origin("wbapp", "air.local", nil) + origin("wbapp", "air.local", nil))
        try make("WebsiteData/Default/BAD/BAD/origin", Data([4, 0, 0, 0, 1, 104]))
    } catch {
        check(false, "\(error)")
    }
    let old = PageAddress.oldPages(in: web, saved: MacAddress(host: "Studio.local", port: 9000)!).map(\.absoluteString)
    check(old.first == "http://studio.local:9000/", "正在用的那个最先搬")
    check(Set(old) == [
        "http://studio.local:9000/", "http://studio.local:8850/", "http://192.168.1.5:8848/", "http://air.local:8850/",
    ] && old.count == 4, "用过的每个地址，不多不少：\(old)")
}

func keptFile() {
    let folder = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("kept-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: folder) }
    let file = KeptFile(folder: folder, library: "studio.local")
    let lines = { String(decoding: (try? file.read()) ?? Data(), as: UTF8.self).split(separator: "\n").map(String.init) }
    do {
        check(try file.read().isEmpty, "还没有文件")
        try file.append("一")
        try file.append("二")
        check(lines() == ["一", "二"], "往后加")
        // 写到一半断电：最后一行没有写完，也没有换行
        let handle = try FileHandle(forWritingTo: file.url)
        handle.seekToEndOfFile()
        handle.write(Data("\n{\"put\":[{".utf8))
        handle.closeFile()
        try file.append("三")
        check(lines() == ["一", "二", "{\"put\":[{", "三"], "后来的不接在坏的一行后面")
        // 换一份新的时断电：新的写到一半，旧的还是原来的
        try Data("半".utf8).write(to: file.url.appendingPathExtension("new"))
        check(lines().count == 4, "没换成的不算")
        try file.replace("四", aside: true)
        check(lines() == ["四"], "整个换掉")
        // 和网页的算法一样：坏的一行跳过，去掉的不算
        let text = "{\"put\":[{\"cid\":\"1\",\"op\":{}},{\"cid\":\"2\",\"op\":{}},{\"cid\":\"没有操作\"}]}\n\n{\"put\":[{\"cid\":\"9\"\n"
            + "\n{\"put\":[{\"cid\":\"3\",\"op\":{}}],\"drop\":[\"1\"]}\n"
        check(KeptFile.cids(in: Data(text.utf8)) == ["2", "3"], "文件里还有哪些")
        let names = try FileManager.default.contentsOfDirectory(atPath: folder.path)
        check(names.contains { $0.contains("bad-") }, "读不全的旧文件另存一份")
        try file.replace("", aside: false)
        check(try file.read().isEmpty, "都送到了就空了")
    } catch {
        check(false, "\(error)")
    }
}

/// 两页的 PDF，显示框是整页中间的一块，左下角四分之一宽、一半高是红的；第二页要转 90 度看。
func cornerPDF() -> Data {
    let paint = "1 0 0 rg 100 50 50 50 re f 0 0 1 rg 0 0 90 300 re f" // 蓝的在显示框外面，不能露出来
    let page = "<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 300]/CropBox[100 50 300 150]/Resources<<>>/Contents 5 0 R"
    let objects = [
        "<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>", "\(page)>>", "\(page)/Rotate 90>>",
        "<</Length \(paint.utf8.count)>>stream\n\(paint)\nendstream",
    ]
    var text = "%PDF-1.7\n", offsets = ""
    for (i, body) in objects.enumerated() {
        offsets += String(format: "%010d 00000 n \n", text.utf8.count)
        text += "\(i + 1) 0 obj\n\(body)\nendobj\n"
    }
    let start = text.utf8.count
    text += "xref\n0 6\n0000000000 65535 f \n\(offsets)trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n\(start)\n%%EOF"
    return Data(text.utf8)
}

func pageDrawing() {
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("drawing-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: file) }
    /// 图的宽、高，和几个位置（按宽高的比例，从左上角数）是什么颜色：r 红、w 白、? 别的
    func look(_ data: Data?, _ spots: [(Double, Double)]) -> String {
        guard let data = data, let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil)
        else { return "没有画出来" }
        var pixels = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let context = CGContext(
            data: &pixels, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )!
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        context.flush()
        let colors = spots.map { spot -> String in
            let at = (Int(spot.1 * Double(image.height)) * image.width + Int(spot.0 * Double(image.width))) * 4
            let (r, g, b) = (pixels[at], pixels[at + 1], pixels[at + 2])
            if r > 200, g < 90, b < 90 { return "r" }
            return r > 240 && g > 240 && b > 240 ? "w" : "?"
        }
        return "\(image.width)x\(image.height) \(colors.joined())"
    }
    let corners = [(0.1, 0.1), (0.9, 0.1), (0.1, 0.9), (0.9, 0.9)] // 左上、右上、左下、右下
    do {
        try cornerPDF().write(to: file)
        let upright = look(PageDrawing.jpeg(of: file, page: 0, width: 800), corners)
        check(upright == "800x400 wwrw", "一页只画显示框里的，实际 \(upright)")
        let turned = look(PageDrawing.jpeg(of: file, page: 1, width: 400), corners)
        check(turned == "400x800 rwww", "要转的页转好再画，实际 \(turned)")
        check(PageDrawing.jpeg(of: file, page: 2, width: 400) == nil, "没有的页")
        try Data("%PDF-1.7 坏的".utf8).write(to: file)
        check(PageDrawing.jpeg(of: file, page: 0, width: 400) == nil, "坏的原件")

        // 图片做的文档板：透明的地方是白的
        let context = CGContext(
            data: nil, width: 40, height: 20, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        )!
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 10, height: 10))
        let writer = CGImageDestinationCreateWithURL(file as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(writer, context.makeImage()!, nil)
        check(CGImageDestinationFinalize(writer), "写测试图片")
        let picture = look(PageDrawing.jpeg(of: file, page: 0, width: 400), corners)
        check(picture == "400x200 wwrw", "图片，实际 \(picture)")
    } catch {
        check(false, "\(error)")
    }
}

/// iPad 自己导出：照网页给的清单画，写在原件上的和原件拼在一起，拼坏了就整页重画。
func exporting() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("exporting-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: folder) }
    let original = folder.appendingPathComponent("a.pdf")
    let picture = folder.appendingPathComponent("p.png")
    let points: [Float] = [
        0, 10, 10, 1, 90, 10, 1, 90, 30, 1, 10, 30, 4, // 横着的一条
        0, 40, 0, 1, 60, 0, 1, 60, 60, 1, 40, 60, 4, // 竖着的一条
    ]
    let across = "[0,13]", down = "[13,13]"
    func body(_ format: String, _ pages: [String]) -> Data {
        let about = Data("{\"board\":\"a\",\"format\":\"\(format)\",\"pages\":[\(pages.joined(separator: ","))]}".utf8)
        var data = withUnsafeBytes(of: UInt32(about.count).littleEndian) { Data($0) } + about
        points.withUnsafeBytes { data.append(contentsOf: $0) }
        return data
    }
    func sheet(_ draw: [String], _ more: String = "\"back\":\"#ffffff\",\"source\":null", at: String = "[1,0,0]") -> String {
        "{\"paper\":[200,100],\"at\":\(at),\"frame\":[100,60],\(more),\"draw\":[\(draw.joined(separator: ","))],\"ink\":[]}"
    }
    func ink(_ fill: String, _ paths: String, alpha: Double = 1, blend: Int = 0, not: String = "") -> String {
        "{\"fill\":\"\(fill)\",\"alpha\":\(alpha),\"blend\":\(blend),\"paths\":[\(paths)],\"not\":[\(not)]}"
    }
    func work(_ data: Data) throws -> Exporting {
        let kept = FileManager.default.fileExists(atPath: original.path)
        return try Exporting(data, original: { $0 == "a" && kept ? original : nil }, picture: { $0 == "p" ? picture : nil })
    }
    func colors(_ image: CGImage, _ spots: [(Int, Int)]) -> [String] {
        let scale = image.width / 200
        let context = CGContext(
            data: nil, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )!
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let bytes = context.data!.assumingMemoryBound(to: UInt8.self)
        return spots.map { x, y in
            let at = (y * scale * image.width + x * scale) * 4
            return (0..<3).map { bytes[at + $0] > 200 ? "1" : bytes[at + $0] > 80 ? "5" : "0" }.joined()
        }
    }
    /// PDF 的一页，``spots`` 从左上角数
    func look(_ data: Data, _ page: Int, _ spots: [(Int, Int)]) -> [String] {
        let file = folder.appendingPathComponent("out.pdf")
        try? data.write(to: file)
        guard let jpeg = PageDrawing.jpeg(of: file, page: page, width: 800),
              let source = CGImageSourceCreateWithData(jpeg as CFData, nil), let image = CGImageSourceCreateImageAtIndex(source, 0, nil)
        else { return ["打不开"] }
        return colors(image, spots)
    }
    func dark(_ data: Data, _ page: Int, _ area: CGRect) -> Int {
        var spots: [(Int, Int)] = []
        for y in Int(area.minY)..<Int(area.maxY) { for x in Int(area.minX)..<Int(area.maxX) { spots.append((x, y)) } }
        return look(data, page, spots).filter { $0 != "111" }.count
    }
    do {
        try cornerPDF().write(to: original)

        // 位置、先后、荧光笔取深的、擦掉的、出了页框的
        let bright = try work(body("pdf", [sheet([
            ink("#ff0000", across), ink("#ffff00", down, blend: 1),
        ])])).pdf { _, _, _ in Data() }
        let seen = look(bright, 0, [(20, 20), (50, 20), (50, 50), (20, 50), (50, 70)])
        check(seen == ["100", "100", "110", "111", "111"], "一页笔迹，实际 \(seen)")
        let rubbed = try work(body("pdf", [sheet([ink("#ff0000", across, not: down)], at: "[1,100,40]")])).pdf { _, _, _ in Data() }
        let left = look(rubbed, 0, [(120, 60), (150, 60), (180, 60), (20, 20)])
        check(left == ["100", "111", "100", "111"], "擦掉的地方是空的，实际 \(left)")

        // 文字按网页量的宽度画，粗体更黑
        let words = { (bold: Bool) in
            "{\"text\":\"白板\",\"bold\":\(bold),\"color\":\"#000000\",\"x\":10,\"y\":40,\"zoom\":0.4,\"width\":200}"
        }
        let thin = try work(body("pdf", [sheet([words(false)])])).pdf { _, _, _ in Data() }
        let thick = try work(body("pdf", [sheet([words(true)])])).pdf { _, _, _ in Data() }
        let written = CGRect(x: 10, y: 5, width: 82, height: 45)
        check(dark(thin, 0, written) > 200 && dark(thin, 0, CGRect(x: 94, y: 5, width: 100, height: 90)) == 0, "文字画在它的位置")
        check(dark(thick, 0, written) > dark(thin, 0, written), "粗体更粗")
        let page = PDFDocument(data: thin)?.string ?? ""
        check(page.contains("白板"), "导出的字能选中、能搜到，实际 \(page)")

        // 图片：左半边红、右半边蓝，顺时针转 90 度，只留左边四分之三
        let context = CGContext(
            data: nil, width: 80, height: 40, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )!
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 40, height: 40))
        context.setFillColor(CGColor(red: 0, green: 0, blue: 1, alpha: 1))
        context.fill(CGRect(x: 40, y: 0, width: 40, height: 40))
        let writer = CGImageDestinationCreateWithURL(picture as CFURL, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(writer, context.makeImage()!, nil)
        check(CGImageDestinationFinalize(writer), "写测试图片")
        let paste = { (src: String) in
            "{\"picture\":\"\(src)\",\"missing\":\"#808080\",\"box\":[10,0,40,45],\"turn\":[0,1,-1,0],\"part\":[0,0,0.75,1]}"
        }
        let pasted = try work(body("pdf", [sheet([paste("p")])])).pdf { _, _, _ in Data() }
        let parts = look(pasted, 0, [(25, 5), (25, 25), (25, 34), (25, 42), (25, 50)])
        check(parts == ["100", "100", "001", "001", "111"], "图片裁好、转好，实际 \(parts)")
        // 手机竖着拍的：文件里是横的，另外记着方向。转正以后左边是蓝的（顺时针转 90 度：原来下面的到左边）
        let camera = CGContext(
            data: nil, width: 80, height: 40, bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
        )!
        camera.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        camera.fill(CGRect(x: 0, y: 20, width: 80, height: 20)) // 上半边红
        camera.setFillColor(CGColor(red: 0, green: 0, blue: 1, alpha: 1))
        camera.fill(CGRect(x: 0, y: 0, width: 80, height: 20))
        let shot = CGImageDestinationCreateWithURL(picture as CFURL, "public.jpeg" as CFString, 1, nil)!
        CGImageDestinationAddImage(shot, camera.makeImage()!, [kCGImagePropertyOrientation: 6] as CFDictionary)
        check(CGImageDestinationFinalize(shot), "写测试照片")
        let standing = "{\"picture\":\"p\",\"missing\":\"#808080\",\"box\":[10,0,40,60],\"turn\":[1,0,0,1],\"part\":[0,0,1,1]}"
        let photo = try work(body("pdf", [sheet([standing])])).pdf { _, _, _ in Data() }
        let turned = look(photo, 0, [(17, 10), (17, 50), (33, 10), (33, 50)])
        check(turned == ["001", "001", "100", "100"], "照片转正了再画，实际 \(turned)")
        let gone = try work(body("pdf", [sheet([paste("q")])])).pdf { _, _, _ in Data() }
        check(look(gone, 0, [(25, 20)]) == ["555"], "没有的图片是灰框")

        let png = try work(body("png", [sheet([ink("#ff0000", across)], "\"back\":\"#0000ff\",\"source\":null,\"size\":[400,200]")])).png()
        let source = CGImageSourceCreateWithData(png as CFData, nil)!
        let about = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any] ?? [:]
        check(about[kCGImagePropertyPixelWidth] as? Int == 400 && about[kCGImagePropertyPixelHeight] as? Int == 200, "PNG 的大小")
        check(abs((about[kCGImagePropertyDPIWidth] as? Double ?? 0) - 144) < 1, "PNG 记着分辨率，实际 \(about)")
        let flat = colors(CGImageSourceCreateImageAtIndex(source, 0, nil)!, [(20, 20), (150, 80)])
        check(flat == ["100", "001"], "PNG 的内容，纸色铺满整张，实际 \(flat)")

        // 写在原件上的：红块在左下角，笔迹在左上角。替内核拼的有好有坏
        let onPaper = body("pdf", [sheet([ink("#0000ff", across)], "\"back\":null,\"source\":0")])
        let corners = [(5, 5), (20, 20), (5, 95)]
        let bare = look(try Data(contentsOf: original), 0, corners)
        check(bare == ["111", "111", "100"], "原件，实际 \(bare)")
        let job = try work(onPaper)
        var asked: [String] = []
        let good = try job.pdf { old, drawn, plan in
            asked.append(plan)
            let data = NSMutableData()
            var box = CGRect(x: 0, y: 0, width: 200, height: 100)
            let made = CGContext(consumer: CGDataConsumer(data: data)!, mediaBox: &box, nil)!
            made.beginPDFPage(nil)
            PDFDocument(data: old)!.page(at: 0)!.draw(with: .cropBox, to: made)
            made.drawPDFPage(CGPDFDocument(CGDataProvider(data: drawn as CFData)!)!.page(at: 1)!)
            made.endPDFPage()
            made.closePDF()
            return data as Data
        }
        check(look(good, 0, corners) == ["111", "001", "100"], "拼好的，实际 \(look(good, 0, corners))")
        check(asked.count == 1 && asked[0].contains("\"source\":0") && asked[0].contains("\"drawn\":0"), "只拼了一次，实际 \(asked)")

        // 拼出来的少了原件：再拼一次，那一页连同原件整页画
        asked = []
        let mended = try job.pdf { _, drawn, plan in
            asked.append(plan)
            return drawn
        }
        check(look(mended, 0, corners) == ["111", "001", "100"], "整页重画，实际 \(look(mended, 0, corners))")
        check(asked.count == 2 && !asked[1].contains("source"), "第二次不要原件的页，实际 \(asked)")
        // 没写字的页读漏了，成了空白：也看得出来
        let plain = body("pdf", [sheet([], "\"back\":null,\"source\":0"), sheet([ink("#0000ff", across)], "\"back\":null,\"source\":0")])
        let restored = try work(plain).pdf { _, drawn, plan in
            guard plan.contains("source") else { return drawn }
            let data = NSMutableData()
            var box = CGRect(x: 0, y: 0, width: 200, height: 100)
            let made = CGContext(consumer: CGDataConsumer(data: data)!, mediaBox: &box, nil)!
            for _ in 0..<2 {
                made.beginPDFPage(nil)
                made.endPDFPage()
            }
            made.closePDF()
            return data as Data
        }
        check(look(restored, 0, corners) == ["111", "111", "100"], "没写字的页还在，实际 \(look(restored, 0, corners))")
        check(look(restored, 1, corners) == ["111", "001", "100"], "写了字的页也对，实际 \(look(restored, 1, corners))")
        for bad in ["抛错", "不是 PDF"] {
            let redone = try job.pdf { _, _, _ in
                if bad == "抛错" { throw Exporting.Problem.cannotDraw }
                return Data(bad.utf8)
            }
            check(look(redone, 0, corners) == ["111", "001", "100"], "\(bad)时也导得出来，实际 \(look(redone, 0, corners))")
        }

        for broken in [Data(), Data([1, 2]), Data([255, 0, 0, 0, 1]), onPaper.dropLast(3)] {
            do {
                _ = try work(Data(broken))
                check(false, "坏的清单不该收")
            } catch {}
        }
        let outside = body("pdf", [sheet([ink("#ff0000", "[20,999]")])])
        do {
            _ = try work(outside).pdf { _, _, _ in Data() }
            check(false, "出了范围的坐标不该画")
        } catch {}
        try FileManager.default.removeItem(at: original)
        do {
            _ = try work(onPaper)
            check(false, "原件不在时说没有")
        } catch Exporting.Problem.noOriginal {}
    } catch {
        check(false, "\(error)")
    }
}

/// iPad 自己收下的文件：认得是什么，照片转正，图片按内容起名。
func ownFiles() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("own-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: folder) }
    let files = OwnFiles(folder: folder)
    /// 宽 40、高 20 的图，``turn`` 是相机记的方向
    func photo(_ type: String, turn: Int = 1, clear: Bool = false) -> Data {
        let context = CGContext(
            data: nil, width: 40, height: 20, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: (clear ? CGImageAlphaInfo.premultipliedLast : .noneSkipLast).rawValue
        )!
        context.setFillColor(CGColor(red: 1, green: 0, blue: 0, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 20, height: 20))
        let data = NSMutableData()
        let writer = CGImageDestinationCreateWithData(data, type as CFString, 1, nil)!
        CGImageDestinationAddImage(writer, context.makeImage()!, [kCGImagePropertyOrientation: turn] as CFDictionary)
        check(CGImageDestinationFinalize(writer), "写测试图片 \(type)")
        return data as Data
    }
    func refuses(_ what: String, _ work: () throws -> Void) {
        do {
            try work()
            check(false, "\(what) 不该收")
        } catch is OwnFiles.Refused {
        } catch { check(false, "\(what)：\(error)") }
    }
    func size(_ data: Data) -> String {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil)
        else { return "打不开" }
        return "\(image.width)x\(image.height)"
    }
    do {
        for name in ["docs", "incoming"] {
            try FileManager.default.createDirectory(at: folder.appendingPathComponent(name), withIntermediateDirectories: true)
        }
        let paper = try files.take(cornerPDF(), as: "a")
        check(paper == .init(type: "pdf", ext: ".pdf", pages: [[200, 100], [100, 200]], total: 2), "PDF 的页，实际 \(paper)")
        check(files.original("a", staged: true)?.lastPathComponent == "a.pdf" && files.original("a") == nil, "PDF 放在 incoming")
        refuses("坏的 PDF") { _ = try files.take(Data("%PDF-1.7 坏的".utf8), as: "b") }
        check(files.original("b", staged: true) == nil, "坏的 PDF 不留下")
        refuses("不是图片的") { _ = try files.take(Data("你好".utf8), as: "c") }
        refuses("空的") { _ = try files.take(Data(), as: "c") }

        let turned = try files.take(photo("public.jpeg", turn: 6), as: "d")
        check(turned == .init(type: "image", ext: ".jpg", pages: [[20, 40]], total: 1), "转 90 度的照片，实际 \(turned)")
        let stored = try Data(contentsOf: files.original("d", staged: true)!)
        check(size(stored) == "20x40", "存的是转正了的，实际 \(size(stored))")
        let heic = try files.take(photo("public.heic"), as: "e")
        check(heic.ext == ".jpg" && heic.pages == [[40, 20]], "HEIC 换成 JPEG，实际 \(heic)")
        let plain = photo("public.png")
        check(try files.take(plain, as: "f").ext == ".png", "PNG 照存")
        check(try Data(contentsOf: files.original("f", staged: true)!) == plain, "PNG 一个字节也不改")

        let camera = photo("public.jpeg", turn: 8)
        let name = OwnFiles.name(of: camera)
        let picture = try files.takePicture(camera, named: name)
        check(picture == .init(src: name, width: 20, height: 40), "图片的名字和转正后的大小，实际 \(picture)")
        check(try Data(contentsOf: files.picture(name)!) == camera, "图片原样存")
        let view = try OwnFiles.view(of: files.picture(name)!, span: 4096)
        check(view.type == "image/jpeg" && size(view.data) == "20x40", "给屏幕的转正、不放大，实际 \(view.type) \(size(view.data))")
        let clear = try files.takePicture(photo("public.png", clear: true), named: "")
        check(try OwnFiles.view(of: files.picture(clear.src)!, span: 640).type == "image/png", "有透明的给 PNG")
        check(OwnFiles.name(of: Data("abc".utf8)) == "ba7816bf8f01cfea414140de5dae2223b00361a3", "名字的算法")
        refuses("断在半路的图片") { _ = try files.takePicture(camera.prefix(camera.count / 2), named: "") }
        check((try? files.takePicture(camera, named: String(repeating: "0", count: 40))) == nil, "名字对不上")
        check(files.picture("../../docs/a") == nil && files.picture(String(repeating: "f", count: 40)) == nil, "没有的图片")
    } catch {
        check(false, "\(error)")
    }
}

/// 配对之后页面的来源不变、认得出是同一台，二维码读得出来。
func pairedMac() {
    let paired = Paired(origin: "studio.local", host: "studio-2.local", port: 8849, name: "Studio", library: "aa", key: "k")
    let mac = paired.address
    check(PageAddress.home(mac).absoluteString == "wbapp://studio.local/?role=ipad", "Mac 改了名，页面的地址不变")
    check(mac.url("/ws").absoluteString == "http://studio-2.local:8849/ws", "请求去新的地址")
    var alone = paired
    alone.key = ""
    check(alone.address.isOwn && PageAddress.library(alone.address) == "studio.local", "移除之后用自己的白板库，来源还是那个")

    var found = MacAddress(host: "other.local", port: 1)!
    found.library = "aa"
    check(paired.matches(found), "编号一样就是同一台")
    found = MacAddress(host: "studio-2.local", port: 1)!
    check(paired.matches(found), "没有编号的看主机名")
    found.library = "bb"
    check(!paired.matches(found), "主机名一样，白板库换了")
    check(!paired.matches(MacAddress(host: "studio-2.local", port: 1, source: "qb", path: "/")!), "别的服务")

    let code = { (text: String) in PairCode(URL(string: text)!) }
    check(code("http://studio.local:8848/#pair=s3cret")?.secret == "s3cret", "二维码")
    check(code("http://studio.local:8848/#pair=s3cret")?.mac.port == 8848, "二维码里的端口")
    check(code("whiteboard-shell://connect?host=studio.local&port=8848&pair=s3cret")?.secret == "s3cret", "在 App 中打开")
    for other in ["http://studio.local:8848/", "http://studio.local/#pair=", "https://example.com/#pair=x", "whiteboard-shell://connect?host=studio.local&port=8848"] {
        check(code(other) == nil, "\(other) 不是配对的")
    }
}

/// 什么时候同步、什么时候换边。
func syncPace() {
    var pace = SyncPace()
    check(pace.due(0), "一打开就同步")
    pace.began(0)
    pace.ended(1, ok: false)
    check(!pace.due(4) && pace.due(5), "没有回音，5 秒后再试")
    for _ in 0 ..< 6 { pace.began(10); pace.ended(10, ok: false) }
    check(!pace.due(39) && pace.due(40), "一直没有，30 秒试一次")
    pace.poke()
    check(pace.due(10), "网络变了马上试")

    check(pace.take(.own), "自己的白板库总是跟着用户")
    pace.changed(50, mine: true)
    pace.began(52)
    pace.changed(52.5, mine: true)
    pace.ended(53, ok: true)
    check(!pace.mayLeave(60), "同步的时候又写了，还不一样，不能换")
    pace.began(60)
    pace.ended(61, ok: true)
    pace.moving(61.5)
    check(!pace.mayLeave(63) && pace.mayLeave(64), "一样了，也要等手停下来")
    check(pace.isFresh(64) && !pace.isFresh(67), "刚同步好的一会儿不用再来一轮")
    check(pace.take(.mac), "离开时写过，Mac 跟着看这块")
    check(!pace.take(.mac), "再连一次就不用了")
    var reopened = SyncPace(led: true)
    check(reopened.take(.own) && reopened.take(.mac) && !reopened.led, "关掉 App 之前写过，再打开也跟")

    pace.began(99)
    pace.ended(99.5, ok: true)
    pace.changed(100, mine: true)
    check(!pace.due(101) && pace.due(101.5), "停笔一会儿就同步")
    for second in 101 ... 110 { pace.changed(TimeInterval(second), mine: true) }
    check(pace.due(110), "一直写也不超过 10 秒")
    pace.began(110)
    pace.ended(111, ok: true)
    check(!pace.due(124) && pace.due(125), "没事的时候 15 秒看一次")
    pace.lost()
    check(!pace.isFresh(112), "断了之后刚才的不算")
}

/// 配对的回答怎么读。
func pairAnswers() {
    let failure = { (status: Int, said: [String: Any]) -> PairRequest.Failure? in
        if case let .failure(why) = PairRequest.read(status, said) { return why }
        return nil
    }
    check(failure(200, [:]) == nil && failure(0, [:]) == .unreachable, "成了、连不上")
    check(failure(403, ["reason": "wrong"]) == .wrongCode && failure(403, ["reason": "over"]) == .expiredCode, "码不对、过期")
    check(failure(409, ["protocol": 2]) == .appTooOld && failure(409, ["protocol": 0]) == .macTooOld, "哪一边旧")
    check(failure(404, [:]) == .macTooOld && failure(507, [:]) == .macFull, "没有配对的旧版本、存不下")
}

pageDrawing()
exporting()
ownFiles()
pairedMac()
syncPace()
pairAnswers()
macAsleepAtStart()
portMovedWhileOpen()
pageAddresses()
oldAddresses()
keptFile()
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
