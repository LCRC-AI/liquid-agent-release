// Native console/app entry for the macOS installation container.
// CLI modes use execv (same cwd, streams, argv and exit status); bare entry supervises Web.
import Foundation
import CryptoKit
import Darwin

struct LaunchFailure: Error, CustomStringConvertible { let description: String; init(_ text: String) { description = text } }
let fm = FileManager.default
func fail(_ text: String) throws -> Never { throw LaunchFailure(text) }
func fileState(_ path: String) throws -> stat { var s = stat(); guard lstat(path, &s) == 0 else { try fail("Missing installed file: \(path)") }; return s }
func identity(_ path: String) throws -> String { let s = try fileState(path); return "\(s.st_dev):\(s.st_ino)" }
func sha(_ path: String) throws -> String {
    let input = try FileHandle(forReadingFrom: URL(fileURLWithPath: path)); defer { try? input.close() }
    var digest = SHA256()
    while let data = try input.read(upToCount: 1024 * 1024), !data.isEmpty { digest.update(data: data) }
    return digest.finalize().map { String(format: "%02x", $0) }.joined()
}
func rootForExecutable() throws -> URL {
    var length: UInt32 = 0; _NSGetExecutablePath(nil, &length)
    var buffer = [CChar](repeating: 0, count: Int(length))
    guard _NSGetExecutablePath(&buffer, &length) == 0 else { try fail("Cannot locate the native launcher") }
    // Resolve only the executable supplied by the OS, never a user-controlled resource root.
    guard let pointer = realpath(String(cString: buffer), nil) else { try fail("Cannot resolve the native launcher's own path") }
    defer { free(pointer) }
    let executable = URL(fileURLWithPath: String(cString: pointer))
    if executable.deletingLastPathComponent().lastPathComponent == "bin" {
        return executable.deletingLastPathComponent().deletingLastPathComponent()
    }
    guard executable.path.hasSuffix("/LIQUID-Agent.app/Contents/MacOS/liquid-agent") else { try fail("Launcher must remain inside its installed application or bin directory") }
    return executable.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
}
func safeDirectory(_ url: URL, create: Bool = false) throws {
    var s = stat()
    if lstat(url.path, &s) != 0 && create { guard mkdir(url.path, 0o700) == 0 else { try fail("Cannot create private cache directory: \(url.path)") }; s = try fileState(url.path) }
    guard s.st_mode & S_IFMT == S_IFDIR, s.st_uid == getuid(), s.st_mode & 0o777 == 0o700 else { try fail("Private storage is linked, missing, broadly accessible or belongs to another user: \(url.path)") }
}
func writeJSON(_ object: [String: Any], to url: URL) throws {
    let temporary = url.deletingLastPathComponent().appendingPathComponent(".lcrc-port-\(UUID().uuidString)")
    let fd = open(temporary.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
    guard fd >= 0 else { try fail("Cannot save private Web port preference") }
    let handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    try handle.write(contentsOf: JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])); try handle.synchronize(); try handle.close()
    guard rename(temporary.path, url.path) == 0 else { try? fm.removeItem(at: temporary); try fail("Cannot save Web port preference atomically") }
}
func freePort(_ preferred: Int? = nil) throws -> Int {
    let sock = socket(AF_INET, SOCK_STREAM, 0); guard sock >= 0 else { try fail("Cannot create loopback socket") }; defer { close(sock) }
    var address = sockaddr_in(); address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size); address.sin_family = sa_family_t(AF_INET)
    address.sin_addr.s_addr = inet_addr("127.0.0.1"); address.sin_port = in_port_t(preferred ?? 0).bigEndian
    let success = withUnsafePointer(to: &address) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(sock, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
    guard success == 0 else { try fail("Preferred Web port is occupied") }
    var size = socklen_t(MemoryLayout<sockaddr_in>.size)
    let inspected = withUnsafeMutablePointer(to: &address) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(sock, $0, &size) } }
    guard inspected == 0 else { try fail("Cannot inspect loopback port") }
    let port = Int(UInt16(bigEndian: address.sin_port)); guard port != 8765, port >= 1024 else { return try freePort() }; return port
}
final class LoopbackHTTPDelegate: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}
func httpJSON(_ url: URL, timeout: TimeInterval = 0.7) -> [String: Any]? {
    let gate = DispatchSemaphore(value: 0); var result: [String: Any]?
    let configuration = URLSessionConfiguration.ephemeral
    configuration.timeoutIntervalForRequest = timeout; configuration.timeoutIntervalForResource = timeout
    configuration.connectionProxyDictionary = [:]
    let session = URLSession(configuration: configuration, delegate: LoopbackHTTPDelegate(), delegateQueue: nil)
    let task = session.dataTask(with: url) { data, response, _ in
        if (response as? HTTPURLResponse)?.statusCode == 200, let data { result = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] }
        gate.signal()
    }
    task.resume(); _ = gate.wait(timeout: .now() + timeout + 0.2); task.cancel(); session.invalidateAndCancel(); return result
}
func execNative(_ native: URL, _ args: [String]) throws -> Never {
    let allocated = ([native.path] + args).map { strdup($0) }
    var pointers = allocated + [nil]
    pointers.withUnsafeMutableBufferPointer { _ = execv(native.path, $0.baseAddress!) }
    for pointer in allocated { free(pointer) }
    try fail("Cannot execute the compiled runtime: \(String(cString: strerror(errno)))")
}
var forwardedPID: Int32 = 0
func relaySignal(_ value: Int32) { if forwardedPID > 0 { kill(forwardedPID, value) } }
func web(native: URL, root: URL, nonce: String, nativeID: String, version: String, env: [String: String]) throws -> Int32 {
    print("Starting LIQUID-Agent Web…"); fflush(stdout)
    let preference = root.appendingPathComponent("Data/web-port.json")
    var preferred: Int?
    if fm.fileExists(atPath: preference.path) {
        let s = try fileState(preference.path)
        guard s.st_mode & S_IFMT == S_IFREG, s.st_nlink == 1, s.st_uid == getuid(), s.st_size < 4096 else { try fail("Unsafe Web port preference was preserved") }
        let stored = (try? JSONSerialization.jsonObject(with: Data(contentsOf: preference))) as? [String: Any]
        if stored?["installation_nonce"] as? String == nonce, stored?["installation_root"] as? String == root.path,
           let port = stored?["port"] as? Int, (1024...65535).contains(port), port != 8765 { preferred = port }
    }
    let previousINT = signal(SIGINT, relaySignal); let previousTERM = signal(SIGTERM, relaySignal); let previousHUP = signal(SIGHUP, relaySignal)
    defer { signal(SIGINT, previousINT); signal(SIGTERM, previousTERM); signal(SIGHUP, previousHUP); forwardedPID = 0 }
    for attempt in 0..<3 {
        let chosen = try (attempt == 0 ? preferred.flatMap { try? freePort($0) } : nil) ?? freePort()
        let url = URL(string: "http://127.0.0.1:\(chosen)/")!
        let process = Process(); process.executableURL = native
        process.arguments = ["web", "--port", String(chosen), "--no-open", "--user-data-dir", root.appendingPathComponent("Data").path]
        process.environment = env; process.standardInput = FileHandle.standardInput
        process.standardOutput = FileHandle.standardOutput; process.standardError = FileHandle.standardError
        print("Waiting for the workbench at \(url.absoluteString)"); fflush(stdout)
        try process.run(); forwardedPID = process.processIdentifier
        defer {
            if process.isRunning {
                process.terminate(); let grace = Date().addingTimeInterval(5)
                while process.isRunning && Date() < grace { Thread.sleep(forTimeInterval: 0.05) }
                if process.isRunning { kill(process.processIdentifier, SIGKILL) }; process.waitUntilExit()
            }; forwardedPID = 0
        }
        let deadline = Date().addingTimeInterval(90); var ready = false
        while process.isRunning && Date() < deadline {
            // Our child must still be running, the expected app/version must be healthy,
            // and the loopback endpoint must be the inherited installation identity.
            if let health = httpJSON(url.appendingPathComponent("api/system/health")),
               health["status"] as? String == "ok", health["app"] as? String == "liquidbiopsy-agent-web",
               health["version"] as? String == version, health["page_close_exit_enabled"] as? Bool == true,
               let installed = httpJSON(url.appendingPathComponent("api/system/install-identity")),
               installed["installation_id"] as? String == nativeID, process.isRunning {
                ready = true; break
            }
            Thread.sleep(forTimeInterval: 0.1)
        }
        if !ready {
            let wasRunning = process.isRunning
            if wasRunning { process.terminate(); let grace = Date().addingTimeInterval(5); while process.isRunning && Date() < grace { Thread.sleep(forTimeInterval: 0.05) }; if process.isRunning { kill(process.processIdentifier, SIGKILL) } }
            process.waitUntilExit(); forwardedPID = 0
            if !wasRunning && process.terminationStatus != 0 && attempt < 2 {
                fputs("The workbench did not bind successfully; choosing another free loopback port.\n", stderr); continue
            }
            try fail("Workbench never became healthy; no browser was opened. Inspect the runtime error above.")
        }
        // Save only the successfully owned port, never the occupied preferred port.
        try writeJSON(["port": chosen, "installation_nonce": nonce, "installation_root": root.path], to: preference)
        print("LIQUID-Agent is ready: \(url.absoluteString)"); fflush(stdout)
        if env["LIQUID_AGENT_NO_OPEN"] != "1" {
            let browser = Process(); browser.executableURL = URL(fileURLWithPath: "/usr/bin/open"); browser.arguments = [url.absoluteString]
            do {
                try browser.run(); browser.waitUntilExit()
                if browser.terminationStatus != 0 { fputs("The default browser could not be opened. Open the URL above manually; the workbench remains available.\n", stderr) }
            } catch { fputs("The default browser could not be opened: \(error). Open the URL above manually.\n", stderr) }
        }
        process.waitUntilExit(); forwardedPID = 0
        return process.terminationReason == .uncaughtSignal ? 128 + process.terminationStatus : process.terminationStatus
    }
    try fail("No loopback Web port became available after three attempts")
}
func launch() throws -> Int32 {
    let root = try rootForExecutable()
    #if !RELEASE_TESTING
    guard root.path == "/Applications/LIQUID-Agent" else { try fail("Install LIQUID-Agent with its graphical installer before launching it. Required location: /Applications/LIQUID-Agent") }
    #endif
    try safeDirectory(root)
    let receiptPath = root.appendingPathComponent(".liquid-agent-installation.json").path; let receiptState = try fileState(receiptPath)
    guard receiptState.st_mode & S_IFMT == S_IFREG, receiptState.st_nlink == 1, receiptState.st_uid == getuid(), receiptState.st_mode & 0o777 == 0o600, receiptState.st_size < 32 * 1024 * 1024,
          let receipt = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: receiptPath))) as? [String: Any],
          receipt["product"] as? String == "LIQUID-Agent", receipt["platform"] as? String == "macos-arm64",
          receipt["root"] as? String == root.path, receipt["root_identity"] as? String == (try identity(root.path)),
          let nonce = receipt["nonce"] as? String, nonce.count == 36,
          let nativeID = receipt["native_installation_id"] as? String, nativeID.count == 32,
          let version = receipt["version"] as? String else { try fail("Installation ownership receipt is invalid") }
    let data = root.appendingPathComponent("Data"); let temp = root.appendingPathComponent("Temp")
    try safeDirectory(data); try safeDirectory(temp)
    guard receipt["data_identity"] as? String == (try identity(data.path)), receipt["temp_identity"] as? String == (try identity(temp.path)),
          receipt["app_identity"] as? String == (try identity(root.appendingPathComponent("LIQUID-Agent.app").path)) else { try fail("Persistent storage or installed app entity changed") }
    let resource = root.appendingPathComponent("LIQUID-Agent.app/Contents/Resources/liquid-agent")
    let native = resource.appendingPathComponent("native/liquid-agent"); let s = try fileState(native.path)
    guard s.st_mode & S_IFMT == S_IFREG, s.st_nlink == 1, s.st_mode & 0o111 != 0,
          try sha(native.path) == receipt["native_sha256"] as? String else { try fail("Compiled native program changed") }
    let lockPath = temp.appendingPathComponent(".liquid-agent-program.lock").path
    let fd = open(lockPath, O_RDWR | O_NOFOLLOW)
    guard fd >= 0 else { try fail("Installation lock is missing") }
    var lockState = stat(); fstat(fd, &lockState)
    guard lockState.st_mode & S_IFMT == S_IFREG, lockState.st_nlink == 1, lockState.st_uid == getuid(), lockState.st_mode & 0o777 == 0o600,
          receipt["lock_identity"] as? String == "\(lockState.st_dev):\(lockState.st_ino)",
          flock(fd, LOCK_SH | LOCK_NB) == 0 else { close(fd); try fail("LIQUID-Agent is being installed or its program lock changed; retry when the installer finishes") }
    // No CLOEXEC: CLI exec inherits this shared lock until it and its native children stop.
    var env = ProcessInfo.processInfo.environment
    env["LIQUID_AGENT_RESOURCE_ROOT"] = resource.path; env["LIQUID_AGENT_PACKAGED_ROOT"] = resource.path
    env["LIQUID_AGENT_PACKAGED"] = "1"; env["LIQUID_AGENT_GUI_LAUNCH"] = "0"
    env["LIQUID_AGENT_USER_DATA_DIR"] = data.path; env["LIQUIDBIOPSY_CONFIG_DIR"] = data.path
    env["LIQUID_AGENT_INSTALLED_USER_DATA"] = "1"
    env["TMPDIR"] = temp.path; env["TEMP"] = temp.path; env["TMP"] = temp.path; env["MPLBACKEND"] = "Agg"
    env["MPLCONFIGDIR"] = temp.appendingPathComponent("matplotlib").path; env["XDG_CACHE_HOME"] = temp.appendingPathComponent("cache").path
    env["PYTHONPYCACHEPREFIX"] = temp.appendingPathComponent("pycache").path
    env["JOBLIB_TEMP_FOLDER"] = temp.appendingPathComponent("joblib-cache").path
    env["LIQUID_AGENT_EXIT_ON_PAGE_CLOSE"] = "1"
    for key in ["matplotlib", "cache", "pycache", "joblib-cache"] { try safeDirectory(temp.appendingPathComponent(key), create: true) }
    for (key, value) in env { setenv(key, value, 1) }
    let args = Array(CommandLine.arguments.dropFirst())
    if args == ["uninstall"] { print("Quit LIQUID-Agent and delete /Applications/LIQUID-Agent in Finder. This removes the application, Data, Temp and local models. The conditional user PATH block becomes inactive automatically."); return 0 }
    if !args.isEmpty && args != ["web"] && args != ["web", "--no-open"] { try execNative(native, args) }
    if args == ["web", "--no-open"] { env["LIQUID_AGENT_NO_OPEN"] = "1" }
    defer { flock(fd, LOCK_UN); close(fd) }
    return try web(native: native, root: root, nonce: nonce, nativeID: nativeID, version: version, env: env)
}
do { exit(try launch()) }
catch { fputs("LIQUID-Agent: \(error)\n", stderr); exit(1) }
