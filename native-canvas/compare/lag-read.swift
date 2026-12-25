// 读一段录屏：每帧找品红色竖条的中线和它上面 60 pt 那一行墨迹的右端，算墨迹落后多少毫秒。
// 用法：swift lag-read.swift 录屏.mp4
import AVFoundation

let track = AVURLAsset(url: URL(fileURLWithPath: CommandLine.arguments[1]))
let reader = try AVAssetReader(asset: track)
guard let video = track.tracks(withMediaType: .video).first else { fatalError("录屏里没有画面") }
let output = AVAssetReaderTrackOutput(track: video, outputSettings: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA])
reader.add(output)
reader.startReading()

let density = 2.0, speed = 200.0
var lags: [Double] = []
var seen = -1.0
while let sample = output.copyNextSampleBuffer(), let image = CMSampleBufferGetImageBuffer(sample) {
    CVPixelBufferLockBaseAddress(image, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
    let base = CVPixelBufferGetBaseAddress(image)!.assumingMemoryBound(to: UInt8.self)
    let stride = CVPixelBufferGetBytesPerRow(image), width = CVPixelBufferGetWidth(image), height = CVPixelBufferGetHeight(image)
    func pixel(_ x: Int, _ y: Int) -> (r: Int, g: Int, b: Int) {
        let p = base + y * stride + x * 4
        return (Int(p[2]), Int(p[1]), Int(p[0]))
    }
    var sum = (x: 0, y: 0, n: 0), spread = (min: width, max: 0)
    // 再往下是网页的笔具盘，取色器里也有品红
    for y in Swift.stride(from: 0, to: min(height, 2000), by: 2) {
        for x in 0..<width {
            let p = pixel(x, y)
            if p.r > 170 && p.b > 170 && p.g < 120 {
                sum = (sum.x + x, sum.y + y, sum.n + 1)
                spread = (min(spread.min, x), max(spread.max, x))
            }
        }
    }
    // 打开白板之前，封面上也可能有品红：散开的不是竖条
    guard sum.n > 100, spread.max - spread.min < 14 else { continue }
    let marker = Double(sum.x) / Double(sum.n) + 0.5, middle = sum.y / sum.n
    // 刚起笔和快写完的不算；录屏里重复的帧只算一次
    guard marker > 250 * density, marker < 680 * density, marker != seen else { continue }
    seen = marker
    let row = middle - Int(60 * density)
    let tip = (0..<width).last { x in (-6...6).contains { let p = pixel(x, row + $0); return p.r + p.g + p.b < 330 } }
    guard let tip = tip else { print("有一帧没找到墨迹"); continue }
    lags.append((marker - Double(tip)) / density / speed * 1000)
}
lags.sort()
guard lags.count > 100 else { fatalError("只认出 \(lags.count) 帧") }
func at(_ part: Double) -> String { String(format: "%.0f", lags[Int(Double(lags.count - 1) * part)]) }
let mean = String(format: "%.1f", lags.reduce(0, +) / Double(lags.count))
print("\(lags.count) 帧，墨迹比竖条晚：平均 \(mean)，5% \(at(0.05))，中位 \(at(0.5))，95% \(at(0.95)) ms")
