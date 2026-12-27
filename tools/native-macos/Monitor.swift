import Combine
import Darwin
import Foundation

// A local monitor must never follow a redirect or supply credentials to
// whatever happens to be listening on this port.
private final class LocalOnly: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        completionHandler(.cancelAuthenticationChallenge, nil)
    }

    static func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.connectionProxyDictionary = [:]
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 2
        config.timeoutIntervalForResource = 2
        return URLSession(configuration: config, delegate: LocalOnly(), delegateQueue: nil)
    }

    static func read(_ url: URL, session: URLSession) async throws -> (Data, Int) {
        let (bytes, response) = try await session.bytes(from: url)
        defer { bytes.task.cancel() }
        guard let http = response as? HTTPURLResponse, http.url == url,
              http.mimeType == "application/json", [200, 503].contains(http.statusCode),
              http.expectedContentLength <= Int64(Reading.limit) else { throw MonitorError.invalidResponse }
        var body = Data()
        for try await byte in bytes {
            guard body.count < Reading.limit else { throw MonitorError.tooLarge }
            body.append(byte)
        }
        return (body, http.statusCode)
    }

    // The metrics exposition of the same loopback server: plain text, 200 only.
    static func text(_ url: URL, session: URLSession) async throws -> Data {
        let (bytes, response) = try await session.bytes(from: url)
        defer { bytes.task.cancel() }
        guard let http = response as? HTTPURLResponse, http.url == url, http.mimeType == "text/plain",
              http.statusCode == 200, http.expectedContentLength <= Int64(MetricsScrape.limit)
        else { throw MonitorError.invalidResponse }
        var body = Data()
        for try await byte in bytes {
            guard body.count < MetricsScrape.limit else { throw MonitorError.tooLarge }
            body.append(byte)
        }
        return body
    }
}

@available(macOS 14.0, *)
@MainActor
final class Monitor: ObservableObject {
    let role: String
    @Published var port = "8080" {
        didSet { refresh() }
    }
    @Published var refreshSeconds = 1 {
        didSet { refresh() }
    }
    // Options changed from the local profile, keyed by option name.
    @Published private(set) var overrides: [String: String] = [:] {
        didSet { refresh() }
    }
    // Client only: ask for the first 256 bytes of each sample and draw them.
    @Published var waterfall = false {
        didSet { refresh() }
    }
    @Published private(set) var rows: [[UInt8]] = []
    @Published private(set) var histogram: [Int] = []
    // Server only: figures and generation rate from the server's own metrics.
    @Published private(set) var activity: [Metric] = []
    @Published private(set) var activityRate: [Double] = []
    @Published private(set) var identityNote: String? = nil
    @Published private(set) var identityReady = false
    @Published private(set) var entries: [OptionEntry] = []
    @Published private(set) var catalogProblem: String? = nil
    @Published private(set) var problem: String? = nil
    @Published private(set) var webURL: URL? = nil
    @Published private(set) var active = false
    @Published private(set) var ownsProcess = false
    @Published private(set) var ready = false
    @Published private(set) var status = "Idle"
    @Published private(set) var detail: String
    @Published private(set) var metrics: [Metric] = []
    @Published private(set) var history: [Double] = []
    @Published private(set) var historyLabel: String

    private var settings: MonitorSettings? {
        MonitorSettings(role: role, port: port, interval: refreshSeconds, overrides: overrides,
                        waterfall: waterfall)
    }
    private var fall = Waterfall()
    private var generated: (time: TimeInterval, total: Double)?
    private let store: UserDefaults?
    private var options: [CLIOption] = []
    private var loadingOptions = false
    private var checking: Task<Void, Never>?
    private var child: Process?
    private var session: URLSession?
    private var worker: Task<Void, Never>?
    private var watchdog: Task<Void, Never>?
    private var stopTimer: Task<Void, Never>?
    private var reportFailed = false
    private var forcedStop = false

    // Pass a store to keep the port, interval and changed options between
    // launches. Tests leave it out and always start from the local profile.
    init(role: String, store: UserDefaults? = nil) {
        self.role = role
        self.store = store
        historyLabel = role == "server" ? "Time since reseed (s)" : "Average throughput (B/s)"
        detail = role == "server" ? "Start a local server or connect to one already running."
                                  : "Start the client to receive a local stream."
        if let store {
            let savedPort = store.string(forKey: "port") ?? port
            let savedInterval = store.object(forKey: "interval") as? Int ?? refreshSeconds
            let saved = (store.dictionary(forKey: "options") as? [String: String] ?? [:])
                .filter { OptionCatalog.acceptable($0.key, $0.value, role: role) }
            // Stored values are applied only as a set that still forms valid settings.
            if MonitorSettings(role: role, port: savedPort, interval: savedInterval, overrides: saved) != nil {
                port = savedPort
                refreshSeconds = savedInterval
                overrides = saved
                waterfall = role == "client" && store.bool(forKey: "waterfall")
            }
        }
        refresh(saving: false)
    }

    private func refresh(saving: Bool = true) {
        let current = settings
        webURL = current?.webURL
        problem = current == nil ? "Use a port from 1 to 65535." : current?.problem
        entries = OptionCatalog.entries(role: role, options: options, profile: current?.profileValues ?? [:])
        guard saving, let store, current != nil else { return }
        store.set(port, forKey: "port")
        store.set(refreshSeconds, forKey: "interval")
        store.set(overrides.filter { OptionCatalog.mayPersist($0.key, $0.value) }, forKey: "options")
        store.set(waterfall, forKey: "waterfall")
    }

    // MARK: Options

    var portFromOptions: Bool {
        if role == "server" { return overrides["http"] != nil }
        return overrides["wsurl"] != nil || ["pull", "http"].contains(overrides["mode"] ?? "")
    }

    var intervalFromOptions: Bool { role == "client" && overrides["refresh"] != nil }

    var target: String { settings?.target ?? "127.0.0.1" }

    var changedOptions: Int { overrides.count }

    // The command this window would start, for copying into Terminal.
    var commandLine: String {
        let words = (settings?.arguments ?? []).map { word -> String in
            let plain = word.utf8.allSatisfy { byte in
                (48...57).contains(byte) || (97...122).contains(byte) || (65...90).contains(byte)
                    || [45, 46, 47, 58, 61, 95].contains(byte)
            }
            return plain ? word : "'" + word.replacingOccurrences(of: "'", with: "'\\''") + "'"
        }
        return (["entropy-" + role] + words).joined(separator: " ")
    }

    func value(of entry: OptionEntry) -> String {
        overrides[entry.option.name] ?? entry.base
    }

    func changed(_ entry: OptionEntry) -> Bool {
        overrides[entry.option.name] != nil
    }

    func set(_ value: String, for entry: OptionEntry) {
        guard !active, entry.locked == nil else { return }
        let name = entry.option.name
        if value == entry.base {
            overrides[name] = nil
        } else if OptionCatalog.acceptable(name, value, role: role) {
            overrides[name] = value
        }
    }

    func resetOptions() {
        guard !active else { return }
        overrides = [:]
    }

    // Ask the bundled helper for its own option list. It opens no listener.
    func loadOptions() async {
        guard options.isEmpty, !loadingOptions else { return }
        guard let helper = helperURL() else {
            catalogProblem = "Reinstall the app with its matching signed command-line tool."
            return
        }
        loadingOptions = true
        let answer = await HelperAnswer.query(helper, ["-h"])
        loadingOptions = false
        let parsed = answer.map { CLIOption.parse(help: $0.text) } ?? []
        guard !parsed.isEmpty else {
            catalogProblem = "The bundled helper did not list its options."
            return
        }
        catalogProblem = nil
        options = parsed
        refresh(saving: false)
    }

    // Create a self-signed identity with the bundled tool and turn on HTTPS
    // for this Mac only. The tool never overwrites a file; an existing valid
    // pair for the same names is reused.
    func createIdentity(in folder: URL, hosts: String, validity: String) async {
        identityReady = false
        guard role == "server", !active, let helper = helperURL() else {
            identityNote = "Stop the server before setting up HTTPS."
            return
        }
        let certificate = folder.appendingPathComponent("entropy-server-cert.pem").path
        let key = folder.appendingPathComponent("entropy-server-key.pem").path
        let names = hosts.trimmingCharacters(in: .whitespaces)
        guard ["168h", "720h", "8760h"].contains(validity), !names.isEmpty,
              OptionCatalog.acceptable("cert-file", certificate, role: role),
              OptionCatalog.acceptable("key-file", key, role: role),
              OptionCatalog.acceptable("trusted-hosts", names, role: role), names.utf8.count <= 1024 else {
            identityNote = "Use a folder with a plain path and a list of names such as localhost,127.0.0.1."
            return
        }
        identityNote = "Creating the certificate…"
        let answer = await HelperAnswer.query(helper, [
            "generate-cert", "-if-missing", "-cert-file=" + certificate, "-key-file=" + key,
            "-hosts=" + names, "-valid-for=" + validity
        ])
        guard let answer, answer.code == 0, !active else {
            identityNote = answer?.reason ?? "The bundled tool could not create the certificate."
            return
        }
        var next = overrides
        next["enable-https"] = "true"
        next["cert-file"] = certificate
        next["key-file"] = key
        if next["https"] == nil { next["https"] = "127.0.0.1:8443" }
        overrides = next
        identityReady = true
        identityNote = "HTTPS is set up for \(names). Clients must be told to trust this certificate."
    }

    func forgetIdentityNote() {
        identityNote = nil
        identityReady = false
    }

    private func helperURL() -> URL? {
        let app = Bundle.main.bundleURL.resolvingSymlinksInPath()
        let helper = app.appendingPathComponent("Contents/Helpers/entropy-\(role)")
        guard helper.resolvingSymlinksInPath().path == helper.path,
              FileManager.default.isExecutableFile(atPath: helper.path) else { return nil }
        return helper
    }

    // MARK: Session

    func connect() {
        guard role == "server", let options = begin(), let base = options.healthURL else { return }
        poll(base, metrics: options.metricsURL, interval: options.interval)
    }

    func start() {
        guard let options = begin() else { return }
        guard let helper = helperURL() else {
            active = false
            clear("Unavailable", "Reinstall the app with its matching signed command-line tool.")
            return
        }
        // The local profile is fixed and known to be valid. Changed options
        // are checked by the helper itself before anything is started.
        guard options.custom else {
            launch(options, helper)
            return
        }
        clear("Checking", "Checking the selected options.")
        checking = Task { [weak self] in
            let answer = await HelperAnswer.query(helper, options.arguments + ["-describe-json"])
            guard !Task.isCancelled, let self, self.active, self.child == nil else { return }
            self.checking = nil
            if let answer, answer.code == 0 {
                self.launch(options, helper)
            } else {
                self.active = false
                self.clear("Invalid options", answer?.reason ?? "The helper could not check these options.")
            }
        }
    }

    private func launch(_ options: MonitorSettings, _ helper: URL) {
        let process = Process()
        process.executableURL = helper
        process.arguments = options.arguments
        process.environment = ["NO_PROXY": "*"]
        process.standardInput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        let reports = role == "client" ? Pipe() : nil
        if let reports {
            process.standardOutput = reports
        } else {
            process.standardOutput = FileHandle.nullDevice
        }
        process.terminationHandler = { [weak self] exited in
            Task { @MainActor in self?.finished(exited) }
        }
        do {
            try process.run()
        } catch {
            active = false
            clear("Unavailable", "The bundled helper could not start. Check the app installation.")
            return
        }
        child = process
        ownsProcess = true
        if let reports {
            readReports(reports.fileHandleForReading, from: process, settings: options)
        } else if let base = options.healthURL {
            poll(base, metrics: options.metricsURL, interval: options.interval)
        }
    }

    private func begin() -> MonitorSettings? {
        guard !active else { return nil }
        guard let settings, settings.problem == nil else {
            clear("Invalid settings", settings?.problem ?? "Use a port from 1 to 65535 and an available interval.")
            return nil
        }
        reportFailed = false
        forcedStop = false
        active = true
        clear("Connecting", "Waiting for \(settings.target).")
        return settings
    }

    private func poll(_ base: URL, metrics: URL?, interval: Int) {
        let connection = LocalOnly.makeSession()
        session = connection
        worker = Task { [weak self] in
            while !Task.isCancelled {
                do {
                    let (live, liveCode) = try await LocalOnly.read(base.appendingPathComponent("live"), session: connection)
                    try Task.checkCancellation()
                    let (body, code) = try await LocalOnly.read(base.appendingPathComponent("ready"), session: connection)
                    guard !Task.isCancelled else { return }
                    let reading = try Reading.health(live: live, liveCode: liveCode, response: body, code: code)
                    self?.show(reading)
                    // Metrics are an extra. A listener that does not offer
                    // them leaves the activity panel empty, nothing more.
                    var scrape: MetricsScrape? = nil
                    if let metrics, let text = try? await LocalOnly.text(metrics, session: connection) {
                        scrape = try? MetricsScrape.parse(text)
                    }
                    guard !Task.isCancelled else { return }
                    self?.showActivity(scrape)
                } catch {
                    guard !Task.isCancelled else { return }
                    self?.clear("Unavailable", "No valid health response. Check the local server and port. Retrying.")
                }
                try? await Task.sleep(for: .seconds(interval))
            }
        }
    }

    private func readReports(_ handle: FileHandle, from process: Process, settings: MonitorSettings) {
        let interval = settings.watchSeconds
        let frame = settings.frame
        let custom = settings.custom
        let waterfall = settings.waterfall
        // Parse bounded lines off the UI thread. Await each update rather than
        // accumulating a queue of reports when the window is busy.
        worker = Task.detached { [weak self] in
            defer { try? handle.close() }
            var reader = ReportReader(frameBytes: frame, custom: custom, waterfall: waterfall)
            do {
                for try await byte in handle.bytes {
                    guard !Task.isCancelled else { return }
                    if let reading = try reader.append(byte) {
                        await self?.received(reading, from: process, interval: interval)
                    }
                }
            } catch {
                if !Task.isCancelled { await self?.invalidReport(from: process) }
            }
        }
    }

    private func received(_ reading: Reading, from process: Process, interval: Int) {
        guard process === child, stopTimer == nil, process.isRunning else { return }
        show(reading)
        watchdog?.cancel()
        watchdog = Task { [weak self] in
            try? await Task.sleep(for: .seconds(2 * interval + 3))
            guard !Task.isCancelled else { return }
            self?.clear("Waiting", "No recent samples. Check that the local server is ready.")
        }
    }

    private func invalidReport(from process: Process) {
        guard process === child, stopTimer == nil else { return }
        reportFailed = true
        stop()
    }

    private func show(_ reading: Reading) {
        ready = reading.ready
        status = reading.status
        detail = reading.detail
        metrics = reading.metrics
        history = Array(history.suffix(59)) + [reading.point]
        if let row = reading.row {
            fall.append(row)
            rows = fall.lines
            histogram = fall.histogram
        }
    }

    private func showActivity(_ scrape: MetricsScrape?) {
        guard let scrape else {
            activity = []
            activityRate = []
            generated = nil
            return
        }
        activity = scrape.tiles()
        let now = ProcessInfo.processInfo.systemUptime
        guard let total = scrape.values["rng_bytes_generated_total"] else { return }
        if let last = generated, now > last.time, total >= last.total {
            activityRate = Array(activityRate.suffix(59)) + [(total - last.total) / (now - last.time)]
        }
        generated = (now, total)
    }

    private func clear(_ label: String, _ message: String) {
        ready = false
        status = label
        detail = message
        metrics = []
        history = []
        // Sample bytes and server figures never outlive the readings.
        fall = Waterfall()
        rows = []
        histogram = []
        activity = []
        activityRate = []
        generated = nil
    }

    private func cancelMonitoring() {
        worker?.cancel()
        worker = nil
        watchdog?.cancel()
        watchdog = nil
        session?.invalidateAndCancel()
        session = nil
    }

    func stop() {
        guard active, stopTimer == nil else { return }
        if let pending = checking {
            pending.cancel()
            checking = nil
            active = false
            clear("Stopped", "Start was cancelled.")
            return
        }
        cancelMonitoring()
        guard let child else {
            active = false
            clear("Disconnected", "Monitoring stopped. The existing server was left running.")
            return
        }
        clear("Stopping", "Waiting for the \(role) to exit.")
        if child.isRunning { child.terminate() }
        stopTimer = Task { [weak self] in
            try? await Task.sleep(for: .seconds(3))
            guard !Task.isCancelled else { return }
            self?.forceIfRunning(child)
        }
    }

    private func forceIfRunning(_ process: Process) {
        guard child === process, process.isRunning, process.processIdentifier > 0 else { return }
        forcedStop = Darwin.kill(process.processIdentifier, SIGKILL) == 0
    }

    private func finished(_ process: Process) {
        guard process === child else { return }
        let requested = stopTimer != nil
        stopTimer?.cancel()
        stopTimer = nil
        cancelMonitoring()
        child = nil
        ownsProcess = false
        active = false
        if reportFailed {
            clear("Invalid report", "The client stopped after receiving an unreadable statistics report.")
        } else if forcedStop {
            clear("Stopped", "The \(role) did not respond and was forced to quit.")
        } else if requested {
            clear("Stopped", "The local \(role) has stopped.")
        } else {
            clear("Exited", role == "server"
                  ? "The server exited. Check the port or connect to an existing server."
                  : "The client exited. Check the local server and its streaming limits, then start again.")
        }
    }

    // AppKit will not keep the event loop alive for an asynchronous stop.
    // Join the owned child before the application exits, including mid-stop.
    func shutdown() {
        stop()
        guard let child else { return }
        let deadline = ProcessInfo.processInfo.systemUptime + 3
        while child.isRunning && ProcessInfo.processInfo.systemUptime < deadline {
            Thread.sleep(forTimeInterval: 0.02)
        }
        forceIfRunning(child)
        child.waitUntilExit()
        finished(child)
    }
}
