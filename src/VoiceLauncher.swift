import AppKit
import ApplicationServices

/// A one-shot user application. It never changes the shell or login environment.
@main
struct VoiceLauncher {
  static let root = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Library/Application Support/OpenskyZh")
  static let appID = "app.opensky.desktop"

  struct Options: Decodable {
    let opensky_app: String
  }

  enum LaunchError: Error { case invalidSettings }

  static func target(_ folder: URL) throws -> (URL, UInt16) {
    let options = try JSONDecoder().decode(
      Options.self,
      from: Data(contentsOf: folder.appendingPathComponent("runtime.json")))
    let url = URL(fileURLWithPath: (options.opensky_app as NSString).expandingTildeInPath)
    let text = try String(contentsOf: folder.appendingPathComponent("speech-port"), encoding: .utf8)
    guard let port = UInt16(text.trimmingCharacters(in: .whitespacesAndNewlines)),
      port > 1024, let bundle = Bundle(url: url), bundle.bundleIdentifier == appID,
      let executable = bundle.executableURL,
      FileManager.default.isExecutableFile(atPath: executable.path)
    else {
      throw LaunchError.invalidSettings
    }
    return (url, port)
  }

  static func main() {
    let args = CommandLine.arguments
    if args.count == 3 && args[1] == "--check" {
      do {
        _ = try target(URL(fileURLWithPath: args[2]))
        print("Opensky launcher ready")
      } catch { exit(2) }
      return
    }
    if args.count == 2 && args[1] == "--video-access" {
      if !AXIsProcessTrusted() {
        let key = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
        _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
      }
      return
    }
    if args.count > 1 && args[1].hasPrefix("--video") {
      if args.count == 4 && args[1] == "--video" {
        VideoAccess.start(args[2], args[3])
      }
      return
    }
    let app = NSApplication.shared
    do {
      let (url, port) = try target(root)
      if let running = NSRunningApplication.runningApplications(withBundleIdentifier: appID).first {
        // Existing processes keep their original environment. Never force-quit one.
        running.activate(options: [])
        return
      }
      let options = NSWorkspace.OpenConfiguration()
      options.environment = ["OPENSKY_WHISPER_PORT": String(port)]
      options.activates = true
      NSWorkspace.shared.openApplication(at: url, configuration: options) { _, error in
        if let error = error { NSAlert(error: error).runModal() }
        app.terminate(nil)
      }
      app.run()
    } catch {
      let alert = NSAlert()
      alert.messageText = "无法启动 Opensky"
      alert.informativeText = "请检查 Opensky 所在位置，再运行 manage.py doctor。"
      alert.runModal()
    }
  }
}
