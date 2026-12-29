// Reads the words off every page picture of a PDF with the reader built into macOS.
// One JSON line a page: its lines, each with where it stands (0..1, from the top left).
import CoreGraphics
import Foundation
import Vision

let args = CommandLine.arguments
guard args.count == 2, let pdf = CGPDFDocument(URL(fileURLWithPath: args[1]) as CFURL) else {
  FileHandle.standardError.write("no such PDF\n".data(using: .utf8)!)
  exit(2)
}
let scale: CGFloat = 2.5

/// How far from black or gray the print in a box is, 0..1: the strongest colour among its
/// darkest tenth.
func colour(_ ink: CGContext, _ b: CGRect) -> Double {
  guard let data = ink.data?.assumingMemoryBound(to: UInt8.self) else { return 0 }
  let (w, h, row) = (ink.width, ink.height, ink.bytesPerRow)
  let x0 = max(0, Int(b.minX * CGFloat(w))), x1 = min(w, Int(b.maxX * CGFloat(w)))
  let y0 = max(0, Int((1 - b.maxY) * CGFloat(h))), y1 = min(h, Int((1 - b.minY) * CGFloat(h)))
  var seen: [(Int, Int)] = []
  for y in stride(from: y0, to: y1, by: 2) {
    for x in stride(from: x0, to: x1, by: 2) {
      let p = data + y * row + x * 4
      let (r, g, b) = (Int(p[0]), Int(p[1]), Int(p[2]))
      seen.append((r + g + b, max(r, g, b) - min(r, g, b)))
    }
  }
  guard seen.count > 20 else { return 0 }
  seen.sort { $0.0 < $1.0 }
  let dark = seen.prefix(seen.count / 10)
  return Double(dark.reduce(0) { $0 + $1.1 }) / Double(dark.count) / 255
}
for n in 1...pdf.numberOfPages {
  autoreleasepool {
    var lines: [[String: Any]] = []
    if let page = pdf.page(at: n) {
      let box = page.getBoxRect(.cropBox)
      let turned = page.rotationAngle % 180 != 0
      let w = Int((turned ? box.height : box.width) * scale)
      let h = Int((turned ? box.width : box.height) * scale)
      if let ink = CGContext(
        data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
      {
        ink.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ink.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ink.scaleBy(x: scale, y: scale)
        ink.concatenate(page.getDrawingTransform(
          .cropBox, rect: CGRect(x: 0, y: 0, width: CGFloat(w) / scale, height: CGFloat(h) / scale),
          rotate: 0, preserveAspectRatio: true))
        ink.drawPDFPage(page)
        let ask = VNRecognizeTextRequest()
        ask.recognitionLevel = .accurate
        ask.usesLanguageCorrection = true
        ask.recognitionLanguages = ["en-US"]
        if let picture = ink.makeImage() {
          try? VNImageRequestHandler(cgImage: picture).perform([ask])
        }
        for found in ask.results ?? [] {
          guard let best = found.topCandidates(1).first else { continue }
          let b = found.boundingBox
          lines.append([
            "t": best.string, "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height,
            "ink": colour(ink, b),
          ])
        }
      }
    }
    let row = try! JSONSerialization.data(withJSONObject: ["page": n - 1, "lines": lines])
    print(String(data: row, encoding: .utf8)!)
  }
}
