import CanvasCore
import UIKit

/// 工具条下面右边的一排数字。各是什么意思见 Meter.swift 和 README.zh-CN.md。
final class NumbersView: UIStackView {
    private let title = UILabel()
    private var values: [String: UILabel] = [:]
    static let names = ["帧率", "最长", "渲染", "显卡", "延迟", "预测", "内存"]

    init() {
        super.init(frame: .zero)
        alignment = .center
        spacing = 14
        heightAnchor.constraint(equalToConstant: 26).isActive = true
        title.font = .preferredFont(forTextStyle: .footnote)
        title.accessibilityIdentifier = "title"
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        title.setContentHuggingPriority(.defaultLow, for: .horizontal)
        addArrangedSubview(title)
        for name in NumbersView.names {
            let label = UILabel()
            label.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
            label.accessibilityIdentifier = name
            values[name] = label
            addArrangedSubview(label)
        }
    }

    @available(*, unavailable)
    required init(coder: NSCoder) { fatalError("不从 storyboard 建") }

    func show(_ name: String, _ meter: Meter) {
        title.text = name
        func ms(_ seconds: Double?) -> String { seconds.map { String(format: "%.1f ms", $0 * 1000) } ?? "–" }
        let shown = [
            "帧率": meter.framesPerSecond > 0 ? String(format: "%.0f", meter.framesPerSecond) : "–",
            "最长": meter.longest > 0 ? ms(meter.longest) : "–",
            "渲染": ms(meter.render), "显卡": ms(meter.gpu), "延迟": ms(meter.latency), "预测": ms(meter.lead),
            "内存": "\(NumbersView.memory() >> 20) MB",
        ]
        for (name, text) in shown { values[name]?.text = "\(name) \(text)" }
    }

    /// 这个 App 占的内存，和系统判断要不要杀掉它时算的一样，含显存。
    static func memory() -> Int {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<natural_t>.size)
        let result = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) }
        }
        return result == KERN_SUCCESS ? Int(info.phys_footprint) : 0
    }
}
