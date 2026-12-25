import Foundation

/// perfect-freehand 1.2.3（MIT，Steve Ruiz）的移植，只搬用得到的：thinning 是 1，半径就是 size × 压感，没有渐细。
///
/// 网页用的是库本身，改过七处，写在 packages/inksync/inksync/web/vendor/perfect-freehand.js 开头，这里用「白板改动」标着；
/// 导出用的移植是 whiteboard/freehand.py。三份对着同一套标准样例测，所以浮点数照原样一次次累加，不改成按下标乘。
enum Freehand {
    static let pi = Double.pi + 0.0001
    static let startCap = 13, endCap = 29, cornerCap = 13
    /// 离末尾这么近的点不要
    static let endNoise = 3.0
    static let minRadius = 0.01

    /// 平滑过的一点：vector 从这一点指回上一点，length 是走到这里的总长。
    struct Knot {
        var at: Point
        var pressure: Double
        var vector: Point
        var length: Double
    }

    static func size(_ a: Point) -> Double { hypot(a.x, a.y) }
    static func side(_ a: Point) -> Point { Point(a.y, -a.x) }
    static func dot(_ a: Point, _ b: Point) -> Double { a.x * b.x + a.y * b.y }
    /// 长度变成 1；没有长度的照原样（白板改动 6）
    static func unit(_ a: Point) -> Point {
        let n = size(a)
        return a / (n == 0 ? 1 : n)
    }
    static func turn(_ a: Point, around c: Point, by r: Double) -> Point {
        let d = a - c, s = sin(r), k = cos(r)
        return Point(d.x * k - d.y * s + c.x, d.x * s + d.y * k + c.y)
    }

    /// 库的 getStrokePoints。
    static func path(_ stroke: [InkPoint], noise: Double, streamline: Double) -> [Knot] {
        guard let first = stroke.first else { return [] }
        let t = 0.15 + (1 - streamline) * 0.85
        var pts = stroke
        if pts.count == 2 {
            let end = pts.removeLast()
            for i in 1...4 {
                let at = first.at + (end.at - first.at) * (Double(i) / 4)
                // 白板改动 1：补出来的点也带上压感
                pts.append(InkPoint(at.x, at.y, first.pressure + (end.pressure - first.pressure) * Double(i) / 4))
            }
        }
        if pts.count == 1 { pts.append(InkPoint(first.at.x + 1, first.at.y + 1, first.pressure)) }

        var out = [Knot(at: first.at, pressure: first.pressure, vector: Point(1, 1), length: 0)]
        out.reserveCapacity(pts.count)
        var begun = false, length = 0.0, before = first.at
        let top = pts.count - 1
        for i in 1...top {
            let at = i == top ? pts[i].at : before + (pts[i].at - before) * t
            if at == before { continue }
            length += size(at - before)
            if i < top && !begun {
                if length < noise {
                    // 白板改动 2：丢掉的点里最重的压感留给起点
                    out[0].pressure = max(out[0].pressure, pts[i].pressure)
                    continue
                }
                begun = true
            }
            out.append(Knot(at: at, pressure: pts[i].pressure, vector: unit(before - at), length: length))
            before = at
        }
        out[0].vector = out.count > 1 ? out[1].vector : Point(0, 0)
        return out
    }

    /// 从 t = 1/segments 起每次加 1/segments，转过一段弧。
    static func arc(_ from: Point, around center: Point, by angle: Double, _ segments: Int, closed: Bool = true) -> [Point] {
        var out = [Point]()
        let step = 1 / Double(segments)
        var t = step
        while closed ? t <= 1 : t < 1 {
            out.append(turn(from, around: center, by: angle * t))
            t += step
        }
        return out
    }

    static func dot(at center: Point, _ radius: Double) -> [Point] {
        let off = center + Point(1, 1)
        return arc(center - unit(side(center - off)) * radius, around: center, by: pi * 2, startCap)
    }

    /// 圆笔尖在 center 从 a 转到 b（都是半径那么长的方向），另一侧从 -a 穿过圆心到 -b。外侧是 a 那一边。
    static func join(_ center: Point, _ a: Point, _ b: Point) -> (outer: [Point], inner: [Point]) {
        let sweep = atan2(a.x * b.y - a.y * b.x, dot(a, b)), steps = max(1, Int((abs(sweep) / (Double.pi / 12)).rounded(.up)))
        let outer = (0...steps).map { turn(center + a, around: center, by: sweep * Double($0) / Double(steps)) }
        return (outer, [center - a, center, center, center - b])
    }

    /// 库的 getStrokeOutlinePoints。cut 的第 0、1 位：起笔、收笔是平口。
    ///
    /// once：给显卡的。库把收笔的圆绕一圈半，急转弯的半圆两侧各走一遍，按 nonzero 填没有分别；显卡是把每条边盖住的
    /// 面积相加，同一段边走两遍，边上的像素就深一倍，成了锯齿。所以改成只走一遍，盖住的地方一样。
    static func outline(_ path: [Knot], size: Double, smoothing: Double, corner: Double, cut: Int, once: Bool = false) -> [Point] {
        guard let first = path.first, let last = path.last, size > 0 else { return [] }
        let n = path.count, total = last.length
        // 白板改动 4：整笔都落在它最粗的那个圆里，就是一个点
        if cut == 0 && total < size {
            let radii = path.map { max(minRadius, size * $0.pressure) }
            let widest = radii.firstIndex(of: radii.max()!)!, center = path[widest].at
            func inside(_ i: Int) -> Bool {
                let d = path[i].at - center
                return dot(d, d).squareRoot() + radii[i] <= radii[widest]
            }
            if radii.indices.allSatisfy(inside) { return dot(at: center, radii[widest]) }
        }
        let apart = (size * smoothing) * (size * smoothing)
        var left = [Point](), right = [Point]()
        left.reserveCapacity(n + 40)
        right.reserveCapacity(n + 40)
        var radius = size * last.pressure, firstRadius: Double?
        var before = first.vector, wasSharp = false
        var lastLeft = first.at, lastRight = first.at

        for (i, knot) in path.enumerated() {
            let isLast = i == n - 1
            // 掐掉末尾那一小段抖动
            if !isLast && total - knot.length < endNoise { continue }
            radius = size * knot.pressure
            if firstRadius == nil { firstRadius = radius }
            radius = max(minRadius, radius)

            let next = isLast ? knot.vector : path[i + 1].vector
            let ahead = isLast ? 1 : dot(knot.vector, next)
            let sharp = dot(knot.vector, before) < corner && !wasSharp
            let nextSharp = ahead < corner
            if once && nextSharp {
                let a = side(knot.vector) * radius, b = side(next) * radius
                // 往哪边拐：右侧（+a）在外面，还是左侧（-a）在外面
                let rightOut = knot.vector.x * next.y - knot.vector.y * next.x < 0
                let (outer, inner) = join(knot.at, rightOut ? a : -a, rightOut ? b : -b)
                left += rightOut ? inner : outer
                right += rightOut ? outer : inner
                (lastLeft, lastRight) = (knot.at - b, knot.at + b)
                before = next
                wasSharp = true
                continue
            }
            if sharp || nextSharp {
                // 急转弯：画一个圆。白板改动 5：前一个点也是急弯时 before 还停在两个弯之前，两侧会对调
                let off = side(wasSharp ? knot.vector : before) * radius
                let step = 1 / Double(cornerCap)
                var t = 0.0, l = lastLeft, r = lastRight
                while t <= 1 {
                    l = turn(knot.at - off, around: knot.at, by: pi * t)
                    r = turn(knot.at + off, around: knot.at, by: pi * -t)
                    left.append(l)
                    right.append(r)
                    t += step
                }
                // 白板改动 7：圆画完停在另一侧，先回到下一段的两侧，各放两次
                if corner != 0 && nextSharp {
                    let off = side(next) * radius
                    (l, r) = (knot.at - off, knot.at + off)
                    left += [l, l]
                    right += [r, r]
                }
                (lastLeft, lastRight) = (l, r)
                if nextSharp { wasSharp = true }
                continue
            }
            wasSharp = false
            if isLast {
                let off = side(knot.vector) * radius
                left.append(knot.at - off)
                right.append(knot.at + off)
                continue
            }
            // 白板改动 3：插值出来的方向归一
            let off = side(unit(next + (knot.vector - next) * ahead)) * radius
            let l = knot.at - off, r = knot.at + off
            if i <= 1 || dot(lastLeft - l, lastLeft - l) > apart {
                left.append(l)
                lastLeft = l
            }
            if i <= 1 || dot(lastRight - r, lastRight - r) > apart {
                right.append(r)
                lastRight = r
            }
            before = knot.vector
        }

        if n == 1 { return dot(at: first.at, firstRadius ?? radius) }
        let way = side(-last.vector)
        let end = cut & 2 == 0 ? arc(last.at + way * radius, around: last.at, by: once ? pi : pi * 3, once ? endCap / 3 : endCap, closed: false)
            : [last.at + way * radius, last.at + way * (radius * 0.99), last.at - way * (radius * 0.99), last.at - way * radius]
        let across = left[0] - right[0]
        let start = cut & 1 == 0 ? arc(right[0], around: first.at, by: pi, startCap)
            : [first.at - across * 0.5, first.at - across * 0.51, first.at + across * 0.51, first.at + across * 0.5]
        return left + end + right.reversed() + start
    }
}
