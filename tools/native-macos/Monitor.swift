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
}

@available(macOS 15.0, *)
@MainActor
final class Monitor: ObservableObject {
    let role: String
    @Published var port = "8080" {
        didSet { webURL = settings?.webURL }
    }
    @Published var refreshSeconds = 1 {
        didSet { webURL = settings?.webURL }
    }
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
        MonitorSettings(role: role, port: port, interval: refreshSeconds)
    }
    private var child: Process?
    private var session: URLSession?
    private var worker: Task<Void, Never>?
    private var watchdog: Task<Void, Never>?
    private var stopTimer: Task<Void, Never>?
    private var reportFailed = false
    private var forcedStop = false

    init(role: String) {
        self.role = role
        historyLabel = role == "server" ? "Time since reseed (s)" : "Average throughput (B/s)"
        detail = role == "server" ? "Start a local server or connect to one already running."
                                  : "Start the client to receive a local stream."
        webURL = settings?.webURL
    }

    func connect() {
        guard role == "server", let options = begin(), let base = options.webURL else { return }
        poll(base, interval: options.interval)
    }

    func start() {
        guard let options = begin(), let base = options.webURL else { return }
        let app = Bundle.main.bundleURL.resolvingSymlinksInPath()
        let helper = app.appendingPathComponent("Contents/Helpers/entropy-\(options.role)")
        guard helper.resolvingSymlinksInPath().path == helper.path,
              FileManager.default.isExecutableFile(atPath: helper.path) else {
            active = false
            clear("Unavailable", "Reinstall the app with its matching signed command-line tool.")
            return
        }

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
            readReports(reports.fileHandleForReading, from: process, interval: options.interval)
        } else {
            poll(base, interval: options.interval)
        }
    }

    private func begin() -> MonitorSettings? {
        guard !active else { return nil }
        guard let settings, settings.webURL != nil else {
            clear("Invalid settings", "Use a port from 1 to 65535 and an available interval.")
            return nil
        }
        reportFailed = false
        forcedStop = false
        active = true
        clear("Connecting", "Waiting for 127.0.0.1 on port \(settings.port).")
        return settings
    }

    private func poll(_ base: URL, interval: Int) {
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
                } catch {
                    guard !Task.isCancelled else { return }
                    self?.clear("Unavailable", "No valid health response. Check the local server and port. Retrying.")
                }
                try? await Task.sleep(for: .seconds(interval))
            }
        }
    }

    private func readReports(_ handle: FileHandle, from process: Process, interval: Int) {
        // Parse bounded lines off the UI thread. Await each update rather than
        // accumulating a queue of reports when the window is busy.
        worker = Task.detached { [weak self] in
            defer { try? handle.close() }
            var reader = ReportReader()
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
    }

    private func clear(_ label: String, _ message: String) {
        ready = false
        status = label
        detail = message
        metrics = []
        history = []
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
