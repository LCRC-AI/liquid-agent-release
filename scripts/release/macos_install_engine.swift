// Native macOS installer backend. No development interpreter is used at install time.
// Production builds deliberately have no destination, HOME, uninstall or PATH opt-out flags.
import Foundation
import CryptoKit
import AppKit
import CoreServices
import Darwin

struct InstallFailure: Error, CustomStringConvertible {
    let description: String
    let commandConflicts: [String]?
    init(_ message: String, commandConflicts: [String]? = nil) {
        description = message; self.commandConflicts = commandConflicts
    }
}
let fm = FileManager.default
var logHandle: FileHandle?
var logPath: String?
var applicationInstalled = false
func event(_ type: String, _ fields: [String: Any] = [:]) {
    var row = fields; row["type"] = type
    if let data = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]),
       let line = String(data: data, encoding: .utf8) {
        print(line); fflush(stdout)
        try? logHandle?.write(contentsOf: Data((line + "\n").utf8))
    }
}
func fail(_ message: String) throws -> Never { throw InstallFailure(message) }
func hash(_ url: URL) throws -> String {
    let handle = try FileHandle(forReadingFrom: url); defer { try? handle.close() }
    var digest = SHA256()
    while let data = try handle.read(upToCount: 1024 * 1024), !data.isEmpty { digest.update(data: data) }
    return digest.finalize().map { String(format: "%02x", $0) }.joined()
}
func hashData(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }
func json(_ url: URL) throws -> [String: Any] {
    let state = try metadata(url)
    guard state.st_mode & S_IFMT == S_IFREG, state.st_nlink == 1 else { try fail("Not a regular, singly linked file: \(url.path)") }
    guard state.st_size < 32 * 1024 * 1024,
          let object = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { try fail("Invalid JSON object: \(url.lastPathComponent)") }
    return object
}
func metadata(_ url: URL) throws -> stat {
    var state = stat()
    guard lstat(url.path, &state) == 0 else { try fail("Cannot inspect \(url.path): \(String(cString: strerror(errno)))") }
    return state
}
func exists(_ url: URL) -> Bool { var state = stat(); return lstat(url.path, &state) == 0 }
func identity(_ url: URL) throws -> String {
    let s = try metadata(url); return "\(s.st_dev):\(s.st_ino)"
}
func realPath(_ url: URL) throws -> String {
    guard let pointer = realpath(url.path, nil) else { try fail("Cannot resolve managed path: \(url.path)") }
    defer { free(pointer) }; return String(cString: pointer)
}
func directory(_ url: URL, create: Bool = false, mode: mode_t = 0o700) throws {
    if !exists(url), create {
        guard mkdir(url.path, mode) == 0 else { try fail("Cannot create \(url.path): \(String(cString: strerror(errno)))") }
        guard chmod(url.path, mode) == 0 else { try fail("Cannot preserve managed directory permissions") }
    }
    let state = try metadata(url)
    guard state.st_mode & S_IFMT == S_IFDIR, state.st_uid == getuid() else { try fail("Directory must belong to the current user and cannot be a link: \(url.path)") }
}
func safeAncestors(_ url: URL) throws {
    var current = URL(fileURLWithPath: "/", isDirectory: true)
    for component in url.pathComponents.dropFirst() {
        current.appendPathComponent(component)
        if exists(current) {
            let s = try metadata(current)
            guard s.st_mode & S_IFMT == S_IFDIR else { try fail("Unsafe or linked directory ancestor: \(current.path)") }
        }
    }
}
func relative(_ path: String) throws -> String {
    let parts = path.split(separator: "/", omittingEmptySubsequences: false)
    guard !path.isEmpty, path.utf8.count < 4096, !path.hasPrefix("/"),
          !parts.contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }),
          !path.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }),
          path == path.precomposedStringWithCanonicalMapping else { try fail("Unsafe archive path: \(path)") }
    return path
}
func writeExclusive(_ data: Data, _ url: URL, mode: mode_t = 0o600) throws {
    let fd = open(url.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, mode)
    guard fd >= 0 else { try fail("Cannot create managed file \(url.path): \(String(cString: strerror(errno)))") }
    let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    guard fchmod(fd, mode) == 0 else { try fail("Cannot preserve exact managed-file permissions") }
    try handle.write(contentsOf: data); try handle.synchronize(); try handle.close()
}
func atomicWrite(_ data: Data, _ url: URL, mode: mode_t = 0o600) throws {
    let temporary = url.deletingLastPathComponent().appendingPathComponent(".lcrc-\(UUID().uuidString)")
    try writeExclusive(data, temporary, mode: mode)
    guard rename(temporary.path, url.path) == 0 else {
        try? fm.removeItem(at: temporary); try fail("Cannot atomically replace \(url.path): \(String(cString: strerror(errno)))")
    }
}
func moveManaged(_ source: URL, to destination: URL) throws {
    try safeAncestors(source.deletingLastPathComponent())
    try safeAncestors(destination.deletingLastPathComponent())
    guard try metadata(source).st_dev == metadata(destination.deletingLastPathComponent()).st_dev else { try fail("Managed program moves must stay on the same filesystem; cross-volume copying is prohibited") }
    // renamex_np with RENAME_EXCL is atomic and refuses a destination that appeared
    // concurrently. Foundation moveItem can otherwise fall back to cross-volume copy.
    for attempt in 0..<4 {
        if renamex_np(source.path, destination.path, UInt32(RENAME_EXCL)) == 0 { return }
        let code = errno
        guard [EINTR, EAGAIN, EBUSY, ETXTBSY].contains(code), attempt < 3 else {
            try fail("Cannot atomically move owned program \(source.lastPathComponent): \(String(cString: strerror(code))) (errno \(code))")
        }
        Thread.sleep(forTimeInterval: 0.05 * Double(attempt + 1))
    }
}
func writeJSON(_ object: [String: Any], _ url: URL) throws {
    try atomicWrite(JSONSerialization.data(withJSONObject: object, options: [.sortedKeys, .prettyPrinted]), url)
}
func attribute(_ fd: Int32, _ name: String) throws -> Data? {
    let length = fgetxattr(fd, name, nil, 0, 0, 0)
    if length < 0 && errno == ENOATTR { return nil }
    guard length >= 0, length < 16 * 1024 * 1024 else { try fail("Cannot inspect bounded Finder icon metadata") }
    var data = Data(count: length)
    let read = data.withUnsafeMutableBytes { fgetxattr(fd, name, $0.baseAddress, length, 0, 0) }
    guard read == length else { try fail("Finder icon metadata changed during inspection") }; return data
}
func setAttribute(_ fd: Int32, _ name: String, _ data: Data?) throws {
    if let data {
        let result = data.withUnsafeBytes { fsetxattr(fd, name, $0.baseAddress, data.count, 0, 0) }
        guard result == 0 else { try fail("Cannot preserve Finder icon metadata: \(String(cString: strerror(errno)))") }
    } else if fremovexattr(fd, name, 0) != 0 && errno != ENOATTR { try fail("Cannot restore Finder icon metadata") }
}
func iconRecord(_ url: URL) throws -> [String: Any] {
    let fd = open(url.path, O_RDONLY | O_NOFOLLOW); guard fd >= 0 else { try fail("Branded folder icon is linked or unavailable") }
    defer { close(fd) }; var state = stat(); fstat(fd, &state)
    guard state.st_mode & S_IFMT == S_IFREG, state.st_nlink == 1, state.st_uid == getuid(), state.st_size < 16 * 1024 * 1024 else { try fail("Branded folder icon is foreign, hard-linked or not an ordinary owned file") }
    let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: false)
    let data = try handle.readToEnd() ?? Data(); let fork = try attribute(fd, "com.apple.ResourceFork")
    let info = try attribute(fd, "com.apple.FinderInfo")
    return ["identity": "\(state.st_dev):\(state.st_ino)", "mode": Int(state.st_mode & 0o777), "content_sha256": hashData(data),
        "resource_fork_present": fork != nil, "resource_fork_sha256": hashData(fork ?? Data()),
        "finder_info_present": info != nil, "finder_info_sha256": hashData(info ?? Data())]
}
func validateFolderIcon(_ root: URL, record: [String: Any]?) throws {
    let icon = root.appendingPathComponent("Icon\r")
    if exists(icon) {
        let current = try iconRecord(icon)
        guard let record, NSDictionary(dictionary: current).isEqual(to: record) else { try fail("Unknown or edited Finder folder icon was preserved; installation was not replaced") }
    } else if record != nil { try fail("The owned Finder folder icon disappeared; installation was not replaced") }
}
struct IconChange {
    let root: URL; let rootIdentity: String; let backup: URL; let oldRecord: [String: Any]?
    let newIdentity: String; let newRecord: [String: Any]?; let beforeInfo: Data?; let afterInfo: Data?
}
func restoreIcon(_ change: IconChange) throws {
    guard try identity(change.root) == change.rootIdentity else { try fail("Installation root changed; unsafe icon rollback refused") }
    let icon = change.root.appendingPathComponent("Icon\r")
    if exists(icon) {
        guard try identity(icon) == change.newIdentity else { try fail("Folder icon changed concurrently; it was preserved without unsafe rollback") }
        let current = try iconRecord(icon)
        if let expected = change.newRecord { guard NSDictionary(dictionary: current).isEqual(to: expected) else { try fail("Folder icon was edited; preserved without unsafe rollback") } }
        try moveManaged(icon, to: change.backup.deletingLastPathComponent().appendingPathComponent("failed-icon-\(UUID().uuidString)"))
    }
    if let oldRecord = change.oldRecord {
        guard NSDictionary(dictionary: try iconRecord(change.backup)).isEqual(to: oldRecord) else { try fail("Previous icon backup changed; it was preserved") }
        try moveManaged(change.backup, to: icon)
    }
    let fd = open(change.root.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW); guard fd >= 0 else { try fail("Folder changed during icon rollback") }; defer { close(fd) }
    guard try attribute(fd, "com.apple.FinderInfo") == change.afterInfo else { try fail("Finder folder metadata changed concurrently; it was preserved") }
    try setAttribute(fd, "com.apple.FinderInfo", change.beforeInfo)
}
func applyFolderIcon(_ image: NSImage, root: URL, stage: URL, oldRecord: [String: Any]?) throws -> IconChange {
    // NSWorkspace never receives the installed root: it can otherwise follow a
    // pre-existing Icon\r link. Generate in a nonce-owned private staging folder,
    // then copy through no-follow descriptors and set only the folder icon flag.
    try validateFolderIcon(root, record: oldRecord)
    let template = stage.appendingPathComponent("icon-template-\(UUID().uuidString)")
    try directory(template, create: true); let templateIdentity = try identity(template)
    guard NSWorkspace.shared.setIcon(image, forFile: template.path, options: []), try identity(template) == templateIdentity else { try fail("The branded Finder folder icon could not be generated safely") }
    let inputURL = template.appendingPathComponent("Icon\r"); _ = try iconRecord(inputURL)
    let inputFD = open(inputURL.path, O_RDONLY | O_NOFOLLOW); guard inputFD >= 0 else { try fail("Generated icon became a link") }; defer { close(inputFD) }
    let rootFD = open(root.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW); guard rootFD >= 0 else { try fail("Installation root changed before folder branding") }; defer { close(rootFD) }
    let rootIdentity = try identity(root); let beforeInfo = try attribute(rootFD, "com.apple.FinderInfo")
    var info = beforeInfo ?? Data(repeating: 0, count: 32)
    guard info.count == 32 else { try fail("Unexpected Finder folder metadata; it was preserved") }
    info[8] |= 0x04 // kHasCustomIcon (0x0400), preserving every unrelated Finder flag.
    let icon = root.appendingPathComponent("Icon\r"); let backup = stage.appendingPathComponent("old-folder-icon")
    try validateFolderIcon(root, record: oldRecord)
    if exists(icon) { try moveManaged(icon, to: backup) }
    let outputFD = openat(rootFD, "Icon\r", O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
    if outputFD < 0 {
        if exists(backup) && !exists(icon) { try moveManaged(backup, to: icon) }
        try fail("Cannot create the owned folder icon without replacing a concurrent file")
    }
    defer { close(outputFD) }; var created = stat(); fstat(outputFD, &created)
    let newIdentity = "\(created.st_dev):\(created.st_ino)"; var newRecord: [String: Any]?; var afterInfo = beforeInfo
    do {
        guard fcopyfile(inputFD, outputFD, nil, copyfile_flags_t(COPYFILE_ALL)) == 0 else { try fail("Cannot copy the generated folder icon safely") }
        newRecord = try iconRecord(icon)
        guard newRecord?["identity"] as? String == newIdentity, try identity(root) == rootIdentity else { try fail("Folder icon or root changed concurrently") }
        try setAttribute(rootFD, "com.apple.FinderInfo", info); afterInfo = info
        return IconChange(root: root, rootIdentity: rootIdentity, backup: backup, oldRecord: oldRecord, newIdentity: newIdentity, newRecord: newRecord, beforeInfo: beforeInfo, afterInfo: afterInfo)
    } catch {
        let change = IconChange(root: root, rootIdentity: rootIdentity, backup: backup, oldRecord: oldRecord, newIdentity: newIdentity, newRecord: newRecord, beforeInfo: beforeInfo, afterInfo: afterInfo)
        do { try restoreIcon(change) } catch let restoreError { try fail("Original icon error: \(error). Icon recovery needs review: \(restoreError)") }
        throw error
    }
}
struct Entry {
    let path: String; let type: String; let mode: mode_t; let size: Int64; let sha: String; let target: String
    let raw: [String: Any]
    init(_ row: [String: Any]) throws {
        guard let path = row["path"] as? String, let type = row["type"] as? String,
              let mode = row["mode"] as? Int, mode >= 0, mode <= 0o777 else { try fail("Invalid manifest entry") }
        self.path = try relative(path); self.type = type; self.mode = mode_t(mode)
        self.size = (row["size"] as? NSNumber)?.int64Value ?? 0
        self.sha = row["sha256"] as? String ?? ""; self.target = row["target"] as? String ?? ""
        self.raw = row
        guard ["directory", "file", "symlink"].contains(type), size >= 0 else { try fail("Unsupported manifest file type") }
        guard self.path == "LIQUID-Agent.app" || self.path.hasPrefix("LIQUID-Agent.app/") || self.path == "bin" || self.path == "bin/liquid-agent" else { try fail("Payload writes outside its managed program zone") }
        if type == "file" {
            guard sha.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil else { try fail("File hash is required") }
            let suffix = URL(fileURLWithPath: path).pathExtension.lowercased()
            guard !["py", "pyc", "pyo", "ts", "tsx", "map"].contains(suffix) else { try fail("Development source found in distributable payload") }
        }
    }
}
func entries(_ object: [String: Any]) throws -> [Entry] {
    guard object["schema"] as? Int == 1, object["product"] as? String == "LIQUID-Agent",
          object["platform"] as? String == "macos-arm64", let rows = object["files"] as? [[String: Any]], !rows.isEmpty else { try fail("Wrong payload manifest identity") }
    let result = try rows.map { try Entry($0) }; var folded = Set<String>(); var paths = Set<String>()
    for row in result {
        guard folded.insert(row.path.folding(options: [.caseInsensitive], locale: Locale(identifier: "en_US_POSIX"))).inserted,
              paths.insert(row.path).inserted else { try fail("Duplicate, normalization or case collision in payload") }
    }
    let kinds = Dictionary(uniqueKeysWithValues: result.map { ($0.path, $0.type) })
    guard kinds["LIQUID-Agent.app"] == "directory" else { try fail("Application root is missing") }
    for row in result {
        var parent = (row.path as NSString).deletingLastPathComponent
        while !parent.isEmpty {
            guard kinds[parent] == "directory" else { try fail("File beneath a link or undeclared directory: \(row.path)") }
            parent = (parent as NSString).deletingLastPathComponent
        }
        if row.type == "symlink" { _ = try resolveLink(row.path, row.target, entries: result) }
    }
    return result
}
func resolveLink(_ path: String, _ target: String, entries: [Entry], seen: Set<String> = []) throws -> String {
    guard !target.isEmpty, !target.hasPrefix("/"), !target.contains("\0"), !seen.contains(path) else { try fail("Absolute, empty or cyclic payload link") }
    var parts = path.split(separator: "/").dropLast().map(String.init)
    for component in target.split(separator: "/", omittingEmptySubsequences: false).map(String.init) {
        if component == ".." { guard !parts.isEmpty else { try fail("Link escapes payload") }; parts.removeLast() }
        else if component != "." && !component.isEmpty { parts.append(component) }
    }
    let resolved = parts.joined(separator: "/")
    guard resolved.hasPrefix("LIQUID-Agent.app/"), let found = entries.first(where: { $0.path == resolved }) else { try fail("Link target is outside or missing from the app: \(path)") }
    if found.type == "symlink" { return try resolveLink(found.path, found.target, entries: entries, seen: seen.union([path])) }
    // An ancestor may itself be a declared link; such paths are deliberately not accepted.
    return resolved
}
func verifyTree(_ root: URL, _ rows: [Entry], allowStandaloneBin: Bool = false) throws {
    let expected = Set(rows.map(\.path))
    let options: FileManager.DirectoryEnumerationOptions = []
    guard let enumerator = fm.enumerator(at: root, includingPropertiesForKeys: nil, options: options) else { try fail("Cannot enumerate payload") }
    var found = Set<String>()
    for case let url as URL in enumerator {
        let name = String(url.path.dropFirst(root.path.count + 1))
        if allowStandaloneBin && (name == "bin" || name == "bin/liquid-agent") && !expected.contains(name) { continue }
        guard expected.contains(name) else { try fail("Foreign or changed file in program zone: \(name)") }
        found.insert(name)
    }
    guard expected == found else { try fail("Payload is missing declared files") }
    for row in rows {
        let url = root.appendingPathComponent(row.path); let s = try metadata(url)
        let kind = s.st_mode & S_IFMT
        guard (row.type == "directory" && kind == S_IFDIR) || (row.type == "file" && kind == S_IFREG) || (row.type == "symlink" && kind == S_IFLNK) else { try fail("Payload type changed: \(row.path)") }
        if row.type != "symlink" { guard s.st_mode & 0o777 == row.mode else { try fail("Payload permissions changed: \(row.path)") } }
        if row.type == "file" { guard s.st_nlink == 1, s.st_size == row.size, try hash(url) == row.sha else { try fail("Payload content changed: \(row.path)") } }
        if row.type == "symlink" { guard try fm.destinationOfSymbolicLink(atPath: url.path) == row.target,
                                       try realPath(url).hasPrefix(realPath(root.appendingPathComponent("LIQUID-Agent.app")) + "/") else { try fail("Payload link changed or escaped") } }
    }
}
func exact(_ handle: FileHandle, _ count: Int) throws -> Data {
    var data = Data()
    while data.count < count {
        guard let next = try handle.read(upToCount: count - data.count), !next.isEmpty else { try fail("Truncated archive") }
        data.append(next)
    }
    return data
}
func tarString(_ data: Data, _ start: Int, _ count: Int) throws -> String {
    let selected = data.subdata(in: start..<(start + count)).prefix { $0 != 0 }
    guard let text = String(data: selected, encoding: .utf8) else { try fail("Invalid archive text") }; return text
}
func tarNumber(_ data: Data, _ start: Int, _ count: Int) throws -> Int64 {
    let text = try tarString(data, start, count).trimmingCharacters(in: .whitespacesAndNewlines)
    guard let value = Int64(text.isEmpty ? "0" : text, radix: 8), value >= 0 else { try fail("Unsupported archive number encoding") }; return value
}
func pax(_ data: Data) throws -> [String: String] {
    var result: [String: String] = [:]; var offset = 0
    while offset < data.count {
        guard let space = data[offset...].firstIndex(of: 32),
              let length = Int(String(decoding: data[offset..<space], as: UTF8.self)), length > space - offset + 2,
              offset + length <= data.count, data[offset + length - 1] == 10 else { try fail("Invalid PAX metadata") }
        let body = String(decoding: data[(space + 1)..<(offset + length - 1)], as: UTF8.self)
        guard let equal = body.firstIndex(of: "=") else { try fail("Invalid PAX field") }
        let key = String(body[..<equal]); let value = String(body[body.index(after: equal)...])
        guard !key.contains("sparse"), !key.contains("SCHILY"), !key.contains("xattr"), !key.contains("GNU") else { try fail("Unsupported archive metadata") }
        result[key] = value; offset += length
    }
    return result
}
func archiveParent(_ stage: URL, path: String) throws -> (Int32, String) {
    var fd = open(stage.path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
    guard fd >= 0 else { try fail("Staging root changed or became a link") }
    let components = path.split(separator: "/").map(String.init)
    for component in components.dropLast() {
        let next = openat(fd, component, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        close(fd)
        guard next >= 0 else { try fail("Archive directory changed or became a link") }; fd = next
    }
    return (fd, components.last!)
}
func extract(_ archive: URL, to stage: URL, rows: [Entry]) throws {
    let process = Process(); let pipe = Pipe()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/gzip"); process.arguments = ["-dc", archive.path]
    process.standardOutput = pipe; process.standardError = FileHandle.nullDevice
    try process.run(); defer { if process.isRunning { process.terminate() }; try? pipe.fileHandleForReading.close() }
    let expected = Dictionary(uniqueKeysWithValues: rows.map { ($0.path, $0) }); var seen = Set<String>(); var extended: [String: String] = [:]
    for row in rows.filter({ $0.type == "directory" }).sorted(by: { $0.path.count < $1.path.count }) {
        let (parentFD, name) = try archiveParent(stage, path: row.path); defer { close(parentFD) }
        guard mkdirat(parentFD, name, 0o700) == 0 else { try fail("Cannot create staging directory") }
    }
    var done = false
    while !done {
        let header = try exact(pipe.fileHandleForReading, 512)
        if header.allSatisfy({ $0 == 0 }) { done = true; continue }
        var checksum = 0
        for (index, value) in header.enumerated() { checksum += (148..<156).contains(index) ? 32 : Int(value) }
        guard checksum == (try tarNumber(header, 148, 8)) else { try fail("Invalid tar header checksum") }
        let size = try tarNumber(header, 124, 12); guard size < 16 * 1024 * 1024 * 1024 else { try fail("Archive member is too large") }
        let type = header[156]; let prefix = try tarString(header, 345, 155); let base = try tarString(header, 0, 100)
        if type == 120 {
            guard size < 1024 * 1024 else { try fail("Oversized archive metadata") }
            extended = try pax(exact(pipe.fileHandleForReading, Int(size)))
            if size % 512 != 0 { _ = try exact(pipe.fileHandleForReading, 512 - Int(size % 512)) }
            continue
        }
        let headerPath = prefix.isEmpty ? base : prefix + "/" + base
        var path = extended["path"] ?? headerPath
        if type == 53 && path.hasSuffix("/") { path.removeLast() }
        path = try relative(path)
        guard let row = expected[path], seen.insert(path).inserted else { try fail("Undeclared or duplicate archive member: \(path)") }
        guard extended["size"] == nil || extended["size"] == String(size) else { try fail("Archive size override is not allowed") }
        let link = try extended["linkpath"] ?? tarString(header, 157, 100); extended = [:]
        if type == 0 || type == 48 {
            guard row.type == "file", size == row.size, (try tarNumber(header, 100, 8)) & 0o777 == row.mode else { try fail("Archive/manifest file mismatch") }
            let (parentFD, name) = try archiveParent(stage, path: path); defer { close(parentFD) }
            let fd = openat(parentFD, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
            guard fd >= 0 else { try fail("Cannot write payload file") }
            let output = FileHandle(fileDescriptor: fd, closeOnDealloc: true); var remaining = size; var digest = SHA256()
            while remaining > 0 {
                let block = try exact(pipe.fileHandleForReading, Int(min(remaining, 1024 * 1024)))
                try output.write(contentsOf: block); digest.update(data: block); remaining -= Int64(block.count)
            }
            guard digest.finalize().map({ String(format: "%02x", $0) }).joined() == row.sha else { try fail("Extracted file hash mismatch: \(path)") }
            guard fchmod(fd, row.mode) == 0 else { try fail("Cannot preserve payload permissions") }
            try output.close()
        } else if type == 53 {
            guard row.type == "directory", size == 0, (try tarNumber(header, 100, 8)) & 0o777 == row.mode else { try fail("Archive directory mismatch") }
        } else if type == 50 {
            guard row.type == "symlink", size == 0, link == row.target else { try fail("Archive link mismatch") }
        } else { try fail("Hard links, special files and archive global overrides are prohibited") }
        if size % 512 != 0 { _ = try exact(pipe.fileHandleForReading, 512 - Int(size % 512)) }
    }
    // Read the rest to let gzip finish and reject a second concatenated archive.
    while let rest = try pipe.fileHandleForReading.read(upToCount: 1024 * 1024), !rest.isEmpty {
        guard rest.allSatisfy({ $0 == 0 }) else { try fail("Unexpected content after archive terminator") }
    }
    process.waitUntilExit(); guard process.terminationStatus == 0, seen == Set(expected.keys), extended.isEmpty else { try fail("Archive failed or lacks declared members") }
    for row in rows where row.type == "symlink" {
        let (parentFD, name) = try archiveParent(stage, path: row.path); defer { close(parentFD) }
        guard symlinkat(row.target, parentFD, name) == 0 else { try fail("Cannot create validated internal runtime link") }
    }
    for row in rows where row.type == "directory" {
        let (parentFD, name) = try archiveParent(stage, path: row.path); defer { close(parentFD) }
        let fd = openat(parentFD, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW); defer { if fd >= 0 { close(fd) } }
        guard fd >= 0, fchmod(fd, row.mode) == 0 else { try fail("Cannot preserve directory permissions") }
    }
    try verifyTree(stage, rows)
}
struct CommandResult { let status: Int32; let stdout: String; let stderr: String }
func command(_ executable: URL, _ arguments: [String], env: [String: String]? = nil, temp: URL, timeout: TimeInterval = 180, relay: Bool = false) throws -> CommandResult {
    let name = UUID().uuidString; let out = temp.appendingPathComponent("out-" + name); let err = temp.appendingPathComponent("err-" + name)
    try writeExclusive(Data(), out); try writeExclusive(Data(), err)
    defer { try? fm.removeItem(at: out); try? fm.removeItem(at: err) }
    let stdoutHandle = try FileHandle(forWritingTo: out); let stderrHandle = try FileHandle(forWritingTo: err)
    defer { try? stdoutHandle.close(); try? stderrHandle.close() }
    let p = Process(); p.executableURL = executable; p.arguments = arguments; p.environment = env
    p.standardInput = FileHandle.nullDevice; p.standardOutput = stdoutHandle; p.standardError = stderrHandle
    try p.run(); let deadline = Date().addingTimeInterval(timeout); var offset = 0; var last = Date.distantPast
    while p.isRunning {
        if Date() > deadline {
            p.terminate(); let grace = Date().addingTimeInterval(5)
            while p.isRunning && Date() < grace { Thread.sleep(forTimeInterval: 0.05) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }; p.waitUntilExit()
            try fail("Native operation timed out; partial model downloads remain in Data")
        }
        if relay && Date().timeIntervalSince(last) > 2 {
            let data = (try? Data(contentsOf: out)) ?? Data()
            if data.count > offset {
                let text = String(decoding: data.suffix(data.count - offset), as: UTF8.self)
                for line in text.split(separator: "\n").suffix(10) { event("progress", ["message": String(line.prefix(600))]) }
                offset = data.count
            }; last = Date()
        }
        Thread.sleep(forTimeInterval: 0.05)
    }
    p.waitUntilExit()
    return CommandResult(status: p.terminationStatus, stdout: String(decoding: try Data(contentsOf: out), as: UTF8.self), stderr: String(decoding: try Data(contentsOf: err), as: UTF8.self))
}
func environment(_ root: URL, resource: URL) -> [String: String] {
    var env = ProcessInfo.processInfo.environment
    let data = root.appendingPathComponent("Data"); let temp = root.appendingPathComponent("Temp")
    env["LIQUID_AGENT_RESOURCE_ROOT"] = resource.path; env["LIQUID_AGENT_PACKAGED_ROOT"] = resource.path
    env["LIQUID_AGENT_PACKAGED"] = "1"; env["LIQUID_AGENT_GUI_LAUNCH"] = "0"
    env["LIQUID_AGENT_USER_DATA_DIR"] = data.path; env["LIQUIDBIOPSY_CONFIG_DIR"] = data.path
    env["LIQUID_AGENT_INSTALLED_USER_DATA"] = "1"
    env["TMPDIR"] = temp.path; env["TMP"] = temp.path; env["TEMP"] = temp.path
    env["MPLCONFIGDIR"] = temp.appendingPathComponent("matplotlib").path; env["MPLBACKEND"] = "Agg"
    env["XDG_CACHE_HOME"] = temp.appendingPathComponent("cache").path; env["PYTHONPYCACHEPREFIX"] = temp.appendingPathComponent("pycache").path
    env["JOBLIB_TEMP_FOLDER"] = temp.appendingPathComponent("joblib-cache").path
    return env
}
func persistentStorage(_ data: URL, nonce: String, existing: Bool) throws -> String {
    let marker = data.appendingPathComponent(".liquid-agent-user-data.json")
    let expected: [String: Any] = ["schema_version": 1, "path": data.path]
    if exists(marker) {
        let state = try metadata(marker)
        guard state.st_uid == getuid(), state.st_mode & 0o777 == 0o600 else { try fail("Data marker must remain private and owned by the current user") }
        let value = try json(marker)
        guard NSDictionary(dictionary: value).isEqual(to: expected) else { try fail("Persistent Data ownership marker changed") }
    } else {
        guard !existing else { try fail("Owned Data marker is missing; refusing to adopt existing user files") }
        try writeJSON(expected, marker)
    }
    let nativeMarker = data.appendingPathComponent(".liquid-agent-installation.json")
    if exists(nativeMarker) {
        let state = try metadata(nativeMarker)
        guard state.st_uid == getuid(), state.st_mode & 0o777 == 0o600 else { try fail("Native identity marker must remain private and owned by the current user") }
        let value = try json(nativeMarker)
        guard value["schema_version"] as? Int == 1, let id = value["installation_id"] as? String,
              id.range(of: "^[0-9a-f]{32}$", options: .regularExpression) != nil else { try fail("Persistent native installation identity changed") }
        return id
    }
    guard !existing else { try fail("Persistent native installation identity is missing") }
    let id = nonce.replacingOccurrences(of: "-", with: "").lowercased()
    try writeJSON(["schema_version": 1, "installation_id": id], nativeMarker)
    return id
}
struct PathChange {
    let url: URL; let before: Data; let after: Data; let existed: Bool; let mode: mode_t; let block: Data
}
func quote(_ value: String) -> String { "'" + value.replacingOccurrences(of: "'", with: "'\\''") + "'" }
func legacyShellBlock(bin: String, nonce: String) -> Data {
    Data(("# >>> LIQUID-Agent PATH \(nonce) >>>\nif [ -x \(quote(bin + "/liquid-agent")) ]; then\n  case \":${PATH}:\" in\n    *:\(quote(bin)):*) ;;\n    *) export PATH=\(quote(bin)):\"$PATH\" ;;\n  esac\nfi\n# <<< LIQUID-Agent PATH \(nonce) <<<\n").utf8)
}
func shellBlock(bin: String, nonce: String, confirmed: [[String: Any]]) throws -> Data {
    let name = "_lcrc_path_" + nonce.replacingOccurrences(of: "-", with: "").lowercased()
    let metadata: [String: Any] = ["schema": 1, "bin": bin, "nonce": nonce, "confirmed_command_conflicts": confirmed]
    let encoded = try JSONSerialization.data(withJSONObject: metadata, options: [.sortedKeys]).base64EncodedString()
    let warning = "LIQUID-Agent: an existing command, alias or function was preserved. Use " + bin + "/liquid-agent directly, or review the command conflict in its installer."
    var authorized = ""
    for record in confirmed {
        guard let paths = record["command_paths"] as? [String], let id = record["identity"] as? String,
              let sha = record["sha256"] as? String, let mode = record["mode"] as? Int,
              let uid = record["uid"] as? Int, let size = record["size"] as? Int, let links = record["nlink"] as? Int else { try fail("Incomplete confirmed command record") }
        let signature = id + ":" + String(mode, radix: 8) + ":\(uid):\(size):\(links)"
        for path in paths {
            // Only the fixed OS tools inspect this file. Never execute/source the
            // foreign command, and never replace the user's alias or function.
            authorized += "      \(quote(path)))\n        _lcrc_id=$(/usr/bin/stat -L -f '%d:%i:%p:%u:%z:%l' \"$_lcrc_resolution\" 2>/dev/null)\n        _lcrc_hash=$(/usr/bin/shasum -a 256 < \"$_lcrc_resolution\" 2>/dev/null)\n        _lcrc_hash=${_lcrc_hash%% *}\n        if [ \"$_lcrc_id\" = \(quote(signature)) ] && [ \"$_lcrc_hash\" = \(quote(sha)) ] && [ \"$_lcrc_id\" = \"$(/usr/bin/stat -L -f '%d:%i:%p:%u:%z:%l' \"$_lcrc_resolution\" 2>/dev/null)\" ]; then _lcrc_allowed=1; fi\n        ;;\n"
        }
    }
    let text = """
    # >>> LIQUID-Agent PATH \(nonce) >>>
    # LIQUID-Agent PATH metadata: \(encoded)
    if [ -x \(quote(bin + "/liquid-agent")) ]; then
      if command -v \(name) >/dev/null 2>&1; then
        printf '%s\\n' \(quote(warning)) >&2
      else
        \(name)() {
          local _lcrc_bin=\(quote(bin)) _lcrc_rest="${PATH-}" _lcrc_new='' _lcrc_have=0
          local _lcrc_item _lcrc_more _lcrc_resolution _lcrc_allowed=0 _lcrc_id _lcrc_hash
          if alias liquid-agent >/dev/null 2>&1; then
            printf '%s\\n' \(quote(warning)) >&2
            return 0
          fi
          _lcrc_resolution=$(command -v liquid-agent 2>/dev/null)
          case "$_lcrc_resolution" in
            ''|\(quote(bin + "/liquid-agent"))) _lcrc_allowed=1 ;;
    \(authorized)        *) ;;
          esac
          if [ "$_lcrc_allowed" != 1 ]; then
            printf '%s\\n' \(quote(warning)) >&2
            return 0
          fi
          while :; do
            case "$_lcrc_rest" in
              *:*) _lcrc_item=${_lcrc_rest%%:*}; _lcrc_rest=${_lcrc_rest#*:}; _lcrc_more=1 ;;
              *) _lcrc_item=$_lcrc_rest; _lcrc_more=0 ;;
            esac
            if [ "$_lcrc_item" != "$_lcrc_bin" ]; then
              if [ "$_lcrc_have" = 0 ]; then _lcrc_new=$_lcrc_item; _lcrc_have=1
              else _lcrc_new="$_lcrc_new:$_lcrc_item"; fi
            fi
            [ "$_lcrc_more" = 1 ] || break
          done
          if [ "$_lcrc_have" = 1 ]; then export PATH="$_lcrc_bin:$_lcrc_new"
          else export PATH="$_lcrc_bin"; fi
        }
        \(name)
        unset -f \(name)
      fi
    fi
    # <<< LIQUID-Agent PATH \(nonce) <<<

    """
    return Data(text.utf8)
}
func pathPlan(root: URL, home: URL, shell: String, nonce: String, old: [String: Any]?, confirmed: [[String: Any]]) throws -> [PathChange] {
    try directory(home); try safeAncestors(home)
    let env = ProcessInfo.processInfo.environment
    var targets: [URL]
    if shell == "zsh" {
        let dot = env["ZDOTDIR"].map { URL(fileURLWithPath: $0, isDirectory: true) } ?? home
        guard dot.path.hasPrefix("/"), !dot.pathComponents.contains(".."), !dot.pathComponents.contains(".") else { try fail("ZDOTDIR must be absolute and canonical") }
        try directory(dot); try safeAncestors(dot)
        let startup = home.appendingPathComponent(".zshenv")
        if env["ZDOTDIR"] == nil, exists(startup) {
            let s = try metadata(startup)
            guard s.st_mode & S_IFMT == S_IFREG, s.st_nlink == 1, s.st_uid == getuid() else { try fail("Unsafe .zshenv") }
            let text = String(decoding: try Data(contentsOf: startup), as: UTF8.self)
            if text.range(of: "(?m)^[^#\\n]*\\bZDOTDIR\\b", options: .regularExpression) != nil { try fail(".zshenv configures ZDOTDIR dynamically. Start this installer from the configured shell so its actual ZDOTDIR is inherited; no shell configuration was executed or guessed.") }
        }
        targets = [dot.appendingPathComponent(".zprofile"), dot.appendingPathComponent(".zshrc")]
    } else if shell == "bash" {
        let login = [".bash_profile", ".bash_login", ".profile"].map { home.appendingPathComponent($0) }.first(where: { exists($0) && access($0.path, R_OK) == 0 }) ?? home.appendingPathComponent(".profile")
        targets = [login, home.appendingPathComponent(".bashrc")]
    } else { try fail("Automatic PATH supports zsh and bash only; current shell is \(shell).") }
    let bin = root.appendingPathComponent("bin").path
    let block = try shellBlock(bin: bin, nonce: nonce, confirmed: confirmed); let previous = old?["path_blocks"] as? [[String: Any]] ?? []
    // Do not silently strand the prior user's configuration when changing shell or ZDOTDIR.
    guard previous.allSatisfy({ item in targets.contains(where: { $0.path == item["path"] as? String }) }) else { try fail("The previous installation used another shell configuration; it must be reviewed before changing PATH targets.") }
    return try targets.map { url in
        let existed = exists(url); var mode: mode_t = 0o600; var before = Data()
        if existed {
            let s = try metadata(url)
            guard s.st_mode & S_IFMT == S_IFREG, s.st_nlink == 1, s.st_uid == getuid(), s.st_size < 8 * 1024 * 1024,
                  s.st_mode & 0o200 != 0, access(url.path, W_OK) == 0 else { try fail("Unsafe, read-only or linked shell file: \(url.path)") }
            mode = s.st_mode & 0o777; before = try Data(contentsOf: url)
        }
        var base = before
        if let owned = previous.first(where: { $0["path"] as? String == url.path }),
           let encoded = owned["bytes"] as? String, let oldBlock = Data(base64Encoded: encoded) {
            guard let range = base.range(of: oldBlock), base.range(of: oldBlock, in: range.upperBound..<base.endIndex) == nil else { try fail("The previous owned PATH block was edited or duplicated; preserved without replacement") }
            base.removeSubrange(range)
        }
        if (old == nil || old?["pending"] as? Bool == true), !exists(root.appendingPathComponent("bin/liquid-agent")) {
            // Finder deletion intentionally leaves a harmless conditional PATH block.
            // A later explicit Install can replace only a byte-exact block for this
            // same destination; edited blocks, other roots and duplicates stay intact.
            let text = String(decoding: base, as: UTF8.self)
            let pattern = "(?m)^# >>> LIQUID-Agent PATH ([0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}) >>>\\n"
            let regex = try NSRegularExpression(pattern: pattern)
            let matches = regex.matches(in: text, range: NSRange(text.startIndex..., in: text))
            if matches.count == 1, let capture = Range(matches[0].range(at: 1), in: text) {
                let priorNonce = String(text[capture])
                var candidates = [legacyShellBlock(bin: bin, nonce: priorNonce)]
                // Metadata is inert data used only to reconstruct and byte-match
                // the exact generated block. It never grants replacement consent.
                if let opening = Range(matches[0].range, in: text) {
                    let suffix = text[opening.upperBound...]
                    let line = suffix.prefix(while: { $0 != "\n" })
                    let prefix = "# LIQUID-Agent PATH metadata: "
                    if line.hasPrefix(prefix), let data = Data(base64Encoded: String(line.dropFirst(prefix.count))),
                       let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                       value["schema"] as? Int == 1, value["bin"] as? String == bin, value["nonce"] as? String == priorNonce,
                       let records = value["confirmed_command_conflicts"] as? [[String: Any]],
                       let canonical = try? shellBlock(bin: bin, nonce: priorNonce, confirmed: records) { candidates.append(canonical) }
                }
                for canonical in candidates {
                    if let range = base.range(of: canonical), base.range(of: canonical, in: range.upperBound..<base.endIndex) == nil { base.removeSubrange(range); break }
                }
            }
        }
        let decoded = String(decoding: base, as: UTF8.self)
        guard !decoded.contains("# >>> LIQUID-Agent PATH") else { try fail("Unknown LIQUID-Agent PATH block exists; refusing to overwrite it") }
        var insertion = Data()
        if !base.isEmpty && base.last != 10 { insertion.append(10) }
        insertion.append(block)
        var after = base; after.append(insertion)
        return PathChange(url: url, before: before, after: after, existed: existed, mode: mode, block: insertion)
    }
}
func applyPath(_ change: PathChange) throws {
    try safeAncestors(change.url.deletingLastPathComponent())
    if exists(change.url) {
        let s = try metadata(change.url)
        guard change.existed, s.st_mode & S_IFMT == S_IFREG, s.st_nlink == 1, s.st_uid == getuid(), try Data(contentsOf: change.url) == change.before else { try fail("Shell configuration changed concurrently; refusing to overwrite it") }
    } else { guard !change.existed else { try fail("Shell configuration disappeared concurrently") } }
    try atomicWrite(change.after, change.url, mode: change.mode)
}
func restorePath(_ change: PathChange) throws {
    try safeAncestors(change.url.deletingLastPathComponent())
    let state = try metadata(change.url)
    guard state.st_mode & S_IFMT == S_IFREG, state.st_nlink == 1, state.st_uid == getuid(), state.st_mode & 0o777 == change.mode,
          try Data(contentsOf: change.url) == change.after else { try fail("Shell changed after installation; preserved without unsafe rollback") }
    if change.existed { try atomicWrite(change.before, change.url, mode: change.mode) } else { try fm.removeItem(at: change.url) }
}
func absoluteSpelling(_ path: String) -> Bool {
    path.hasPrefix("/") && path != "/" && !path.split(separator: "/", omittingEmptySubsequences: false).dropFirst().contains(where: { $0.isEmpty || $0 == "." || $0 == ".." }) &&
        !path.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 })
}
func lexicalAbsolute(_ path: String) -> String {
    var parts: [Substring] = []
    let source = path.hasPrefix("/") ? path : fm.currentDirectoryPath + "/" + path
    for part in source.split(separator: "/") {
        if part == "." { continue }; if part == ".." { if !parts.isEmpty { parts.removeLast() }; continue }; parts.append(part)
    }
    return "/" + parts.joined(separator: "/")
}
func discoverCommandConflicts(root: URL, home: URL) throws -> [[String: Any]] {
    var directories = (ProcessInfo.processInfo.environment["PATH"] ?? "").split(separator: ":", omittingEmptySubsequences: false).map { $0.isEmpty ? fm.currentDirectoryPath : String($0) }
    directories += ["miniconda3/bin", "anaconda3/bin", ".local/bin"].map { home.path + "/" + $0 }
    #if !RELEASE_TESTING
    directories += ["/opt/miniconda3/bin", "/opt/anaconda3/bin", "/usr/local/bin", "/opt/homebrew/bin"]
    #endif
    var aliases: [String: Set<String>] = [:]
    let release = root.appendingPathComponent("bin/liquid-agent").path
    for path in directories {
        let named = lexicalAbsolute(path + "/liquid-agent")
        if named == release || access(named, X_OK) != 0 { continue }
        let candidate = URL(fileURLWithPath: named)
        let target = try realPath(candidate)
        if target == release { continue }
        guard absoluteSpelling(target), absoluteSpelling(named) else {
            throw InstallFailure("An existing command has an unsafe path spelling and was preserved: \(named)", commandConflicts: [target])
        }
        let physicalName = try realPath(candidate.deletingLastPathComponent()) + "/liquid-agent"
        aliases[target, default: []].formUnion([named, physicalName])
    }
    return try aliases.keys.sorted().map { target in
        let fd = open(target, O_RDONLY | O_NOFOLLOW); guard fd >= 0 else { throw InstallFailure("Cannot inspect existing command; it was preserved: \(target)", commandConflicts: aliases.keys.sorted()) }
        defer { close(fd) }; var s = stat(); guard fstat(fd, &s) == 0, s.st_mode & S_IFMT == S_IFREG else { throw InstallFailure("Existing command is not an ordinary executable file; it was preserved: \(target)", commandConflicts: aliases.keys.sorted()) }
        let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: false); var digest = SHA256()
        while let data = try handle.read(upToCount: 1024 * 1024), !data.isEmpty { digest.update(data: data) }
        var after = stat(); guard fstat(fd, &after) == 0, after.st_dev == s.st_dev, after.st_ino == s.st_ino,
              after.st_size == s.st_size, after.st_mtimespec.tv_sec == s.st_mtimespec.tv_sec, after.st_mtimespec.tv_nsec == s.st_mtimespec.tv_nsec,
              after.st_mode == s.st_mode, after.st_uid == s.st_uid, after.st_nlink == s.st_nlink else { throw InstallFailure("Existing command changed during inspection; retry confirmation", commandConflicts: aliases.keys.sorted()) }
        let names = aliases[target]!.sorted()
        guard try names.allSatisfy({ try realPath(URL(fileURLWithPath: $0)) == target }), try identity(URL(fileURLWithPath: target)) == "\(s.st_dev):\(s.st_ino)" else { throw InstallFailure("Existing command changed during inspection; retry confirmation", commandConflicts: aliases.keys.sorted()) }
        return ["path": target, "command_paths": names, "identity": "\(s.st_dev):\(s.st_ino)",
            "sha256": digest.finalize().map { String(format: "%02x", $0) }.joined(), "mode": Int(s.st_mode), "uid": Int(s.st_uid), "size": Int(s.st_size), "nlink": Int(s.st_nlink)]
    }
}
func confirmedConflicts(_ discovered: [[String: Any]], option: String?, old: [String: Any]?) throws -> [[String: Any]] {
    let paths = discovered.compactMap { $0["path"] as? String }
    if let option {
        guard let supplied = try? JSONSerialization.jsonObject(with: Data(option.utf8)) as? [String], !supplied.isEmpty,
              supplied.count == Set(supplied).count, supplied.allSatisfy(absoluteSpelling), supplied.sorted() == paths,
              supplied.allSatisfy({ (try? realPath(URL(fileURLWithPath: $0))) == $0 }) else {
            throw InstallFailure("Command confirmation is stale, malformed or does not match every currently discovered command. No existing command was replaced.", commandConflicts: paths)
        }
        return discovered
    }
    let prior = old?["confirmed_command_conflicts"] as? [[String: Any]] ?? []
    if discovered.isEmpty { return [] }
    guard NSArray(array: discovered).isEqual(to: prior) else {
        throw InstallFailure("An existing liquid-agent command would retain priority. Choose explicitly whether to use the release command by default; its original binary remains unchanged. Changed or newly discovered commands require a fresh confirmation.", commandConflicts: paths)
    }
    return discovered
}
func validateOwnedProgram(_ root: URL, old: [String: Any], appName: String = "LIQUID-Agent.app", binName: String = "bin") throws {
    let oldManifest: [String: Any] = ["schema": 1, "product": "LIQUID-Agent", "platform": "macos-arm64", "files": old["files"] ?? []]
    let rows = try entries(oldManifest)
    func mapped(_ path: String) -> String {
        if path == "LIQUID-Agent.app" { return appName }
        if path.hasPrefix("LIQUID-Agent.app/") { return appName + path.dropFirst("LIQUID-Agent.app".count) }
        if path == "bin" { return binName }
        return binName + path.dropFirst("bin".count)
    }
    let appRoot = root.appendingPathComponent(appName)
    guard old["app_identity"] as? String == (try identity(appRoot)) else { try fail("Old app entity changed") }
    for row in rows {
        let url = root.appendingPathComponent(mapped(row.path)); let s = try metadata(url); let kind = s.st_mode & S_IFMT
        guard (row.type == "directory" && kind == S_IFDIR) || (row.type == "file" && kind == S_IFREG) || (row.type == "symlink" && kind == S_IFLNK) else { try fail("Old program file type changed: \(row.path)") }
        if row.type != "symlink" { guard s.st_mode & 0o777 == row.mode else { try fail("Old program permissions changed: \(row.path)") } }
        if row.type == "file" { guard s.st_nlink == 1, s.st_size == row.size, try hash(url) == row.sha else { try fail("Old program content changed: \(row.path)") } }
        if row.type == "symlink" { guard try fm.destinationOfSymbolicLink(atPath: url.path) == row.target, try realPath(url).hasPrefix(realPath(appRoot) + "/") else { try fail("Old program link changed or escaped: \(row.path)") } }
    }
    let paths = Set(rows.filter { $0.path.hasPrefix("LIQUID-Agent.app/") }.map { mapped($0.path) })
    guard let walker = fm.enumerator(at: appRoot, includingPropertiesForKeys: nil) else { try fail("Old app missing") }
    var found = Set<String>()
    for case let url as URL in walker {
        let path = String(url.path.dropFirst(root.path.count + 1))
        guard paths.contains(path) else { try fail("Foreign file inside old app: \(path)") }; found.insert(path)
    }
    guard found == paths else { try fail("Old app files disappeared") }
    let bin = root.appendingPathComponent(binName); try directory(bin)
    if let ownedID = old["bin_identity"] as? String { guard ownedID == (try identity(bin)) else { try fail("Old command-directory entity changed") } }
    let shim = bin.appendingPathComponent("liquid-agent"); let state = try metadata(shim)
    guard state.st_mode & S_IFMT == S_IFREG, state.st_nlink == 1, state.st_mode & 0o777 == 0o755,
          try hash(shim) == old["launcher_sha256"] as? String,
          Set(try fm.contentsOfDirectory(atPath: bin.path)) == ["liquid-agent"] else { try fail("Old command entry changed or contains foreign files") }
}
func rejectActiveProgram(_ root: URL, temp: URL) throws {
    // Supplement launcher locks with native executable detection. Direct native or
    // scientific child invocations need not inherit the launcher's descriptor.
    let listing = try command(URL(fileURLWithPath: "/bin/ps"), ["-axo", "pid=,command="], temp: temp, timeout: 10)
    guard listing.status == 0 else { try fail("Cannot verify that the existing installed program is stopped") }
    for line in listing.stdout.split(separator: "\n") {
        let parts = line.trimmingCharacters(in: .whitespaces).split(maxSplits: 1, whereSeparator: { $0 == " " || $0 == "\t" })
        guard parts.count == 2, let pid = Int32(parts[0]), pid != getpid() else { continue }
        if parts[1].hasPrefix(root.path + "/") { try fail("An installed LIQUID-Agent native/tool process is active (PID \(pid)); it was not terminated or replaced") }
    }
}
func modelIDs(_ config: [String: Any]) throws -> [String: String] {
    guard let rows = config["models"] as? [[String: Any]], rows.count == 11 else { try fail("Installer must contain all eleven reviewed local models") }
    var result: [String: String] = [:]; var identities = Set<String>()
    for row in rows {
        guard let tag = row["tag"] as? String, !tag.isEmpty,
              let identifier = row["id"] as? String,
              identifier.range(of: "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", options: .regularExpression) != nil,
              result[tag] == nil, identities.insert(identifier).inserted else { try fail("Installer contains invalid or duplicate reviewed model identities") }
        result[tag] = identifier
    }
    return result
}
func finalDownloadResult(_ output: String) throws -> [String: Any] {
    guard let line = output.split(whereSeparator: { $0.isNewline }).last,
          let data = String(line).data(using: .utf8),
          let result = try JSONSerialization.jsonObject(with: data) as? [String: Any],
          result["type"] as? String == "result", result["operation"] as? String == "download_only",
          result["inference_started"] as? Bool == false else { try fail("Native file-download manager returned an invalid completion result") }
    return result
}
func profileIDs(_ listed: [String: Any]) throws -> Set<String> {
    guard let profiles = listed["profiles"] as? [[String: Any]] else { try fail("Native model manager returned invalid profiles") }
    let ids = profiles.compactMap { $0["id"] as? String }
    guard ids.count == profiles.count, Set(ids).count == ids.count, !ids.contains("") else { try fail("Native model manager returned invalid or duplicate profile identities") }
    return Set(ids)
}
func modelSetup(_ selected: [String], root: URL, native: URL, config: [String: Any]) throws {
    if selected.isEmpty { event("progress", ["message": "No optional local models selected; installation stayed offline."]); return }
    let identities = try modelIDs(config); let allowed = Set(identities.keys)
    guard !allowed.isEmpty, Set(selected).count == selected.count, Set(selected).isSubset(of: allowed) else { try fail("An unreviewed or duplicate model was selected") }
    let temp = root.appendingPathComponent("Temp"); let resource = root.appendingPathComponent("LIQUID-Agent.app/Contents/Resources/liquid-agent")
    let env = environment(root, resource: resource)
    // This is the Web manager's shared file store. The old setup command has
    // inference admission semantics and must not gate an installer's preload.
    let store = root.appendingPathComponent("Data/models")
    if exists(store) {
        try directory(store)
        guard try metadata(store).st_mode & 0o777 == 0o700 else { try fail("Local model store must retain private permissions") }
    }
    var args = ["local-models", "download", "--models-dir", store.path]
    for model in selected { args += ["--model", model] }
    event("progress", ["message": "Checking native model-download platform and total disk requirements; inference memory is checked only when selecting a model…"])
    let planning = try command(native, args + ["--dry-run"], env: env, temp: temp)
    guard planning.status == 0, let plan = try JSONSerialization.jsonObject(with: Data(planning.stdout.utf8)) as? [String: Any],
          plan["operation"] as? String == "download_only", plan["inference_started"] as? Bool == false,
          plan["memory_admission_performed"] as? Bool == false,
          let rows = plan["models"] as? [[String: Any]], rows.count == selected.count,
          rows.allSatisfy({ row in row["eligible"] as? Bool == true && row["already_registered"] is Bool && (row["model"] as? String).map { row["id"] as? String == identities[$0] } == true }), Set(rows.compactMap { $0["model"] as? String }) == Set(selected) else { try fail("One or more selected models failed the native platform/disk download plan; no downloads were started.") }
    // The plan reads only raw profile IDs. The generic list command may decrypt
    // or migrate private credentials and must not be used for this preflight.
    let missing = rows.filter { $0["already_registered"] as? Bool == false }.compactMap { $0["model"] as? String }
    if missing.isEmpty { event("progress", ["message": "All selected models are already registered; no download was started."]); return }
    event("progress", ["message": "Downloading the selected missing models with the bundled native model manager…"])
    let downloaded = try command(native, args + ["--yes"], env: env, temp: temp, timeout: 7200, relay: true)
    guard downloaded.status == 0 else { try fail("Optional model download did not finish. Existing models and partial downloads were retained in Data. " + String(downloaded.stderr.prefix(1000))) }
    let completion = try finalDownloadResult(downloaded.stdout)
    guard let installed = completion["installed"] as? [[String: Any]], installed.count == missing.count,
          Set(installed.compactMap { $0["model"] as? String }) == Set(missing),
          installed.allSatisfy({ row in (row["model"] as? String).map { row["id"] as? String == identities[$0] } == true }),
          let registered = completion["already_registered"] as? [[String: Any]], registered.count == selected.count - missing.count,
          registered.allSatisfy({ row in (row["model"] as? String).map { row["id"] as? String == identities[$0] } == true }),
          Set(registered.compactMap { $0["model"] as? String }) == Set(selected).subtracting(missing),
          (completion["failed"] as? [Any])?.isEmpty == true, completion["skipped"] as? Int == registered.count else { try fail("Native model completion report did not confirm every selected model") }
    let after = try command(native, args + ["--dry-run"], env: env, temp: temp)
    guard after.status == 0, let final = try JSONSerialization.jsonObject(with: Data(after.stdout.utf8)) as? [String: Any],
          let finalRows = final["models"] as? [[String: Any]], finalRows.count == selected.count,
          finalRows.allSatisfy({ row in row["already_registered"] as? Bool == true && (row["model"] as? String).map { row["id"] as? String == identities[$0] } == true }),
          Set(finalRows.compactMap { $0["model"] as? String }) == Set(selected) else { try fail("Model manager finished but the selected model identities were not registered") }
}
func install(arguments: [String]) throws {
    guard arguments.first == "install" else { try fail("Only install is supported. Quit LIQUID-Agent and delete /Applications/LIQUID-Agent in Finder to remove it.") }
    var options: [String: String] = [:]; var selected: [String] = []; var index = 1
    while index < arguments.count {
        let flag = arguments[index]
        guard index + 1 < arguments.count else { try fail("Missing argument for \(flag)") }
        if flag == "--model" { selected.append(arguments[index + 1]) }
        else {
            var permitted = ["--payload", "--manifest", "--config", "--confirmed-command-conflicts"]
            #if RELEASE_TESTING
            permitted += ["--test-root", "--test-home", "--test-shell", "--test-fault"]
            #endif
            guard permitted.contains(flag), options[flag] == nil else { try fail("Unsupported or duplicate option \(flag)") }
            options[flag] = arguments[index + 1]
        }; index += 2
    }
    guard let payloadPath = options["--payload"], let manifestPath = options["--manifest"], let configPath = options["--config"] else { try fail("--payload, --manifest and --config are required") }
    var root = URL(fileURLWithPath: "/Applications/LIQUID-Agent", isDirectory: true)
    var home = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true)
    let passwd = getpwuid(getuid()); var shell = passwd.flatMap { $0.pointee.pw_shell }.map { URL(fileURLWithPath: String(cString: $0)).lastPathComponent } ?? ""
    #if RELEASE_TESTING
    if let path = options["--test-root"] { root = URL(fileURLWithPath: path, isDirectory: true) }
    if let path = options["--test-home"] { home = URL(fileURLWithPath: path, isDirectory: true) }
    shell = options["--test-shell"] ?? shell
    #endif
    guard root.path.hasPrefix("/"), !root.pathComponents.contains(".."), !root.pathComponents.contains("."), root.lastPathComponent == "LIQUID-Agent", root.pathComponents.count >= 3 else { try fail("Unsafe installation root") }
    #if !RELEASE_TESTING
    guard root.path == "/Applications/LIQUID-Agent", getuid() != 0 else { try fail("Run the graphical installer as your normal account; no root/sudo installation is supported") }
    #endif
    try safeAncestors(root.deletingLastPathComponent())
    guard access(root.deletingLastPathComponent().path, W_OK) == 0 else { try fail("Your account cannot write to /Applications. Use the macOS standard account/administrator permissions for that folder; this installer does not run sudo or weaken security settings.") }
    event("progress", ["message": "Verifying the embedded archive, complete manifest and CPU/macOS compatibility…"])
    let configURL = URL(fileURLWithPath: configPath); let config = try json(configURL)
    guard config["platform"] as? String == "macos-arm64", let version = config["version"] as? String,
          let archiveHash = config["archive_sha256"] as? String, let manifestHash = config["manifest_sha256"] as? String,
          let launcherHash = config["launcher_sha256"] as? String, let nativeHash = config["native_sha256"] as? String else { try fail("Installer configuration identity is incomplete") }
    let allowedModels = Set(try modelIDs(config).keys)
    guard Set(selected).count == selected.count, Set(selected).isSubset(of: allowedModels) else { try fail("An unreviewed or duplicate model was selected") }
    #if !RELEASE_TESTING
    var machine = utsname(); uname(&machine)
    let cpu = withUnsafePointer(to: &machine.machine) { $0.withMemoryRebound(to: CChar.self, capacity: 256) { String(cString: $0) } }
    guard cpu == "arm64" else { try fail("This installer requires an Apple Silicon Mac (arm64), not Intel or Rosetta.") }
    #endif
    let minimum = (config["minimum_macos"] as? String ?? "15.0").split(separator: ".").compactMap { Int($0) }
    let actual = ProcessInfo.processInfo.operatingSystemVersion
    let actualParts = [actual.majorVersion, actual.minorVersion, actual.patchVersion]
    for n in 0..<min(minimum.count, 3) {
        if actualParts[n] > minimum[n] { break }
        if actualParts[n] < minimum[n] { try fail("This package requires macOS \(config["minimum_macos"] ?? "15.0") or newer.") }
    }
    let archive = URL(fileURLWithPath: payloadPath); let manifestURL = URL(fileURLWithPath: manifestPath)
    let archiveState = try metadata(archive)
    guard archiveState.st_mode & S_IFMT == S_IFREG, archiveState.st_nlink == 1,
          try hash(archive) == archiveHash, try hash(manifestURL) == manifestHash else { try fail("Embedded installation archive or manifest has changed") }
    let manifest = try json(manifestURL); let rows = try entries(manifest)
    let launcherRelative = try relative(config["launcher_path"] as? String ?? "launcher")
    let suppliedLauncher = configURL.deletingLastPathComponent().appendingPathComponent(launcherRelative)
    let suppliedState = try metadata(suppliedLauncher)
    guard suppliedState.st_mode & S_IFMT == S_IFREG, suppliedState.st_nlink == 1, try hash(suppliedLauncher) == launcherHash else { try fail("Native command launcher has changed") }
    let nativeRelative = try relative(config["native_binary"] as? String ?? "LIQUID-Agent.app/Contents/Resources/liquid-agent/native/liquid-agent")
    let resourceRelative = try relative(config["resource_dir"] as? String ?? "LIQUID-Agent.app/Contents/Resources/liquid-agent")
    guard nativeRelative.hasPrefix("LIQUID-Agent.app/"), resourceRelative.hasPrefix("LIQUID-Agent.app/") else { try fail("Native runtime is outside the managed app") }
    let receiptURL = root.appendingPathComponent(".liquid-agent-installation.json")
    let wasExisting = exists(root); var old: [String: Any]?
    if wasExisting {
        try directory(root)
        guard exists(receiptURL) else { try fail("An unknown or legacy installation already occupies \(root.path). Its data was preserved. Use its matching installer/manual migration instructions before this new layout.") }
        let receiptState = try metadata(receiptURL)
        guard receiptState.st_uid == getuid(), receiptState.st_mode & 0o777 == 0o600 else { try fail("Installation receipt is not private or belongs to another user") }
        old = try json(receiptURL)
        guard old?["product"] as? String == "LIQUID-Agent", old?["platform"] as? String == "macos-arm64", old?["root"] as? String == root.path,
              old?["root_identity"] as? String == (try identity(root)), (old?["nonce"] as? String)?.count == 36 else { try fail("Old installation ownership or root identity does not match") }
    }
    // A Finder-launched GUI has a deliberately minimal PATH. Inspect inherited
    // and known user/developer installation locations without executing profiles
    // or the foreign programs. Never leave a partial new root on a conflict.
    let commandSnapshot = try discoverCommandConflicts(root: root, home: home)
    let confirmed = try confirmedConflicts(commandSnapshot, option: options["--confirmed-command-conflicts"], old: old)
    let nonce = old?["nonce"] as? String ?? UUID().uuidString
    let changes = try pathPlan(root: root, home: home, shell: shell, nonce: nonce, old: old, confirmed: confirmed)
    if !wasExisting { try directory(root, create: true) }
    let data = root.appendingPathComponent("Data"); let temp = root.appendingPathComponent("Temp")
    try directory(data, create: !wasExisting); try directory(temp, create: !wasExisting)
    for storage in [root, data, temp] { guard try metadata(storage).st_mode & 0o777 == 0o700 else { try fail("Installed container, Data and Temp must retain private 0700 permissions: \(storage.path)") } }
    if let old {
        guard old["data_identity"] as? String == (try identity(data)), old["temp_identity"] as? String == (try identity(temp)) else { try fail("Persistent Data/Temp identity changed; installation was not replaced") }
    }
    let rootID = try identity(root); let dataID = try identity(data); let tempID = try identity(temp)
    guard try metadata(temp).st_dev == metadata(root).st_dev else { try fail("The installation Temp must remain on the same filesystem as its program container") }
    // A single retained lock inode coordinates install and every product launcher.
    let lockURL = temp.appendingPathComponent(".liquid-agent-program.lock")
    let hadLock = exists(lockURL)
    guard !wasExisting || hadLock else { try fail("Existing installation lock disappeared; replacement was refused") }
    let lockFD = open(lockURL.path, O_RDWR | (hadLock ? 0 : O_CREAT | O_EXCL) | O_NOFOLLOW, 0o600)
    guard lockFD >= 0 else { try fail("Cannot obtain program transaction lock") }; defer { flock(lockFD, LOCK_UN); close(lockFD) }
    if !hadLock { guard fchmod(lockFD, 0o600) == 0 else { try fail("Cannot secure installation lock") } }
    var lockState = stat(); fstat(lockFD, &lockState)
    let lockID = "\(lockState.st_dev):\(lockState.st_ino)"
    guard lockState.st_mode & S_IFMT == S_IFREG, lockState.st_nlink == 1, lockState.st_uid == getuid(), lockState.st_mode & 0o777 == 0o600,
          old == nil || old?["lock_identity"] as? String == lockID,
          flock(lockFD, LOCK_EX | LOCK_NB) == 0 else { try fail("LIQUID-Agent is running or another installation is active, or its lock changed. Quit its Web/CLI/local-model service first.") }
    let logURL = temp.appendingPathComponent("install-\(UUID().uuidString).log")
    try writeExclusive(Data(), logURL); logHandle = try FileHandle(forWritingTo: logURL); logPath = logURL.path
    event("log", ["path": logURL.path])
    defer { try? logHandle?.close(); logHandle = nil }
    try rejectActiveProgram(root, temp: temp)
    if let old, old["pending"] as? Bool != true {
        let allowed = Set(["Data", "Temp", "LIQUID-Agent.app", "bin", ".liquid-agent-installation.json", "Icon\r", ".DS_Store"])
        guard Set(try fm.contentsOfDirectory(atPath: root.path)).isSubset(of: allowed) else { try fail("Foreign installation-container files were preserved; replacement was refused") }
        try validateOwnedProgram(root, old: old)
    }
    let nativeID = try persistentStorage(data, nonce: nonce, existing: wasExisting)
    if let old, old["native_installation_id"] as? String != nativeID { try fail("Persistent native installation ID does not match the installation receipt") }
    if old?["pending"] as? Bool == true {
        guard Set(try fm.contentsOfDirectory(atPath: root.path)).isSubset(of: ["Data", "Temp", ".liquid-agent-installation.json"]),
              !exists(root.appendingPathComponent("LIQUID-Agent.app")), !exists(root.appendingPathComponent("bin")) else { try fail("Incomplete installation contains unknown program files; preserved for review") }
    }
    if !wasExisting {
        // Failed first installs remain a recognized owned container, never an unknown folder
        // that could later be adopted by name. User files and diagnostic logs are retained.
        try writeJSON(["schema": 1, "product": "LIQUID-Agent", "platform": "macos-arm64", "root": root.path,
            "root_identity": rootID, "data_identity": dataID, "temp_identity": tempID, "nonce": nonce,
            "native_installation_id": nativeID, "lock_identity": lockID, "pending": true, "path_blocks": [],
            "confirmed_command_conflicts": confirmed], receiptURL)
    }
    let receiptSnapshot = try Data(contentsOf: receiptURL)
    let oldIconRecord = old?["folder_icon_record"] as? [String: Any]
    try validateFolderIcon(root, record: oldIconRecord)
    for key in ["matplotlib", "cache", "pycache", "joblib-cache"] {
        let cache = temp.appendingPathComponent(key); try directory(cache, create: true)
        guard try metadata(cache).st_mode & 0o777 == 0o700 else { try fail("Managed cache directory must retain private 0700 permissions") }
    }
    var volume = statfs(); guard statfs(root.path, &volume) == 0 else { try fail("Cannot inspect installation disk") }
    guard volume.f_flags & UInt32(MNT_RDONLY | MNT_NOEXEC) == 0 else { try fail("Installation filesystem is read-only or does not permit executable programs") }
    let expanded = rows.filter { $0.type == "file" }.reduce(Int64(0)) { $0 + $1.size }
    guard UInt64(volume.f_bavail) * UInt64(volume.f_bsize) > UInt64(expanded) + 512 * 1024 * 1024 else { try fail("Not enough free space for transactional installation") }
    let stage = temp.appendingPathComponent("stage-\(UUID().uuidString)"); try directory(stage, create: true)
    let stageID = try identity(stage); var keepStage = false
    defer { if !keepStage, (try? identity(stage)) == stageID { try? fm.removeItem(at: stage) } }
    event("progress", ["message": "Extracting and checking the complete signed runtime…"])
    try extract(archive, to: stage, rows: rows)
    let app = stage.appendingPathComponent("LIQUID-Agent.app")
    let appLauncher = app.appendingPathComponent("Contents/MacOS/liquid-agent")
    guard try hash(appLauncher) == launcherHash, try hash(stage.appendingPathComponent(nativeRelative)) == nativeHash else { try fail("Native identity or app entry does not match this installer") }
    if !exists(stage.appendingPathComponent("bin")) { try directory(stage.appendingPathComponent("bin"), create: true, mode: 0o755) }
    if !exists(stage.appendingPathComponent("bin/liquid-agent")) { try writeExclusive(Data(contentsOf: suppliedLauncher), stage.appendingPathComponent("bin/liquid-agent"), mode: 0o755) }
    guard try hash(stage.appendingPathComponent("bin/liquid-agent")) == launcherHash else { try fail("Standalone command entry mismatch") }
    #if !RELEASE_TESTING
    event("progress", ["message": "Checking macOS code signatures and compiled self-check…"])
    let signing = try command(URL(fileURLWithPath: "/usr/bin/codesign"), ["--verify", "--deep", "--strict", app.path], temp: temp)
    guard signing.status == 0 else { try fail("Runtime code signature validation failed: " + String(signing.stderr.prefix(1000))) }
    #endif
    let check = try command(stage.appendingPathComponent(nativeRelative), ["--self-check"], env: environment(root, resource: stage.appendingPathComponent(resourceRelative)), temp: temp)
    guard check.status == 0, let checked = try JSONSerialization.jsonObject(with: Data(check.stdout.utf8)) as? [String: Any], checked["status"] as? String == "ok", checked["packaged"] as? Bool == true else { try fail("Compiled runtime self-check failed: " + String(check.stderr.prefix(1000))) }
    guard try identity(root) == rootID, try identity(data) == dataID, try identity(temp) == tempID, try identity(lockURL) == lockID else { try fail("Installation entities changed during staging") }
    guard try Data(contentsOf: receiptURL) == receiptSnapshot else { try fail("Installation receipt changed during staging; old program was preserved") }
    if let old, old["pending"] as? Bool != true { try validateOwnedProgram(root, old: old) }
    try rejectActiveProgram(root, temp: temp)
    try validateFolderIcon(root, record: oldIconRecord)
    let currentCommands = try discoverCommandConflicts(root: root, home: home)
    guard NSArray(array: currentCommands).isEqual(to: commandSnapshot) else {
        throw InstallFailure("Existing command identities changed while staging. The old program and shell configuration were preserved; review the conflict again.", commandConflicts: currentCommands.compactMap { $0["path"] as? String })
    }
    #if RELEASE_TESTING
    if options["--test-fault"] == "before-promote" { try fail("Injected before-promote failure") }
    #endif
    let appTarget = root.appendingPathComponent("LIQUID-Agent.app"); let binTarget = root.appendingPathComponent("bin")
    let appBackup = stage.appendingPathComponent("old-app"); let binBackup = stage.appendingPathComponent("old-bin")
    let previousReceipt = try Data(contentsOf: receiptURL)
    var promotedApp = false; var promotedBin = false; var backedApp = false; var backedBin = false; var modifiedPath: [PathChange] = []; var iconChange: IconChange?
    event("progress", ["message": "Replacing only the owned program; preserving Data, models and Temp…"])
    do {
        if exists(appTarget) { try moveManaged(appTarget, to: appBackup); backedApp = true }
        if exists(binTarget) { try moveManaged(binTarget, to: binBackup); backedBin = true }
        try moveManaged(app, to: appTarget); promotedApp = true
        try moveManaged(stage.appendingPathComponent("bin"), to: binTarget); promotedBin = true
        #if RELEASE_TESTING
        if options["--test-fault"] == "after-promote" { try fail("Injected after-promote failure") }
        #endif
        event("progress", ["message": "Configuring the current user's shell PATH without replacing other settings…"])
        for change in changes { try applyPath(change); modifiedPath.append(change) }
        #if RELEASE_TESTING
        if options["--test-fault"] == "after-path" { try fail("Injected after-path failure") }
        #endif
        var receipt: [String: Any] = ["schema": 1, "product": "LIQUID-Agent", "platform": "macos-arm64", "version": version,
            "build_id": config["build_id"] ?? "", "nonce": nonce, "native_installation_id": nativeID, "root": root.path, "root_identity": rootID,
            "data_identity": dataID, "temp_identity": tempID, "app_identity": try identity(appTarget), "bin_identity": try identity(binTarget), "lock_identity": lockID,
            "launcher_sha256": launcherHash, "native_sha256": nativeHash, "manifest_sha256": manifestHash,
            "archive_sha256": archiveHash, "files": rows.map(\.raw), "resource_dir": resourceRelative, "native_binary": nativeRelative,
            "confirmed_command_conflicts": confirmed,
            "path_blocks": changes.map { ["path": $0.url.path, "bytes": $0.block.base64EncodedString(), "original_sha256": hashData($0.before)] },
            "installed_at": ISO8601DateFormatter().string(from: Date())]
        receipt["app_name"] = "LIQUID-Agent.app"
        if let logoRelative = config["logo_path"] as? String, let logoHash = config["logo_sha256"] as? String {
            let logo = configURL.deletingLastPathComponent().appendingPathComponent(try relative(logoRelative))
            guard try hash(logo) == logoHash, let image = NSImage(contentsOf: logo) else { try fail("The original branded Finder folder icon resource changed") }
            iconChange = try applyFolderIcon(image, root: root, stage: stage, oldRecord: oldIconRecord)
            receipt["folder_icon_record"] = iconChange?.newRecord
        } else if let oldIconRecord { receipt["folder_icon_record"] = oldIconRecord }
        try writeJSON(receipt, receiptURL)
        #if !RELEASE_TESTING
        let registered = LSRegisterURL(appTarget as CFURL, true)
        guard registered == noErr else { try fail("macOS application registration failed (\(registered))") }
        #endif
        applicationInstalled = true
        if let old, old["pending"] as? Bool != true {
            // A changed backup is no longer disposable; do not erase owner edits that
            // happened after the pre-promotion validation.
            do { try validateOwnedProgram(stage, old: old, appName: "old-app", binName: "old-bin") }
            catch { keepStage = true; event("progress", ["message": "The previous backup changed after promotion and was preserved for review at \(stage.path): \(error)"]) }
        }
        if let oldIconRecord, let iconChange, exists(iconChange.backup) {
            do {
                guard NSDictionary(dictionary: try iconRecord(iconChange.backup)).isEqual(to: oldIconRecord) else { try fail("Owned folder icon backup changed") }
            } catch { keepStage = true; event("progress", ["message": "The previous icon backup changed and was preserved for review at \(stage.path): \(error)"]) }
        }
    } catch {
        event("progress", ["message": "Installation failed; restoring the previous owned program and PATH…"])
        var restoreErrors: [String] = []
        if let iconChange { do { try restoreIcon(iconChange) } catch { restoreErrors.append(String(describing: error)) } }
        for change in modifiedPath.reversed() { do { try restorePath(change) } catch { restoreErrors.append(String(describing: error)) } }
        do {
            guard try identity(root) == rootID, try identity(data) == dataID, try identity(temp) == tempID else { try fail("Entity changed; unsafe rollback refused") }
            if promotedApp { try moveManaged(appTarget, to: stage.appendingPathComponent("failed-app")) }
            if promotedBin { try moveManaged(binTarget, to: stage.appendingPathComponent("failed-bin")) }
            if backedApp { try moveManaged(appBackup, to: appTarget) }
            if backedBin { try moveManaged(binBackup, to: binTarget) }
            try atomicWrite(previousReceipt, receiptURL)
        } catch { restoreErrors.append(String(describing: error)) }
        if !restoreErrors.isEmpty { keepStage = true; try fail("Original error: \(error). Rollback needs review; diagnostic stage preserved at \(stage.path). \(restoreErrors.joined(separator: "; "))") }
        throw error
    }
    do {
        try modelSetup(selected, root: root, native: root.appendingPathComponent(nativeRelative), config: config)
        event("result", ["status": "success", "application_installed": true, "message": "LIQUID-Agent installed in /Applications. Open a new terminal and run liquid-agent or liquid-agent cli. To remove it, quit it and delete /Applications/LIQUID-Agent in Finder; that also deletes its Data, Temp and local models.", "log_path": logURL.path, "installation_root": root.path, "nonce": nonce])
    } catch {
        event("result", ["status": "partial", "application_installed": true, "message": "Application installed; optional local model setup did not finish. \(error)", "log_path": logURL.path, "installation_root": root.path, "nonce": nonce])
    }
}
let args = Array(CommandLine.arguments.dropFirst())
if args == ["--help"] || args.isEmpty {
    print("LIQUID-Agent native macOS installation engine\ninstall --payload ARCHIVE --manifest MANIFEST --config CONFIG [--model TAG]… [--confirmed-command-conflicts EXACT_JSON_PATH_ARRAY]\nFixed destination: /Applications/LIQUID-Agent. No uninstall or directory-selection mode.")
} else if args == ["--describe"] {
    event("description", ["product": "LIQUID-Agent", "platform": "macos-arm64", "installation_root": "/Applications/LIQUID-Agent", "operations": ["install"], "uninstall": "Quit and delete the installed folder in Finder"])
} else {
    do { try install(arguments: args) }
    catch {
        var result: [String: Any] = ["status": "failure", "application_installed": applicationInstalled, "message": String(describing: error)]
        if let failure = error as? InstallFailure, let conflicts = failure.commandConflicts {
            result["code"] = "command_conflict"; result["command_conflicts"] = conflicts
        }
        if let logPath { result["log_path"] = logPath }
        event("result", result); exit(1)
    }
}
