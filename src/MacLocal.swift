import AppKit
import Foundation
import ImageIO
import Vision

// No input events, screen capture, network, clipboard or accessibility access.
// The only pixels supplied to this process come from Opensky's current frame.
func output(_ object: Any) throws {
  FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: object))
}
func foreground() -> [String: Any] {
  guard let app = NSWorkspace.shared.frontmostApplication else { return [:] }
  var info: [String: Any] = ["bundle": app.bundleIdentifier ?? ""]
  let screen = CGDisplayBounds(CGMainDisplayID())
  info["ratio"] = Double(screen.width / screen.height)
  guard
    let rows = CGWindowListCopyWindowInfo(
      [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
  else { return info }
  for row in rows {
    guard row[kCGWindowOwnerPID as String] as? Int32 == app.processIdentifier,
      row[kCGWindowLayer as String] as? Int == 0,
      let bounds = row[kCGWindowBounds as String] as? NSDictionary,
      let rect = CGRect(dictionaryRepresentation: bounds),
      rect.width > 330, rect.height > 200
    else { continue }
    if rect.midX >= 0 && rect.midX <= screen.width && rect.midY > 0 && rect.midY <= screen.height {
      info["bounds"] = [
        rect.minX / screen.width, rect.minY / screen.height, rect.width / screen.width,
        rect.height / screen.height,
      ].map { Int(($0 * 1000).rounded()) }
    }
    break
  }
  return info
}
func scan() -> [[String: Any]] {
  let fm = FileManager.default
  var apps = [[String: Any]]()
  func collect(_ u: URL, _ level: Int) {
    let name = u.lastPathComponent
    if name.hasPrefix(".") || name.lowercased().contains("uninstall") || name.contains("卸载")
      || name.contains("备份")
    {
      return
    }
    guard let v = try? u.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]),
      (v.isDirectory == true && v.isSymbolicLink != true) || u.path == "/Applications/Safari.app"
    else { return }
    if u.pathExtension.lowercased() == "app" {
      let wrap = u.appendingPathComponent("WrappedBundle").resolvingSymlinksInPath()
      let target =
        u.path == "/Applications/Safari.app"
        ? u.resolvingSymlinksInPath() : (wrap.path.hasPrefix(u.path + "/Wrapper/") ? wrap : u)
      guard let bundle = Bundle(url: target), let bid = bundle.bundleIdentifier, !bid.isEmpty,
        ["APPL", "FNDR"].contains(bundle.infoDictionary?["CFBundlePackageType"] as? String ?? ""),
        let exe = bundle.executableURL, fm.isExecutableFile(atPath: exe.path)
      else { return }
      var names: Set<String> = [
        u.deletingPathExtension().lastPathComponent, fm.displayName(atPath: u.path),
      ]
      for key in ["CFBundleDisplayName", "CFBundleName"] {
        for dict in [bundle.infoDictionary, bundle.localizedInfoDictionary] {
          if let s = dict?[key] as? String, !s.isEmpty { names.insert(s) }
        }
        for lang in ["zh_CN", "zh-Hans", "zh-Hans_CN"] {
          if let url = bundle.resourceURL?.appendingPathComponent(
            lang + ".lproj/InfoPlist.strings"),
            let s = NSDictionary(contentsOf: url)?[key] as? String, !s.isEmpty
          {
            names.insert(s)
          }
        }
      }
      apps.append(["path": u.path, "id": bid, "names": names.sorted()])
    } else if level > 0,
      let kids = try? fm.contentsOfDirectory(
        at: u, includingPropertiesForKeys: nil, options: .skipsHiddenFiles)
    {
      for kid in kids.sorted(by: { $0.path < $1.path }) { collect(kid, level - 1) }
    }
  }
  for path in [
    "/Applications", "/System/Applications", NSHomeDirectory() + "/Applications",
    "/System/Library/CoreServices/Finder.app",
  ] {
    collect(URL(fileURLWithPath: path, isDirectory: true), 3)
  }
  return apps
}
switch CommandLine.arguments.last {
case "apps":
  try output(scan())
case "default-browser":
  // Query Launch Services only. This URL is never opened.
  let url = URL(string: "https://example.invalid/")!
  let app = NSWorkspace.shared.urlForApplication(toOpen: url)
  try output(["path": app?.resolvingSymlinksInPath().path ?? ""])
case "front":
  try output(foreground())
case "ocr", "title":
  let bytes = FileHandle.standardInput.readDataToEndOfFile()
  guard let src = CGImageSourceCreateWithData(bytes as CFData, nil),
    let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [String: Any],
    let width = props[kCGImagePropertyPixelWidth as String] as? Int,
    let height = props[kCGImagePropertyPixelHeight as String] as? Int,
    width > 0, height > 0, width <= 10000, height <= 10000, width * height <= 25_000_000,
    let img = CGImageSourceCreateImageAtIndex(src, 0, nil)
  else { exit(1) }
  let req = VNRecognizeTextRequest()
  req.recognitionLanguages = ["zh-Hans", "en-US", "zh-Hant"]
  req.recognitionLevel = .accurate
  req.usesLanguageCorrection = true
  let fraction: CGFloat = CommandLine.arguments.last == "title" ? 0.42 : 1
  if fraction != 1 { req.regionOfInterest = CGRect(x: 0, y: 0.58, width: 1, height: 0.42) }
  try VNImageRequestHandler(cgImage: img, options: [:]).perform([req])
  var rows = [[Any]]()
  for obs in req.results ?? [] {
    guard let text = obs.topCandidates(1).first else { continue }
    let b = obs.boundingBox
    rows.append([
      text.string, Int((b.midX * 1000).rounded()), Int(((1 - b.midY) * fraction * 1000).rounded()),
      Int((b.width * 1000).rounded()), Int((b.height * fraction * 1000).rounded()), text.confidence,
    ])
  }
  try output(["ratio": Double(width) / Double(height), "rows": rows])
default: exit(2)
}
