import Foundation

/// 看过的文档板的原件（PDF、图片），Mac 不在时用它画任何一页、任何清晰度（docs/ipad-shell.md 第 13 节）。
///
/// 存原件，不存每页的图：一份原件几 MB，每页一张清楚的图就要一两 MB。连着 Mac 时看到哪份，就在后台取哪份，
/// 一次一份。放在 ``Application Support``：系统清理空间时不动它，出门以后不会少一份。总量有上限，超了先删最久没看的。
///
/// 除了 ``draw`` 里画的那一步，都在主线程上。
final class Originals {
    /// 一共最多占这么多
    private static let most = 2 << 30

    private let folder: URL
    private let drawing = DispatchQueue(label: "whiteboard.pages", qos: .userInitiated)
    private var pending: [(mac: MacAddress, board: String)] = []
    private var fetching: String?
    /// Mac 说没有的：没有这个接口的旧版本、没有权限、原件丢了。这次打开 App 不再问
    private var refused: Set<String> = []

    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.default
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.timeoutIntervalForRequest = 60
        config.waitsForConnectivity = false
        return URLSession(configuration: config, delegate: nil, delegateQueue: .main)
    }()

    init(folder: URL) {
        self.folder = folder
    }

    private func file(_ board: String, _ library: String) -> URL {
        folder.appendingPathComponent(library).appendingPathComponent(board)
    }

    /// 正在看 ``mac`` 上的这块文档板：没有原件就排上去取，有就记下刚看过。
    func want(_ board: String, from mac: MacAddress) {
        let file = file(board, PageAddress.library(mac.host))
        if FileManager.default.fileExists(atPath: file.path) {
            try? FileManager.default.setAttributes([.modificationDate: Date()], ofItemAtPath: file.path)
            return
        }
        guard fetching != file.path, !refused.contains(file.path), !pending.contains(where: { $0.mac == mac && $0.board == board })
        else { return }
        pending.append((mac, board))
        fetchNext()
    }

    private func fetchNext() {
        guard fetching == nil, !pending.isEmpty else { return }
        let (mac, board) = pending.removeFirst()
        let file = file(board, PageAddress.library(mac.host))
        fetching = file.path
        let task = session.downloadTask(with: mac.url("/api/doc/\(board)/original")) { [weak self] got, response, error in
            guard let self = self else { return }
            self.fetching = nil
            do {
                if let error = error { throw error }
                let status = (response as? HTTPURLResponse)?.statusCode ?? 0
                if let got = got, status == 200 {
                    try self.keep(got, as: file)
                } else {
                    NSLog("白板外壳：Mac 没有给原件 %@，回复 %d", board, status)
                    self.refused.insert(file.path)
                }
            } catch {
                // 断了、空间不够：下次再看到这份时重新取
                NSLog("白板外壳：原件 %@ 没有存下 %@", board, error.localizedDescription)
            }
            self.fetchNext()
        }
        task.priority = URLSessionTask.lowPriority // 笔迹、页图先走
        task.resume()
    }

    /// 改名是一步：要么没有，要么是完整的一份。
    private func keep(_ got: URL, as file: URL) throws {
        let files = FileManager.default
        try files.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        var whole = folder
        var values = URLResourceValues()
        values.isExcludedFromBackup = true // Mac 上都有
        try whole.setResourceValues(values)
        try files.moveItem(at: got, to: file)
        try files.setAttributes([.modificationDate: Date()], ofItemAtPath: file.path)
        trim(keeping: file)
    }

    private func trim(keeping newest: URL) {
        let keys: Set<URLResourceKey> = [.isRegularFileKey, .fileSizeKey, .contentModificationDateKey]
        var kept: [(url: URL, size: Int, seen: Date)] = []
        let inside = FileManager.default.enumerator(at: folder, includingPropertiesForKeys: Array(keys))
        while let url = inside?.nextObject() as? URL {
            guard let values = try? url.resourceValues(forKeys: keys), values.isRegularFile == true else { continue }
            kept.append((url, values.fileSize ?? 0, values.contentModificationDate ?? .distantPast))
        }
        var total = kept.reduce(0) { $0 + $1.size }
        for one in kept.sorted(by: { $0.seen < $1.seen }) where total > Originals.most {
            guard one.url.lastPathComponent != newest.lastPathComponent else { continue }
            do {
                try FileManager.default.removeItem(at: one.url)
                total -= one.size
            } catch {
                NSLog("白板外壳：旧的原件删不掉 %@", error.localizedDescription)
            }
        }
    }

    /// 自己画一页。没有存着原件返回 false；有就在后台画，画好（或者画不出来）回主线程说。
    func draw(_ page: PageAddress.Sheet, library: String, done: @escaping (Data?) -> Void) -> Bool {
        let file = file(page.board, library)
        guard FileManager.default.fileExists(atPath: file.path) else { return false }
        drawing.async {
            let data = autoreleasepool { PageDrawing.jpeg(of: file, page: page.index, width: page.width) }
            if data == nil { NSLog("白板外壳：画不出 %@ 的第 %d 页", page.board, page.index + 1) }
            DispatchQueue.main.async { done(data) }
        }
        return true
    }
}
