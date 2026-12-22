import AppKit
import Darwin
import Foundation

// One per-user launch observer. No global environment, microphone, screen or input access.
let appID = "app.opensky.desktop"
let speechKey = "OPENSKY_WHISPER_PORT"

struct Target {
  let url: URL
  let port: String

  private struct Config: Decodable {
    let openskyApp: String
    enum CodingKeys: String, CodingKey { case openskyApp = "opensky_app" }
  }
  private struct Endpoint: Decodable {
    let port: UInt16
    let path: String
  }
  private struct Preferences: Decodable {
    let provider: String
    let customBaseUrl: String
  }

  static func load(_ root: URL) -> Target? {
    let prefs = root.deletingLastPathComponent().appendingPathComponent("Opensky/preferences.json")
    let runtime = root.appendingPathComponent("runtime.json")
    func read<T: Decodable>(_ type: T.Type, _ file: URL) -> T? {
      guard let data = try? Data(contentsOf: file) else { return nil }
      return try? JSONDecoder().decode(type, from: data)
    }
    var path = "/Applications/Opensky.app"
    if FileManager.default.fileExists(atPath: runtime.path) {
      guard let cfg = read(Config.self, runtime) else { return nil }
      path = (cfg.openskyApp as NSString).expandingTildeInPath
    }
    let url = URL(fileURLWithPath: path).resolvingSymlinksInPath()
    guard let endpoint = read(Endpoint.self, root.appendingPathComponent("local.json")),
      let current = read(Preferences.self, prefs), current.provider == "custom",
      current.customBaseUrl == "http://127.0.0.1:\(endpoint.port)\(endpoint.path)",
      let value = try? String(
        contentsOf: root.appendingPathComponent("speech-port"), encoding: .utf8),
      let number = UInt16(value.trimmingCharacters(in: .whitespacesAndNewlines)), number > 1024,
      let bundle = Bundle(url: url), bundle.bundleIdentifier == appID,
      let executable = bundle.executableURL,
      FileManager.default.isExecutableFile(atPath: executable.path)
    else { return nil }
    return Target(url: url, port: String(number))
  }

  func matches(_ app: NSRunningApplication) -> Bool {
    return !app.isTerminated && app.bundleIdentifier == appID
      && app.bundleURL?.resolvingSymlinksInPath().path == url.path
  }

  enum Connection: String { case attached, missing, different, unknown }

  // Read only the verified app's process record in memory. Never print or persist its contents.
  func connection(_ app: NSRunningApplication) -> Connection {
    guard matches(app), app.processIdentifier > 1 else { return .unknown }
    var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, app.processIdentifier]
    var count = 0
    guard sysctl(&mib, 3, nil, &count, nil, 0) == 0, count > 0, count <= 4 * 1024 * 1024
    else { return .unknown }
    var record = Data(count: count)
    let status = record.withUnsafeMutableBytes { bytes in
      sysctl(&mib, 3, bytes.baseAddress, &count, nil, 0)
    }
    guard status == 0, count > 0, matches(app) else { return .unknown }
    record.count = count
    let key = "\0" + speechKey + "="
    if record.range(of: Data((key + port + "\0").utf8)) != nil { return .attached }
    if record.range(of: Data(key.utf8)) != nil { return .different }
    // Never restart if macOS did not expose the environment.
    return record.range(of: Data("\0HOME=".utf8)) != nil ? .missing : .unknown
  }
}

final class Session {
  let root: URL
  let workspace = NSWorkspace.shared
  var opening = false
  var lastRepair: Date = .distantPast
  var repairing: NSRunningApplication?
  var observed = false
  var instances: [NSRunningApplication] {
    NSRunningApplication.runningApplications(withBundleIdentifier: appID)
      .filter { !$0.isTerminated }
  }

  init(_ root: URL) { self.root = root }

  func openQuietly() {
    guard !opening, instances.isEmpty, let target = Target.load(root) else { return }
    opening = true
    let options = NSWorkspace.OpenConfiguration()
    options.environment = [speechKey: target.port]
    options.arguments = ["--login"]
    options.activates = false
    options.addsToRecentItems = false
    options.promptsUserIfNeeded = false
    workspace.openApplication(at: target.url, configuration: options) { app, _ in
      DispatchQueue.main.async {
        self.opening = false
        // A confirmed connection ends the failure cooldown. A later manual
        // quit and immediate relaunch is a separate launch, not a retry loop.
        if let app, target.connection(app) == .attached { self.lastRepair = .distantPast }
      }
    }
  }

  func inspect(_ app: NSRunningApplication) {
    guard !opening, repairing == nil, instances.count == 1, let target = Target.load(root),
      target.matches(app), let launched = app.launchDate, abs(launched.timeIntervalSinceNow) < 12,
      Date().timeIntervalSince(lastRepair) >= 20, target.connection(app) == .missing
    else { return }
    // One graceful request, only for a newly launched instance with no speech port.
    // Normal termination, long-running instances and explicit alternative ports are left alone.
    repairing = app
    lastRepair = Date()
    guard app.terminate() else {
      repairing = nil
      return
    }
    waitForExit(app, remaining: 60)
  }

  func waitForExit(_ app: NSRunningApplication, remaining: Int) {
    guard remaining > 0 else {
      repairing = nil
      return
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) {
      if app.isTerminated {
        self.repairing = nil
        self.openQuietly()
      } else {
        self.waitForExit(app, remaining: remaining - 1)
      }
    }
  }

  func run() {
    let observer = workspace.notificationCenter.addObserver(
      forName: NSWorkspace.didLaunchApplicationNotification, object: nil, queue: .main
    ) { note in
      guard let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication,
        app.bundleIdentifier == appID
      else { return }
      self.observed = true
      self.inspect(app)
    }
    // Register first so another login item cannot race the initial launch.
    let current = instances
    observed = !current.isEmpty
    if let app = current.first { inspect(app) }
    DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
      if !self.observed { self.openQuietly() }
    }
    withExtendedLifetime(observer) { RunLoop.main.run() }
  }
}

guard CommandLine.arguments.count == 3 else { exit(64) }
let root = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
let session = Session(root)
switch CommandLine.arguments[1] {
case "--status":
  guard let target = Target.load(root) else {
    print("inactive")
    exit(2)
  }
  let apps = session.instances
  if apps.isEmpty {
    print("closed")
  } else if apps.count == 1 {
    print(target.connection(apps[0]).rawValue)
  } else {
    print("multiple")
  }
case "--watch":
  session.run()
default: exit(64)
}
