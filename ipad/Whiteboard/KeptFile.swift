import Foundation

/// 没送到 Mac 的笔迹的第二份（第一份在网页自己的库里，那里系统会清）。写什么、什么时候算送到了由网页定
/// （packages/inksync/inksync/web/app-host.js 的 Keeper，docs/ipad-shell.md 第 13 节）；这里只管写得牢：
///
/// - ``append``：在末尾接一行并落盘。写到一半断电，坏的只是最后一行，读的时候跳过它；下一行从新的一行开始，
///   不会接在坏的后面。
/// - ``replace``：先写好一份新的、落盘，再改名换掉旧的。任何时候文件要么是旧的，要么是新的。
///
/// 每个白板库（一台 Mac）一个文件，放在 ``Application Support``：系统不清，更新 App 也还在，删掉 App 才没有。
/// 所有方法都要在同一个串行队列上调。
struct KeptFile {
    let url: URL

    init(folder: URL, library: String) {
        url = folder.appendingPathComponent("\(library).jsonl")
    }

    func read() throws -> Data {
        guard FileManager.default.fileExists(atPath: url.path) else { return Data() }
        return try Data(contentsOf: url)
    }

    /// 文件里还有哪些没送到的，按编号。算法和 app-host.js 的 ``Keeper.load`` 一样：读不出来的行跳过。
    static func cids(in data: Data) -> Set<String> {
        var found: Set<String> = []
        for line in data.split(separator: UInt8(ascii: "\n")) {
            guard let change = (try? JSONSerialization.jsonObject(with: Data(line))) as? [String: Any] else { continue }
            for item in change["put"] as? [[String: Any]] ?? [] {
                if let cid = item["cid"] as? String, item["op"] != nil { found.insert(cid) }
            }
            found.subtract(change["drop"] as? [String] ?? [])
        }
        return found
    }

    func append(_ line: String) throws {
        try makeFolder()
        try write(Data("\n\(line)\n".utf8), to: url, flags: O_WRONLY | O_CREAT | O_APPEND)
    }

    /// ``aside``：旧的里面有读不出来的，另存一份再换掉。
    func replace(_ text: String, aside: Bool) throws {
        let files = FileManager.default
        try makeFolder()
        if aside, files.fileExists(atPath: url.path) {
            let copy = url.appendingPathExtension("bad-\(Int(Date().timeIntervalSince1970))")
            if !files.fileExists(atPath: copy.path) {
                try files.copyItem(at: url, to: copy)
            }
        }
        let next = url.appendingPathExtension("new")
        try write(Data((text.isEmpty ? "" : text + "\n").utf8), to: next, flags: O_WRONLY | O_CREAT | O_TRUNC)
        guard rename(next.path, url.path) == 0 else { throw KeptFile.failure("改名") }
        // 改名也要落盘：目录里记的还是旧的话，断电后回到旧的那份，最多多送一遍
        let folder = open(url.deletingLastPathComponent().path, O_RDONLY)
        if folder >= 0 {
            fsync(folder)
            close(folder)
        }
    }

    private func makeFolder() throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    }

    private func write(_ data: Data, to url: URL, flags: Int32) throws {
        let file = open(url.path, flags, 0o600)
        guard file >= 0 else { throw KeptFile.failure("打开") }
        defer { close(file) }
        try data.withUnsafeBytes { (bytes: UnsafeRawBufferPointer) in
            var done = 0
            while done < bytes.count {
                let wrote = Foundation.write(file, bytes.baseAddress! + done, bytes.count - done)
                if wrote < 0 && errno == EINTR { continue }
                guard wrote > 0 else { throw KeptFile.failure("写") }
                done += wrote
            }
        }
        guard fsync(file) == 0 else { throw KeptFile.failure("落盘") }
    }

    private static func failure(_ step: String) -> NSError {
        NSError(domain: NSPOSIXErrorDomain, code: Int(errno), userInfo: [
            NSLocalizedDescriptionKey: "\(step)失败 \(String(cString: strerror(errno)))",
        ])
    }
}
