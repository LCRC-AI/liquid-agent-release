// Native, install-only macOS frontend. The signed bundle contains the separately
// compiled installation engine; neither Python nor Node is needed to run this UI.
// Compile with: swiftc -swift-version 5 -framework AppKit -framework CryptoKit ...
import AppKit
import CryptoKit
import Foundation

private let product = "LIQUID-Agent"
private let installationRoot = "/Applications/LIQUID-Agent"
private let logoSHA = "222509ad46862c6ca174719f525358e0498bc4a8ef9de688e67c859d9c302b02"
private let wordmarkSHA = "43f85fa46f2b4a17a3d668e89801115fb14247d94c72517492285fb0f9ba9e19"
private let reviewedTags = ["qwen3.5:4b", "qwen3.5:9b", "qwen3.8:27b", "muse-glimmer:30b-q4_K_M"]

private struct ModelOption: Decodable {
    let tag: String
    let name: String
    let weights_gib: Double
    let working_gib: Double

    var label: String {
        return "\(name) — download ≈ \(estimate(weights_gib)) GiB; working memory ≈ \(estimate(working_gib)) GiB"
    }

    private func estimate(_ value: Double) -> String {
        return value.rounded() == value ? String(format: "%.0f", value) : String(format: "%.1f", value)
    }
}

private struct InstallerConfig: Decodable {
    let product: String
    let platform: String
    let version: String
    let models: [ModelOption]
}

private struct EngineEvent: Decodable {
    let type: String
    let message: String?
    let percent: Double?
    let path: String?
    let log_path: String?
    let status: String?
    let application_installed: Bool?
    let code: String?
    let command_conflicts: [String]?
}

private struct CommandConflict {
    static let cancelLabel = "Cancel"
    static let affirmativeLabel = "Use Release Command"
    let paths: [String]

    init?(event: EngineEvent, exitCode: Int32, error: String?) {
        // Only an explicit pre-mutation command conflict may request consent.
        // Generic failures, success, missing ownership state and malformed or
        // shell-function/alias descriptions never become an override dialog.
        guard error == nil, exitCode != 0, event.type == "result", event.status == "failure",
              event.application_installed == false, event.code == "command_conflict",
              let paths = event.command_conflicts, !paths.isEmpty, paths.count <= 128,
              Set(paths).count == paths.count, paths.reduce(0, { $0 + $1.utf8.count }) <= 32768,
              paths.allSatisfy({ $0.hasPrefix("/") && $0.utf8.count <= 4096 &&
                  URL(fileURLWithPath: $0).standardizedFileURL.path == $0 &&
                  !$0.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }) }) else { return nil }
        self.paths = paths
    }

    var explanation: String {
        return "Another liquid-agent command already exists:\n\n" + paths.map { "• " + $0 }.joined(separator: "\n") +
            "\n\nIf you choose Use Release Command, newly opened terminals will use " +
            "/Applications/LIQUID-Agent/bin/liquid-agent for this release. " +
            "The existing developer executable and Conda configuration are retained. " +
            "Later Conda environment activation may change command precedence. " +
            "Shell aliases and functions are not overridden.\n\n" +
            "Cancel keeps the existing command and does not install the application or change PATH in this attempt."
    }

    func confirmationArguments() throws -> [String] {
        let data = try JSONSerialization.data(withJSONObject: paths)
        guard let json = String(data: data, encoding: .utf8) else {
            throw failure("Unable to encode the exact command conflict confirmation.")
        }
        return ["--confirmed-command-conflicts", json]
    }
}

private struct InstallerResources {
    let directory: URL
    let config: InstallerConfig
    let logo: NSImage
    let wordmark: NSImage
    let engine: URL
    let payload: URL
    let manifest: URL
    let configuration: URL

    init() throws {
        guard let directory = Bundle.main.resourceURL else {
            throw failure("The original installer application bundle is required.")
        }
        self.directory = directory
        configuration = directory.appendingPathComponent("installer-config.json")
        config = try JSONDecoder().decode(InstallerConfig.self, from: Data(contentsOf: configuration))
        guard config.product == product, config.platform == "macos-arm64", !config.version.isEmpty,
              config.models.count == reviewedTags.count,
              Set(config.models.map { $0.tag }) == Set(reviewedTags),
              config.models.allSatisfy({ !$0.name.isEmpty && $0.weights_gib.isFinite && $0.working_gib.isFinite &&
                  $0.weights_gib > 0 && $0.working_gib >= $0.weights_gib }) else {
            throw failure("The installer configuration does not match the reviewed macOS release and local model catalog.")
        }
        logo = try Self.image(directory.appendingPathComponent("liquid-agent-drop-logo-v3.png"), sha: logoSHA)
        let original = try Self.image(directory.appendingPathComponent("liquid-agent-wordmark.png"), sha: wordmarkSHA)
        // Crop transparent margins for display only. The bundled brand original
        // is never rewritten; this is the same pixel rectangle as the Windows UI.
        guard let bitmap = original.cgImage(forProposedRect: nil, context: nil, hints: nil),
              bitmap.width == 2172, bitmap.height == 724,
              let cropped = bitmap.cropping(to: CGRect(x: 61, y: 197, width: 2050, height: 360)) else {
            throw failure("The original LIQUID-Agent wordmark could not be displayed.")
        }
        wordmark = NSImage(cgImage: cropped, size: NSSize(width: 2050, height: 360))
        engine = directory.appendingPathComponent("bin/install-engine")
        payload = directory.appendingPathComponent("runtime.tar.gz")
        manifest = directory.appendingPathComponent("payload-manifest.json")
        guard FileManager.default.isExecutableFile(atPath: engine.path),
              FileManager.default.fileExists(atPath: payload.path),
              FileManager.default.fileExists(atPath: manifest.path) else {
            throw failure("The embedded installation engine or complete runtime payload is missing. Obtain the original installer again.")
        }
    }

    private static func image(_ url: URL, sha: String) throws -> NSImage {
        let data = try Data(contentsOf: url)
        let actual = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        guard actual == sha, let image = NSImage(data: data) else {
            throw failure("The original LIQUID-Agent branding failed its integrity check: \(url.lastPathComponent)")
        }
        return image
    }

    func arguments(models: [String], confirmedConflict: CommandConflict? = nil) throws -> [String] {
        let standard = ["install", "--payload", payload.path, "--manifest", manifest.path,
                        "--config", configuration.path] + models.flatMap { ["--model", $0] }
        return standard + (try confirmedConflict?.confirmationArguments() ?? [])
    }

    func description() -> [String: Any] {
        return ["product": product, "version": config.version, "platform": config.platform,
                "installation_root": installationRoot, "default_language": "English",
                "operations": ["Install"], "models_default_selected": [],
                "models": config.models.map { ["tag": $0.tag, "name": $0.name,
                    "weights_gib": $0.weights_gib, "working_gib": $0.working_gib] as [String: Any] },
                "logo_sha256": logoSHA, "wordmark_sha256": wordmarkSHA,
                "directory_selector": false, "uninstall_control": false,
                "complete_uninstall_control": false, "launch_control": false,
                "automatic_path": true, "engine": engine.lastPathComponent,
                "command_conflict_prompt": ["conditional": true, "default_button": CommandConflict.cancelLabel,
                    "confirmation_button": CommandConflict.affirmativeLabel, "existing_command_retained": true,
                    "conda_configuration_retained": true, "aliases_or_functions_overridden": false,
                    "automatic_confirmation": false, "cancel_changes_path_or_installs": false]]
    }
}

private func failure(_ message: String) -> NSError {
    return NSError(domain: "LIQUID-Agent Installer", code: 1,
                   userInfo: [NSLocalizedDescriptionKey: message])
}

private func label(_ text: String, size: CGFloat = 13, bold: Bool = false,
                   color: NSColor = .labelColor) -> NSTextField {
    let view = NSTextField(wrappingLabelWithString: text)
    view.font = bold ? .boldSystemFont(ofSize: size) : .systemFont(ofSize: size)
    view.textColor = color
    view.isSelectable = true
    view.setContentCompressionResistancePriority(.required, for: .vertical)
    return view
}

private final class InstallerController: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let resources: InstallerResources
    private var window: NSWindow!
    private var checkboxes: [NSButton] = []
    private let status = label("Ready. Click Install to begin.", size: 13)
    private let progress = NSProgressIndicator()
    private let start = NSButton(title: "Install", target: nil, action: nil)
    private let close = NSButton(title: "Close", target: nil, action: nil)
    private let viewLog = NSButton(title: "View log", target: nil, action: nil)
    private var running = false
    private var completed = false
    private var logPath: String?
    private var finalEvent: EngineEvent?
    private var process: Process?
    private var attemptModels: [String] = []
    private var confirmedConflict: CommandConflict?
    private var awaitingConflictDecision = false

    init(resources: InstallerResources) {
        self.resources = resources
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        createMenu()
        createWindow()
        NSApp.activate(ignoringOtherApps: true)
    }

    private func createMenu() {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        let appMenu = NSMenu()
        let quit = NSMenuItem(title: "Quit LIQUID-Agent Installer", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenu.addItem(quit)
        appItem.submenu = appMenu
        NSApp.mainMenu = menu
    }

    private func createWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 760, height: 690),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "LIQUID-Agent Installer \(resources.config.version)"
        window.identifier = NSUserInterfaceItemIdentifier("LiquidAgentSetup")
        // The reviewed wordmark contains original black ink on transparency.
        // Keep the installer locally light (as in the accepted Windows UI),
        // without recoloring that brand asset or changing system appearance.
        window.appearance = NSAppearance(named: .aqua)
        window.minSize = NSSize(width: 690, height: 650)
        window.delegate = self
        window.isReleasedWhenClosed = false
        guard let content = window.contentView else { return }
        content.wantsLayer = true
        window.effectiveAppearance.performAsCurrentDrawingAppearance {
            content.layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor
        }

        let root = NSStackView()
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 14
        root.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 28),
            root.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -28),
            root.topAnchor.constraint(equalTo: content.topAnchor, constant: 22),
            root.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -22)
        ])

        let brand = NSStackView()
        brand.orientation = .horizontal
        brand.alignment = .centerY
        brand.spacing = 16
        let logo = NSImageView(image: resources.logo)
        logo.imageScaling = .scaleProportionallyUpOrDown
        logo.setAccessibilityLabel("LIQUID-Agent logo")
        logo.identifier = NSUserInterfaceItemIdentifier("BrandLogo")
        let wordmark = NSImageView(image: resources.wordmark)
        wordmark.imageScaling = .scaleProportionallyUpOrDown
        wordmark.setAccessibilityLabel("LIQUID-Agent")
        wordmark.identifier = NSUserInterfaceItemIdentifier("BrandWordmark")
        brand.addArrangedSubview(logo)
        brand.addArrangedSubview(wordmark)
        NSLayoutConstraint.activate([
            logo.widthAnchor.constraint(equalToConstant: 76), logo.heightAnchor.constraint(equalToConstant: 76),
            wordmark.widthAnchor.constraint(equalToConstant: 480), wordmark.heightAnchor.constraint(equalToConstant: 84)
        ])
        root.addArrangedSubview(brand)
        root.addArrangedSubview(label("Complete Web workspace and CLI · \(resources.config.version) (macOS Apple Silicon)", size: 14))

        let location = NSStackView()
        location.orientation = .vertical
        location.alignment = .leading
        location.spacing = 5
        location.addArrangedSubview(label("Installation location", size: 13, bold: true))
        let paths = label("Application: \(installationRoot)\nData: \(installationRoot)/Data\nTemporary files: \(installationRoot)/Temp\nLocal models: \(installationRoot)/Data/models", size: 12, color: .secondaryLabelColor)
        paths.identifier = NSUserInterfaceItemIdentifier("InstallationPreview")
        paths.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        location.addArrangedSubview(paths)
        root.addArrangedSubview(location)

        root.addArrangedSubview(label("Optional local AI models", size: 14, bold: true))
        root.addArrangedSubview(label("Select only what you need. Download sizes and working memory are estimates.\nSelected models require internet access; memory and free space are checked first.", size: 12, color: .secondaryLabelColor))
        let models = NSStackView()
        models.orientation = .vertical
        models.alignment = .leading
        models.spacing = 7
        // The catalog is supplied by the reviewed native manager, not duplicated
        // in the frontend. Only presentation order is fixed here.
        for tag in reviewedTags {
            guard let option = resources.config.models.first(where: { $0.tag == tag }) else { continue }
            let checkbox = NSButton(checkboxWithTitle: option.label, target: nil, action: nil)
            checkbox.state = .off
            checkbox.font = .systemFont(ofSize: 12)
            checkbox.identifier = NSUserInterfaceItemIdentifier("LocalModel.\(tag)")
            checkbox.setAccessibilityLabel(option.label)
            checkboxes.append(checkbox)
            models.addArrangedSubview(checkbox)
        }
        root.addArrangedSubview(models)
        root.addArrangedSubview(label("PATH is configured automatically. Open a new terminal after installation.\nRun liquid-agent for Web, or liquid-agent cli for the full CLI.", size: 12, color: .secondaryLabelColor))
        root.addArrangedSubview(label("To remove LIQUID-Agent later, delete /Applications/LIQUID-Agent in Finder.\nDeleting this folder also removes its saved Data, Temp and local models.", size: 12, color: .secondaryLabelColor))

        let separator = NSBox()
        separator.boxType = .separator
        root.addArrangedSubview(separator)
        separator.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
        status.identifier = NSUserInterfaceItemIdentifier("SetupStatus")
        status.setAccessibilityLabel("Installation status")
        status.heightAnchor.constraint(greaterThanOrEqualToConstant: 44).isActive = true
        root.addArrangedSubview(status)
        status.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
        progress.style = .bar
        progress.minValue = 0
        progress.maxValue = 100
        progress.isIndeterminate = false
        progress.doubleValue = 0
        progress.identifier = NSUserInterfaceItemIdentifier("SetupProgress")
        progress.setAccessibilityLabel("Installation progress")
        root.addArrangedSubview(progress)
        progress.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true

        let actions = NSStackView()
        actions.orientation = .horizontal
        actions.spacing = 12
        viewLog.target = self
        viewLog.action = #selector(openLog)
        viewLog.isHidden = true
        viewLog.isEnabled = false
        viewLog.identifier = NSUserInterfaceItemIdentifier("ViewLog")
        start.target = self
        start.action = #selector(install)
        start.keyEquivalent = "\r"
        start.identifier = NSUserInterfaceItemIdentifier("StartOperation")
        close.target = self
        close.action = #selector(closeWindow)
        close.keyEquivalent = "\u{1b}"
        close.identifier = NSUserInterfaceItemIdentifier("CloseInstaller")
        for button in [viewLog, start, close] { button.bezelStyle = .rounded }
        let spacer = NSView()
        actions.addArrangedSubview(viewLog)
        actions.addArrangedSubview(spacer)
        actions.addArrangedSubview(start)
        actions.addArrangedSubview(close)
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        root.addArrangedSubview(actions)
        actions.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true

        window.center()
        window.makeKeyAndOrderFront(nil)
    }

    @objc private func install() {
        guard !running, !completed, !awaitingConflictDecision else { return }
        let selected = zip(reviewedTags, checkboxes).compactMap { tag, box in box.state == .on ? tag : nil }
        beginInstall(models: selected, confirmedConflict: nil)
    }

    private func beginInstall(models: [String], confirmedConflict: CommandConflict?) {
        guard !running, !awaitingConflictDecision else { return }
        attemptModels = models
        self.confirmedConflict = confirmedConflict
        running = true
        completed = false
        finalEvent = nil
        logPath = nil
        start.isHidden = false
        start.isEnabled = false
        close.isEnabled = false
        viewLog.isEnabled = false
        viewLog.isHidden = true
        checkboxes.forEach { $0.isEnabled = false }
        status.stringValue = "Starting. Please keep this window open…"
        setProgress(nil)
        let engine = Process()
        engine.executableURL = resources.engine
        do { engine.arguments = try resources.arguments(models: models, confirmedConflict: confirmedConflict) }
        catch { finish(exitCode: -1, error: error.localizedDescription); return }
        engine.currentDirectoryURL = resources.directory
        let pipe = Pipe()
        engine.standardOutput = pipe
        engine.standardError = pipe
        engine.standardInput = FileHandle.nullDevice
        process = engine
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            do {
                try engine.run()
                // A background reader consumes both streams so a large native
                // download log cannot deadlock the engine or block the UI.
                var pending = Data()
                while true {
                    let chunk = pipe.fileHandleForReading.availableData
                    if chunk.isEmpty { break }
                    pending.append(chunk)
                    while let newline = pending.firstIndex(of: 10) {
                        let line = Data(pending.prefix(upTo: newline))
                        pending.removeSubrange(...newline)
                        DispatchQueue.main.async { self?.receive(line) }
                    }
                    if pending.count > 1024 * 1024 {
                        // Bound malformed/plain log lines. Full logs remain in
                        // the engine-owned Temp log, not an unbounded UI buffer.
                        let line = Data(pending.prefix(16384))
                        pending.removeAll(keepingCapacity: false)
                        DispatchQueue.main.async { self?.receive(line) }
                    }
                }
                if !pending.isEmpty {
                    let line = pending
                    DispatchQueue.main.async { self?.receive(line) }
                }
                engine.waitUntilExit()
                let code = engine.terminationStatus
                DispatchQueue.main.async { self?.finish(exitCode: code, error: nil) }
            } catch {
                DispatchQueue.main.async { self?.finish(exitCode: -1, error: error.localizedDescription) }
            }
        }
    }

    private func receive(_ line: Data) {
        guard running else { return }
        guard let event = try? JSONDecoder().decode(EngineEvent.self, from: line) else {
            let text = String(decoding: line, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
            if !text.isEmpty { status.stringValue = String(text.prefix(1200)); setProgress(nil) }
            return
        }
        if let path = event.log_path ?? (event.type == "log" ? event.path : nil) {
            logPath = path
        }
        switch event.type {
        case "progress":
            if let message = event.message { status.stringValue = message }
            setProgress(event.percent)
        case "result":
            finalEvent = event
            if let message = event.message { status.stringValue = message }
        default:
            break
        }
    }

    private func setProgress(_ percent: Double?) {
        progress.stopAnimation(nil)
        if let value = percent, value.isFinite, value >= 0, value <= 100 {
            progress.isIndeterminate = false
            progress.doubleValue = value
        } else {
            progress.isIndeterminate = true
            progress.startAnimation(nil)
        }
    }

    private func finish(exitCode: Int32, error: String?) {
        running = false
        process = nil
        progress.stopAnimation(nil)
        progress.isIndeterminate = false
        if let event = finalEvent, let conflict = CommandConflict(event: event, exitCode: exitCode, error: error) {
            if confirmedConflict == nil {
                requestCommandConflictConfirmation(conflict)
            } else {
                // The environment changed after an affirmative decision. Never
                // turn that old decision into blanket approval of new paths.
                restoreAfterCommandConflict("The command environment changed or could not be safely confirmed. This attempt did not install the application or configure PATH. Resolve the conflict and click Install again. Release command: /Applications/LIQUID-Agent/bin/liquid-agent.")
            }
            return
        }
        completed = true
        close.isEnabled = true
        start.isHidden = true
        start.keyEquivalent = ""
        let ready = finalEvent?.application_installed == true
        if exitCode == 0, finalEvent?.status == "success", ready {
            progress.doubleValue = 100
            status.stringValue = "Installation complete. Open a new terminal and run liquid-agent, or liquid-agent cli. You may close this window."
        } else if ready {
            progress.doubleValue = 0
            status.stringValue = "Application installed; optional local model setup did not finish.\n" +
                (error ?? finalEvent?.message ?? "See the installation log for details.")
        } else {
            progress.doubleValue = 0
            status.stringValue = "Installation was not completed.\n" +
                (error ?? finalEvent?.message ?? "The installation engine exited without a verified success result (exit \(exitCode)).")
        }
        if let path = logPath, path.hasPrefix("/"), FileManager.default.fileExists(atPath: path) {
            viewLog.isHidden = false
            viewLog.isEnabled = true
        }
    }

    private func requestCommandConflictConfirmation(_ conflict: CommandConflict) {
        awaitingConflictDecision = true
        close.isEnabled = false
        start.isEnabled = false
        status.stringValue = "An existing liquid-agent command was found. Nothing was installed or changed by this attempt; choose how to continue."
        progress.doubleValue = 0
        let alert = NSAlert()
        alert.messageText = "An existing liquid-agent command was found"
        alert.informativeText = conflict.explanation
        alert.alertStyle = .warning
        let cancel = alert.addButton(withTitle: CommandConflict.cancelLabel)
        cancel.keyEquivalent = "\r"  // Safe default: Return means Cancel.
        let useRelease = alert.addButton(withTitle: CommandConflict.affirmativeLabel)
        useRelease.keyEquivalent = ""
        alert.window.appearance = window.appearance
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self = self else { return }
            self.awaitingConflictDecision = false
            if response == .alertSecondButtonReturn {
                // Exact paths and unchanged selected models are passed as argv
                // data. There is no shell, alias, eval or blanket force flag.
                self.beginInstall(models: self.attemptModels, confirmedConflict: conflict)
            } else {
                self.restoreAfterCommandConflict("Installation cancelled. This attempt did not install the application or configure PATH. The existing command was kept. Resolve the conflict and click Install again, or Close. Release command: /Applications/LIQUID-Agent/bin/liquid-agent.")
            }
        }
    }

    private func restoreAfterCommandConflict(_ message: String) {
        completed = false
        running = false
        close.isEnabled = true
        start.isHidden = false
        start.isEnabled = true
        start.keyEquivalent = "\r"
        checkboxes.forEach { $0.isEnabled = true }
        progress.doubleValue = 0
        status.stringValue = message
    }

    @objc private func openLog() {
        guard !running, let path = logPath, path.hasPrefix("/"), FileManager.default.fileExists(atPath: path) else { return }
        if !NSWorkspace.shared.open(URL(fileURLWithPath: path)) {
            status.stringValue = "Unable to open the installation log: \(path)"
        }
    }

    @objc private func closeWindow() {
        guard !running, !awaitingConflictDecision else { return }
        NSApp.terminate(nil)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if running || awaitingConflictDecision { NSSound.beep(); return false }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if running || awaitingConflictDecision { NSSound.beep(); return .terminateCancel }
        return .terminateNow
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { return true }
}

let arguments = Array(CommandLine.arguments.dropFirst())
do {
    guard arguments.isEmpty || arguments == ["--gui"] || arguments == ["--describe"] else {
        throw failure("Usage: LIQUID-Agent Installer [--gui | --describe]. Installation is fixed at /Applications/LIQUID-Agent.")
    }
    let resources = try InstallerResources()
    if arguments == ["--describe"] {
        let output = try JSONSerialization.data(withJSONObject: resources.description(), options: [.prettyPrinted, .sortedKeys])
        FileHandle.standardOutput.write(output)
        FileHandle.standardOutput.write(Data("\n".utf8))
    } else {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let delegate = InstallerController(resources: resources)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
} catch {
    let message = error.localizedDescription
    if arguments.isEmpty || arguments == ["--gui"] {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let alert = NSAlert()
        alert.messageText = "Unable to open LIQUID-Agent Installer"
        alert.informativeText = message
        alert.alertStyle = .critical
        alert.addButton(withTitle: "Close")
        app.activate(ignoringOtherApps: true)
        alert.runModal()
    }
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
