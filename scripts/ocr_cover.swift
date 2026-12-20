import AppKit
import Foundation
import Vision

guard CommandLine.arguments.count > 1 else { exit(2) }
let url = URL(fileURLWithPath: CommandLine.arguments[1])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["ru-RU", "en-US"]
request.usesLanguageCorrection = false
do {
    try VNImageRequestHandler(url: url).perform([request])
    let lines = (request.results ?? []).sorted { $0.boundingBox.midY > $1.boundingBox.midY }
        .compactMap { $0.topCandidates(1).first?.string }
    let data = try JSONSerialization.data(withJSONObject: ["text": lines.joined(separator: "\n")])
    print(String(data: data, encoding: .utf8) ?? "{}")
} catch {
    fputs("OCR failed: \(error)\n", stderr)
    exit(1)
}
