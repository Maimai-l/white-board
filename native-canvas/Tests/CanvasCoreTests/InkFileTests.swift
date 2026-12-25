import XCTest

@testable import CanvasCore

final class InkFileTests: XCTestCase {
    func testReadsWhatMaterialsWrites() throws {
        // materials.py 的 ink_file([("marker", "#e03131", 3.0, [1.5, -2, 0.5, 10, 20, 1])])
        let bytes: [UInt8] = [1, 0, 0, 0, 1, 0x31, 0x31, 0xe0, 0, 0, 0, 0x40, 0x40, 2, 0,
                              0, 0, 0xc0, 0x3f, 0, 0, 0, 0xc0, 0, 0, 0, 0x3f, 0, 0, 0x20, 0x41, 0, 0, 0xa0, 0x41, 0, 0, 0x80, 0x3f]
        let strokes = try InkFile.read(Data(bytes))
        XCTAssertEqual(strokes.count, 1)
        XCTAssertEqual(strokes[0].tool, .marker)
        XCTAssertEqual(strokes[0].color, 0xe03131)
        XCTAssertEqual(strokes[0].width, 3)
        XCTAssertEqual(strokes[0].points, [InkPoint(1.5, -2, 0.5), InkPoint(10, 20, 1)])
        XCTAssertThrowsError(try InkFile.read(Data(bytes.dropLast())))
    }
}
