// 语音转文字，全程在本机识别，录音不外传。用法 asr 录音.wav [行话词表.txt]。需要 macOS 26 以上
import AVFoundation
import Foundation
import Speech

func stop(_ s: String) -> Never { FileHandle.standardError.write((s+"\n").data(using: .utf8)!); exit(1) }

/// 同音纠正：读音和行话词完全一样的，换成行话。常用词前面带“问、我们”这类字时不动
func pinyin(_ s: String) -> String {
  let m = NSMutableString(string: s)
  CFStringTransform(m, nil, kCFStringTransformMandarinLatin, false)
  CFStringTransform(m, nil, kCFStringTransformStripDiacritics, false)
  return (m as String).lowercased().replacingOccurrences(of: " ", with: "")
}
func correct(_ text: String, _ words: [String]) -> String {
  let han = { (c: Character) -> Bool in c.unicodeScalars.allSatisfy { $0.value >= 0x4E00 && $0.value <= 0x9FFF } }
  let vocab = words.filter { $0.count >= 2 && $0.allSatisfy(han) }.sorted { $0.count > $1.count }.map { (Array($0), pinyin($0)) }
  var c = Array(text), done = Array(repeating: false, count: c.count)
  let keep = Set(["问", "们", "贵", "本", "客", "户", "回", "到", "去"])
  for (w, p) in vocab {
    guard c.count >= w.count else { continue }
    for i in 0...(c.count-w.count) {
      let part = Array(c[i..<(i+w.count)])
      if part == w { for k in i..<(i+w.count) { done[k] = true }; continue }
      if done[i..<(i+w.count)].contains(true) || !part.allSatisfy(han) || pinyin(String(part)) != p { continue }
      if String(part) == "公司", i > 0, keep.contains(String(c[i-1])) { continue }
      for k in 0..<w.count { c[i+k] = w[k]; done[i+k] = true }
    }
  }
  return String(c).replacingOccurrences(of: "返后", with: "板厚").replacingOccurrences(of: "岸(?=\\s*[RrMm0-9])", with: "按", options: .regularExpression)
}

@main struct ASR {
  static func main() async {
    let a = CommandLine.arguments
    guard a.count > 1, let file = try? AVAudioFile(forReading: URL(fileURLWithPath: a[1])) else { stop("录音打不开") }
    let locale = Locale(identifier: "zh_CN")
    let t = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [], attributeOptions: [])
    do {
      if let r = try await AssetInventory.assetInstallationRequest(supporting: [t]) { try await r.downloadAndInstall() }
      let s = SpeechAnalyzer(modules: [t])
      if a.count > 2, let w = try? String(contentsOfFile: a[2], encoding: .utf8) {
        let c = AnalysisContext()
        c.contextualStrings[.general] = w.split(whereSeparator: \.isWhitespace).map(String.init)
        try await s.setContext(c)
      }
      let words = Task { () -> String in
        var out = ""
        for try await r in t.results where r.isFinal { out += String(r.text.characters) }
        return out
      }
      if let end = try await s.analyzeSequence(from: file) { try await s.finalizeAndFinish(through: end) } else { await s.cancelAndFinishNow() }
      let raw = try await words.value.trimmingCharacters(in: .whitespacesAndNewlines)
      let list = a.count > 2 ? ((try? String(contentsOfFile: a[2], encoding: .utf8)) ?? "").split(whereSeparator: \.isWhitespace).map(String.init) : []
      print(correct(raw, list))
    } catch { stop("识别失败 \(error.localizedDescription)") }
  }
}
