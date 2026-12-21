// One-shot accessibility bridge for two installed video clients.
// No listening port, microphone, capture, network requests, clipboard, or arbitrary key/point API.
import AppKit
import ApplicationServices
import Darwin
import Foundation

private typealias Object = [String: Any]
private let clients = ["B站": "tv.danmaku.bilianime", "抖音": "com.bytedance.douyin.desktop"]
private func ax(_ e: AXUIElement, _ key: String) -> CFTypeRef? {
  var v: CFTypeRef?
  AXUIElementCopyAttributeValue(e, key as CFString, &v)
  return v
}
private func text(_ e: AXUIElement, _ key: String) -> String { ax(e, key) as? String ?? "" }
private func role(_ e: AXUIElement) -> String { text(e, "AXRole") }
private func children(_ e: AXUIElement) -> [AXUIElement] {
  ax(e, "AXChildren") as? [AXUIElement] ?? []
}
private func bounds(_ e: AXUIElement) -> CGRect {
  var origin = CGPoint.zero
  var size = CGSize.zero
  if let v = ax(e, "AXPosition"), CFGetTypeID(v) == AXValueGetTypeID() {
    AXValueGetValue(v as! AXValue, .cgPoint, &origin)
  }
  if let v = ax(e, "AXSize"), CFGetTypeID(v) == AXValueGetTypeID() {
    AXValueGetValue(v as! AXValue, .cgSize, &size)
  }
  return CGRect(origin: origin, size: size)
}
private func label(_ e: AXUIElement) -> String {
  for key in ["AXTitle", "AXDescription", "AXValue"] {
    let name = text(e, key).trimmingCharacters(in: .whitespacesAndNewlines)
    if !name.isEmpty { return String(name.prefix(260)) }
  }
  return ""
}
private func matches(_ s: String, _ pattern: String) -> Bool {
  s.range(of: pattern, options: .regularExpression) != nil
}
private func duration(_ s: String) -> Bool { matches(s, #"^(?:\d{1,2}:)?\d{1,3}:[0-5]\d$"#) }
private func clean(_ s: String) -> String { s.replacingOccurrences(of: " ", with: "").lowercased() }
private struct Item {
  let node: AXUIElement
  let frame: CGRect
  let kind: String
  let title: String
  let duration: String
}

private final class Viewer {
  let bid: String
  let isB: Bool
  let pid: pid_t
  let app: AXUIElement
  var enabled = false
  var win: AXUIElement?
  var box = CGRect.zero
  var items = [Item]()
  var inPlayer = false
  var seen = 0
  var generation = 0
  var readAt = 0.0
  var clock = [String]()
  var captions = [String]()
  var tabs = [String]()
  var guarded = false
  var used = false
  var fieldWritten = false
  var filtered = false
  var returned = false
  init?(_ bid: String) {
    guard let active = NSWorkspace.shared.frontmostApplication, active.bundleIdentifier == bid
    else { return nil }
    self.bid = bid
    isB = bid == "tv.danmaku.bilianime"
    pid = active.processIdentifier
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app, 0.35)
    if !isB, ax(app, "AXManualAccessibility") as? Bool == false {
      enabled =
        AXUIElementSetAttributeValue(app, "AXManualAccessibility" as CFString, kCFBooleanTrue)
        == .success
    }
  }
  func finish() {
    if enabled {
      _ = AXUIElementSetAttributeValue(app, "AXManualAccessibility" as CFString, kCFBooleanFalse)
    }
  }
  func front() -> Bool {
    guard let fg = NSWorkspace.shared.frontmostApplication else { return false }
    return fg.processIdentifier == pid && fg.bundleIdentifier == bid
  }
  func window() -> AXUIElement? {
    guard front(), let v = ax(app, "AXFocusedWindow"), CFGetTypeID(v) == AXUIElementGetTypeID()
    else { return nil }
    return (v as! AXUIElement)
  }
  func aligned() -> Bool {
    guard let current = window(), let w = win, CFEqual(current, w), bounds(current) == box else {
      return false
    }
    return true
  }
  func relative(_ b: CGRect) -> CGRect { b.offsetBy(dx: -box.minX, dy: -box.minY) }
  func add(
    _ node: AXUIElement, _ frame: CGRect, _ kind: String, _ title: String, _ length: String = ""
  ) {
    items.append(Item(node: node, frame: frame, kind: kind, title: title, duration: length))
  }
  func walk(_ e: AXUIElement, _ depth: Int) {
    if depth > 43 || seen > 3000 || guarded { return }
    seen += 1
    let r = role(e)
    if r == "AXImage" || r == "AXScrollBar" { return }
    let b = bounds(e)
    let p = relative(b)
    if depth > 1 && b.width > 0 && b.height > 0 && (!box.intersects(b) || p.minY > box.height - 1) {
      return
    }
    if r == "AXTextField" || r == "AXTextArea" {
      let holder = text(e, "AXPlaceholderValue")
      if r == "AXTextField" && holder.contains("搜索") && p.minY >= 0 && p.midY < 112 && p.width > 100
      {
        add(e, b, "field", String(text(e, "AXValue").prefix(130)))
      }
      if !isB && holder.contains("弹幕") && p.minY > box.height * 0.7 { inPlayer = true }
      return
    }
    if r == "AXLink" {
      if !isB && p.width > 128 && p.height >= 128 && p.minY >= 92 {
        let title = label(e)
        if let start = title.split(separator: " ").first, duration(String(start)) {
          add(e, b, "card", title, String(start))
        }
      }
      return
    }
    if isB && r == "AXGroup" && depth > 2 && p.minY >= 105 && p.width >= 145
      && p.width <= box.width * 0.68 && p.height > p.width * 0.48 && p.height < p.width * 1.12
    {
      let kids = children(e)
      var length = ""
      var name = ""
      for k in kids where role(k) == "AXStaticText" {
        let z = bounds(k)
        let s = label(k)
        if duration(s) && z.midX > b.midX && z.midY > b.midY { length = s }
        if z.width > b.width * 0.6 && z.midY > b.midY && z.height >= 14 && z.minX - b.minX < 10 {
          name = s
        }
      }
      if !name.isEmpty && !length.isEmpty {
        add(e, b, "card", name, length)
        return
      }
    }
    if ["AXStaticText", "AXButton", "AXGenericElement", "AXHeading"].contains(r) {
      let s = label(e)
      if !s.isEmpty {
        if matches(
          s,
          "^(?:扫码登录|扫描二维码登录|登录后继续|请先登录|安全验证|滑动验证|请完成验证|完成验证|请输入验证码|青少年模式|是否保存登录信息|网络异常|无搜索结果|暂无搜索结果)"
        ) {
          guarded = true
          return
        }
        if p.midY < 175 && ["综合", "视频", "用户", "直播", "筛选", "全部", "相关搜索"].contains(s) {
          tabs.append(s)
        }
        if !isB && r == "AXStaticText" && s == "视频" && p.midY > 48 && p.midY < 107 && p.width < 90 {
          add(e, b, "filter", s)
        }
        if !isB && r == "AXButton" && s == "搜索" && p.midY < 64 && p.width < 150 {
          add(e, b, "submit", s)
        }
        if isB && r == "AXButton" && matches(s, "^BV[A-Za-z0-9]{10}$") { inPlayer = true }
        if isB && s.hasPrefix("进度 ") && p.minX < 40 && p.width > box.width * 0.4 {
          inPlayer = true
          clock.append(s)
        }
        if isB && r == "AXGenericElement" && p.minX < 60 && p.width > box.width * 0.4
          && p.midY > box.height * 0.30 && !s.hasPrefix("进度 ") && captions.isEmpty
        {
          captions.append(s)
        }
        if !isB && duration(s) && p.minX < 166 && p.midY > box.height - 64 && p.height >= 8 {
          clock.append(s)
        }
        if !isB && p.minX < 65 && p.minY > box.height * 0.57 && p.width > 90 && r == "AXStaticText"
          && captions.count < 2
        {
          captions.append(s)
        }
      }
      if r == "AXStaticText" || r == "AXButton" { return }
    }
    for child in children(e) { walk(child, depth + 1) }
  }
  func read() -> Object {
    guard let w = window() else { return ["error": "focus"] }
    let rect = bounds(w)
    if let old = win, !CFEqual(old, w) || rect != box { return ["error": "window"] }
    guard rect.width > 450, rect.height > 300 else { return ["error": "small"] }
    win = w
    box = rect
    seen = 0
    generation += 1
    items = []
    clock = []
    captions = []
    tabs = []
    inPlayer = false
    guarded = false
    walk(w, 0)
    if !aligned() { return ["error": "focus"] }
    if guarded {
      items = []
      return ["error": "dialog"]
    }
    if clock.count >= 2 && !isB { inPlayer = true }
    var rows = [Object]()
    for (i, it) in items.enumerated() {
      let p = relative(it.frame)
      if p.minY < -1 || p.minX < -1 || p.maxX > box.width + 1 { continue }
      rows.append([
        "i": i, "kind": it.kind, "title": it.title, "duration": it.duration, "x": Int(p.minX),
        "y": Int(p.minY), "w": Int(p.width), "h": Int(p.height),
      ])
    }
    readAt = ProcessInfo.processInfo.systemUptime
    return [
      "pid": pid, "g": generation,
      "editing": items.contains(where: { $0.kind == "field" && focused($0) }),
      "win": [Int(rect.minX), Int(rect.minY), Int(rect.width), Int(rect.height)],
      "items": rows, "tabs": tabs, "player": inPlayer, "clock": clock,
      "titles": inPlayer ? Array(captions.prefix(5)) : [],
    ]
  }
  func covers(_ it: Item, _ point: CGPoint) -> Bool {
    let live = bounds(it.node)
    guard box.contains(point), live.contains(point), abs(live.midX - it.frame.midX) < 3,
      abs(live.midY - it.frame.midY) < 3,
      abs(live.width - it.frame.width) < 4, abs(live.height - it.frame.height) < 4
    else { return false }
    var hit: AXUIElement?
    guard
      AXUIElementCopyElementAtPosition(
        AXUIElementCreateSystemWide(), Float(point.x), Float(point.y), &hit) == .success
    else { return false }
    // On iPad for Mac the cover itself hit-tests as its enclosing collection.
    if isB && it.kind == "card", let hit = hit, role(hit) == "AXGroup",
      let parent = ax(it.node, "AXParent"), CFEqual(hit, parent)
    {
      return true
    }
    for _ in 0..<14 {
      guard let node = hit else { break }
      if CFEqual(node, it.node) { return true }
      guard let next = ax(node, "AXParent"), CFGetTypeID(next) == AXUIElementGetTypeID() else {
        break
      }
      hit = (next as! AXUIElement)
    }
    return false
  }
  func click(_ it: Item) -> Bool {
    let p = CGPoint(
      x: it.frame.midX, y: it.frame.minY + it.frame.height * (it.kind == "card" ? 0.36 : 0.5))
    guard aligned(), covers(it, p) else { return false }
    for t in [CGEventType.leftMouseDown, .leftMouseUp] {
      guard
        let event = CGEvent(
          mouseEventSource: nil, mouseType: t, mouseCursorPosition: p, mouseButton: .left)
      else { return false }
      event.setIntegerValueField(.mouseEventClickState, value: 1)
      event.flags = []
      event.post(tap: .cghidEventTap)
      usleep(20000)
    }
    return true
  }
  func key(_ code: CGKeyCode) -> Bool {
    guard front() else { return false }
    for down in [true, false] {
      guard let e = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: down) else {
        return false
      }
      e.flags = []
      e.post(tap: .cghidEventTap)
      usleep(16000)
    }
    return true
  }
  func focused(_ it: Item) -> Bool {
    guard aligned(), let active = ax(app, "AXFocusedUIElement") else { return false }
    return CFEqual(active, it.node)
  }
  func apply(_ data: Object) -> Object {
    guard let op = data["op"] as? String else { return ["error": "op"] }
    if op == "read" { return read() }
    guard !used, let g = data["g"] as? Int, g == generation,
      ProcessInfo.processInfo.systemUptime - readAt < 1.1, aligned(), !guarded
    else { return ["error": "stale"] }
    if op == "return" && inPlayer && !isB && !returned {
      returned = true
      return ["ok": key(53)]
    }
    guard !inPlayer, let index = data["i"] as? Int, items.indices.contains(index) else {
      return ["error": "target"]
    }
    let it = items[index]
    switch op {
    case "query":
      guard !isB, !fieldWritten, it.kind == "field", let q = data["q"] as? String, q.count <= 110,
        !q.isEmpty,
        q.rangeOfCharacter(from: .controlCharacters) == nil
      else { return ["error": "field"] }
      fieldWritten = true
      if !focused(it) && !click(it) { return ["error": "covered"] }
      for _ in 0..<9 {
        if focused(it) { break }
        usleep(24000)
      }
      guard focused(it),
        AXUIElementSetAttributeValue(it.node, "AXValue" as CFString, q as CFString) == .success
      else { return ["error": "editor"] }
      for _ in 0..<12 {
        usleep(26000)
        guard focused(it) else { return ["error": "editor"] }
        if clean(text(it.node, "AXValue")) == clean(q) {
          guard
            let submit = items.first(where: {
              $0.kind == "submit" && abs($0.frame.midY - it.frame.midY) < 8
                && abs($0.frame.minX - it.frame.maxX) < 16
            })
          else { return ["error": "submit"] }
          return ["ok": click(submit)]
        }
      }
      return ["error": "query"]
    case "filter":
      guard !isB, !filtered, it.kind == "filter", tabs.contains("综合"), tabs.contains("筛选"),
        !items.contains(where: { $0.kind == "field" && focused($0) })
      else { return ["error": "tab"] }
      filtered = true
      return ["ok": click(it)]
    case "card":
      guard it.kind == "card", !it.duration.isEmpty,
        !matches(it.title, "广告|推广|付费|试看|会员专享|直播间|立即购买|立即下载|购物车|去下单|赞助|充电专属"),
        let q = data["q"] as? String,
        items.contains(where: {
          $0.kind == "field" && !focused($0) && clean(text($0.node, "AXValue")) == clean(q)
        })
      else { return ["error": "unsafe"] }
      used = true
      return ["ok": click(it)]
    default: return ["error": "op"]
    }
  }
}

enum VideoAccess {
  static func start(_ token: String, _ site: String) {
    guard matches(token, "^[0-9a-f]{32}$"), let bid = clients[site] else { return }
    let path = NSHomeDirectory() + "/Library/Application Support/OpenskyZh/.v-" + token
    var address = sockaddr_un()
    let n = MemoryLayout<sockaddr_un>.size
    guard path.utf8.count < MemoryLayout.size(ofValue: address.sun_path) else { return }
    address.sun_len = UInt8(n)
    address.sun_family = sa_family_t(AF_UNIX)
    _ = withUnsafeMutableBytes(of: &address.sun_path) {
      strcpy($0.baseAddress!.assumingMemoryBound(to: CChar.self), path)
    }
    let fd = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
    guard fd >= 0 else { return }
    defer { Darwin.close(fd) }
    var limit = timeval(tv_sec: 3, tv_usec: 0)
    _ = setsockopt(
      fd, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout.size(ofValue: limit)))
    let ok = withUnsafePointer(to: &address) { p in
      p.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.connect(fd, $0, socklen_t(n)) }
    }
    guard ok == 0 else { return }
    func send(_ obj: Object) {
      if var bytes = try? JSONSerialization.data(withJSONObject: obj) {
        bytes.append(10)
        try? FileHandle(fileDescriptor: fd, closeOnDealloc: false).write(contentsOf: bytes)
      }
    }
    guard AXIsProcessTrusted() else {
      send(["error": "access"])
      return
    }
    guard let client = Viewer(bid) else {
      send(["error": "focus"])
      return
    }
    defer { client.finish() }
    send(["ready": true])
    let start = ProcessInfo.processInfo.systemUptime
    var buf = [UInt8](repeating: 0, count: 2048)
    for _ in 0..<55 {
      if ProcessInfo.processInfo.systemUptime - start > 14 { break }
      var count = 0
      while count < buf.count {
        var byte: UInt8 = 0
        guard Darwin.read(fd, &byte, 1) == 1 else { return }
        if byte == 10 { break }
        buf[count] = byte
        count += 1
      }
      guard let cmd = (try? JSONSerialization.jsonObject(with: Data(buf.prefix(count)))) as? Object
      else { return }
      autoreleasepool { send(client.apply(cmd)) }
    }
  }
}
