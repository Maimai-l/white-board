import CanvasCore
import UIKit

/// 启动参数 -lag：程序匀速写三条横线，同时挪一个系统画的品红色竖条跟着笔。录屏后看墨迹比竖条落后多少，
/// 就知道从拿到采样到画出来差多久。网页那边一样的动作在 compare/lag-web.swift，改一边要改另一边。
final class Lag {
    static let speed = 200.0 // pt/s
    static let rows = [500.0, 640.0, 780.0]
    private let marker = UIView()

    init(_ view: CanvasView) {
        marker.backgroundColor = UIColor(red: 1, green: 0, blue: 1, alpha: 1)
        marker.isHidden = true
        view.addSubview(marker)
        view.canvas.view = Viewport(offset: Point(0, -1600)) // 笔迹都在上面，这里是空的
        view.ink = CanvasView.Ink(tool: .pen, color: 0x1c1c1e, width: 3)
        var began: Double?
        var last = -1
        view.beforeFrame = { [marker] now in
            began = began ?? now + 3
            let at = now - began!, row = Int(at / 4)
            guard at >= 0 else { return view.redraw() }
            func sample(_ at: Double) -> PenSample {
                let p = Point(100 + at.truncatingRemainder(dividingBy: 4) * Lag.speed, Lag.rows[min(row, 2)])
                return PenSample(time: now, at: p, pressure: 0.5, altitude: 1)
            }
            let writing = row < Lag.rows.count && at.truncatingRemainder(dividingBy: 4) < 3
            marker.isHidden = !writing
            if writing {
                let one = sample(at)
                marker.frame = CGRect(x: one.at.x - 2, y: one.at.y + 40, width: 4, height: 40)
                if row == last { view.penMove([one], predicted: []) } else { _ = view.penDown(one) }
                last = row
            } else if last >= 0, view.isWriting {
                view.penUp(sample(Double(last) * 4 + 3))
            }
            if row >= Lag.rows.count {
                NSLog("Lag 写完")
                view.beforeFrame = nil
            }
            view.redraw()
        }
        view.redraw()
    }
}
