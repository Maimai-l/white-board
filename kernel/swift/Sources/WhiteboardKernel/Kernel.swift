import CWhiteboardKernel
import Foundation

public struct KernelError: Error, CustomStringConvertible {
    public let description: String
}

/// 一个目录里的全部白板。可以在几个线程里同时用。
///
/// 操作、快照和元数据是 JSON，格式和 docs/protocol.zh-CN.md 一样；原型不把它们解成 Swift 的类型。
public final class Kernel: @unchecked Sendable {
    public struct Receipt {
        public let status: String
        public let seq: UInt64
        public let reason: String?
        /// 归一化之后、带 `seq` 的操作，要转给别的连接
        public let op: [String: Any]?
    }

    public enum Event {
        case changed(board: String, op: [String: Any])
        case saved(board: String, seq: UInt64)
        case failed(board: String, reason: String)
        /// 和别的设备合并之后序号接不上了，要重取整块
        case reset(board: String)
    }

    private let handle: OpaquePointer

    public init(directory: URL) throws {
        var problem = wbk_result()
        let opened = wbk_open(directory.path, &problem)
        _ = try Self.take(problem)
        guard let opened else { throw KernelError(description: "打不开白板库") }
        handle = opened
    }

    /// 不存盘：退出前先 `flush()`。
    deinit { wbk_close(handle) }

    private static func take(_ result: wbk_result) throws -> Data? {
        defer { wbk_free(result) }
        let data = result.len == 0 ? Data() : Data(bytes: result.data, count: result.len)
        if result.status == Int32(WBK_FAILED) {
            throw KernelError(description: String(decoding: data, as: UTF8.self))
        }
        return result.status == Int32(WBK_OK) ? data : nil
    }

    private func object(_ result: wbk_result) throws -> [String: Any]? {
        guard let data = try Self.take(result) else { return nil }
        return try JSONSerialization.jsonObject(with: data) as? [String: Any]
    }

    private func text(_ json: Any) throws -> String {
        String(decoding: try JSONSerialization.data(withJSONObject: json), as: UTF8.self)
    }

    // MARK: 一块白板

    public func open(_ board: String, create: [String: Any]? = nil) throws -> [String: Any]? {
        try object(wbk_open_board(handle, board, create.map(text)))
    }

    public func snapshot(_ board: String) throws -> [String: Any]? {
        try object(wbk_snapshot(handle, board))
    }

    /// 同一个 `cid` 只生效一次。
    @discardableResult
    public func apply(_ board: String, cid: String, op: [String: Any]) throws -> Receipt {
        let raw = try object(wbk_apply(handle, board, cid, try text(op), nil)) ?? [:]
        guard let status = raw["status"] as? String, let seq = raw["seq"] as? NSNumber else {
            throw KernelError(description: "回执不完整")
        }
        let op = raw["op"] as? [String: Any]
        return Receipt(status: status, seq: seq.uint64Value, reason: raw["reason"] as? String, op: op)
    }

    /// 光标处删掉 `delete` 个、再打进 `insert`，都按 UTF-16 数（和 `NSRange` 一样）。
    @discardableResult
    public func type(_ board: String, cid: String, box: String, at: Int, delete: Int, insert: String) throws -> Receipt {
        try apply(board, cid: cid, op: ["op": "splice", "id": box, "at": at, "del": delete, "ins": insert])
    }

    public func boards() throws -> [String: Any] {
        try object(wbk_boards(handle)) ?? [:]
    }

    public func editMeta(_ board: String, _ patch: [String: Any]) throws -> [String: Any]? {
        try object(wbk_edit_meta(handle, board, try text(patch), false))
    }

    // MARK: 存盘、事件

    /// 会等到写完，放在后台线程调。返回没存上的和原因。
    public func flush() throws -> [String: String] {
        try object(wbk_flush(handle)) as? [String: String] ?? [:]
    }

    public func takeEvents() throws -> [Event] {
        guard let data = try Self.take(wbk_events(handle)) else { return [] }
        let all = try JSONSerialization.jsonObject(with: data) as? [[Any]] ?? []
        return all.compactMap { one in
            guard one.count == 3, let name = one[0] as? String, let board = one[1] as? String else { return nil }
            switch (name, one[2]) {
            case ("changed", let op as [String: Any]): return .changed(board: board, op: op)
            case ("saved", let seq as NSNumber): return .saved(board: board, seq: seq.uint64Value)
            case ("failed", let reason as String): return .failed(board: board, reason: reason)
            case ("reset", _): return .reset(board: board)
            default: return nil
            }
        }
    }

    // MARK: 设备之间、.wbz

    public func have() throws -> Data {
        try Self.take(wbk_have(handle)) ?? Data()
    }

    /// 对方缺的；什么都不缺时返回 nil。
    public func changes(for have: Data) throws -> Data? {
        try Self.take(have.withUnsafeBytes { wbk_changes(handle, $0.bindMemory(to: UInt8.self).baseAddress, $0.count) })
    }

    /// 返回合不进去的原因。
    public func merge(_ changes: Data) throws -> [String] {
        let result = changes.withUnsafeBytes { wbk_merge(handle, $0.bindMemory(to: UInt8.self).baseAddress, $0.count) }
        guard let data = try Self.take(result) else { return [] }
        return try JSONSerialization.jsonObject(with: data) as? [String] ?? []
    }

    public func importFile(_ board: String, _ file: Data) throws {
        _ = try Self.take(
            file.withUnsafeBytes { wbk_import(handle, board, $0.bindMemory(to: UInt8.self).baseAddress, $0.count) })
    }

    public func exportFile(_ board: String) throws -> Data? {
        try Self.take(wbk_export(handle, board))
    }
}
