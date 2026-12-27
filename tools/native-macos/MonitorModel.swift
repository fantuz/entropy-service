import Foundation

struct Metric: Identifiable {
    let label: String
    let value: String
    var id: String { label }
}

// The port and interval are the quick settings of the local monitor. Every
// other option of the helper can be changed through `overrides`, keyed by
// option name. With no override the arguments are those of the fixed local
// profile: loopback only, the macOS source, no HTTPS and no LAB routes.
struct MonitorSettings {
    static let frameBytes = 1 << 20
    static let largestFrame = 32 << 20
    let role: String
    let port: UInt16
    let interval: Int
    let overrides: [String: String]
    // Ask the client for the first bytes of each sample, for the waterfall.
    let waterfall: Bool

    init?(role: String, port: String, interval: Int, overrides: [String: String] = [:], waterfall: Bool = false) {
        guard role == "server" || role == "client",
              [1, 2, 5].contains(interval),
              (1...5).contains(port.utf8.count),
              port.utf8.allSatisfy({ (48...57).contains($0) }),
              let number = UInt16(port), number > 0,
              overrides.count <= 128,
              overrides.allSatisfy({ OptionCatalog.acceptable($0.key, $0.value, role: role) })
        else { return nil }
        self.role = role
        self.port = number
        self.interval = interval
        self.overrides = overrides
        self.waterfall = waterfall && role == "client"
    }

    private var address: String { "127.0.0.1:\(port)" }

    // The options passed when nothing is changed, in the order they are
    // passed. Combine the server routes on a single loopback socket: no
    // additional private port, certificates or optional hardware are needed.
    var profile: [(String, String)] {
        if role == "server" {
            return [("device", "macos-csprng"), ("http", address), ("private-http", ""),
                    ("enable-https", "false"), ("enable-lab", "false"), ("on-reseed-failure", "stop")]
        }
        return [("mode", "push"), ("wsurl", "ws://\(address)/stream"), ("slice", String(Self.frameBytes)),
                ("refresh", "\(interval)s"), ("analysis-interval", "0")]
    }

    // The WebSocket handshake rejects redirects. Keep stdout strictly
    // statistics-only, with no raw output file. Waterfall prefixes are sent
    // only when the user turned the waterfall on. None of these is ever
    // taken from `overrides`.
    private var fixed: [String] {
        guard role == "client" else { return [] }
        return ["-headless", "-report=-"] + (waterfall ? ["-report-waterfall"] : [])
    }

    var profileValues: [String: String] {
        var values: [String: String] = [:]
        for (name, value) in profile { values[name] = value }
        return values
    }

    var custom: Bool { !overrides.isEmpty }

    func value(_ name: String) -> String? {
        overrides[name] ?? profileValues[name]
    }

    var arguments: [String] {
        var list: [String] = []
        var used = Set<String>()
        for (name, value) in profile {
            used.insert(name)
            list.append("-\(name)=\(overrides[name] ?? value)")
        }
        list.append(contentsOf: fixed)
        for name in overrides.keys.sorted() where !used.contains(name) {
            list.append("-\(name)=\(overrides[name] ?? "")")
        }
        return list
    }

    private var listen: ListenAddress? {
        value("http").flatMap { ListenAddress($0) }
    }

    // The client reads -url in pull mode and -wsurl otherwise. The helper's
    // own default applies to a URL that is neither changed nor in the profile.
    var endpoint: String {
        let pull = ["pull", "http"].contains(value("mode") ?? "")
        return pull ? (value("url") ?? "http://127.0.0.1:8080/v1/data/random") : (value("wsurl") ?? "")
    }

    // Where this window reads /live and /ready of its own server.
    var healthURL: URL? { role == "server" ? listen?.url : nil }

    // Where the same server offers its metrics: the private listener when
    // one is set, otherwise the combined loopback listener of the profile.
    var metricsURL: URL? {
        guard role == "server" else { return nil }
        let operational = value("private-http") ?? ""
        let base = operational.isEmpty ? listen?.url : ListenAddress(operational)?.url
        return base?.appendingPathComponent("metrics")
    }

    var webURL: URL? { role == "server" ? listen?.url : EndpointOrigin.web(endpoint) }

    var target: String {
        if role == "client" { return EndpointOrigin.label(endpoint) }
        return listen.map { "\($0.host) on port \($0.port)" } ?? "the server"
    }

    // Why these settings cannot be started, or nil.
    var problem: String? {
        if role == "server" {
            return listen == nil
                ? "Use a fixed HTTP address such as 127.0.0.1:8080 so this window can check the server." : nil
        }
        if value("output") == "-" {
            return "Standard output is reserved for statistics. Choose a file for -output."
        }
        guard let size = Int(value("slice") ?? ""), (1...Self.largestFrame).contains(size) else {
            return "Use 1 to 33554432 bytes for -slice."
        }
        return nil
    }

    var frame: Int { Int(value("slice") ?? "") ?? Self.frameBytes }

    // How long to wait for the next report before showing "Waiting".
    var watchSeconds: Int {
        guard let seconds = GoDuration.seconds(value("refresh") ?? ""), seconds > 0 else { return interval }
        return min(3600, max(1, Int(seconds.rounded(.up))))
    }
}

enum MonitorError: Error {
    case invalidResponse
    case tooLarge
}

struct Reading {
    static let limit = 64 * 1024
    let ready: Bool
    let status: String
    let detail: String
    let metrics: [Metric]
    let point: Double
    // The first bytes of this sample, present only when the waterfall is on.
    var row: [UInt8]? = nil

    private struct Live: Decodable { let status: String }
    private struct Health: Decodable {
        let ready, generation_allowed: Bool
        let status, seed_state, on_reseed_failure, rng_drbg, rng_source: String
        let reseed_age_ms, reseed_failures_total: UInt64

        // Avoid displaying arbitrary paths, identifiers or errors from a
        // different service answering on the selected port.
        var source: String {
            switch rng_source {
            case "macos-csprng", "macOS CSPRNG (crypto/rand)": return "macOS CSPRNG"
            case "/dev/urandom": return "OS CSPRNG"
            default: return "Other"
            }
        }

        var generator: String {
            switch rng_drbg {
            case "ChaCha20", "AES-256-CTR": return rng_drbg
            case "RDRAND (experimental; direct CPU)": return "RDRAND (lab)"
            default: return "Other"
            }
        }
    }

    static func health(live: Data, liveCode: Int, response: Data, code: Int) throws -> Reading {
        guard live.count <= limit, response.count <= limit else { throw MonitorError.tooLarge }
        let decoder = JSONDecoder()
        guard liveCode == 200, try decoder.decode(Live.self, from: live).status == "ok"
        else { throw MonitorError.invalidResponse }
        let info = try decoder.decode(Health.self, from: response)
        guard code == (info.ready ? 200 : 503),
              info.status == (info.ready ? "ok" : "degraded"),
              ["fresh", "failed", "stale"].contains(info.seed_state),
              ["stop", "continue"].contains(info.on_reseed_failure),
              !info.ready || (info.seed_state == "fresh" && info.generation_allowed),
              !info.generation_allowed || info.ready || info.on_reseed_failure == "continue"
        else { throw MonitorError.invalidResponse }
        let age = Double(info.reseed_age_ms) / 1000
        let detail = info.ready ? "The server is live and ready to generate data."
            : (info.generation_allowed ? "The server is degraded but its policy still allows generation."
                                       : "The server is live but generation is paused.")
        return Reading(ready: info.ready, status: info.ready ? "Ready" : "Degraded", detail: detail,
                       metrics: [
                        Metric(label: "Seed age", value: String(format: "%.1f s", age)),
                        Metric(label: "Generation", value: info.generation_allowed ? "Allowed" : "Paused"),
                        Metric(label: "Seed state", value: info.seed_state.capitalized),
                        Metric(label: "Failures", value: String(info.reseed_failures_total)),
                        Metric(label: "Generator", value: info.generator),
                        Metric(label: "Source", value: info.source)
                       ], point: age)
    }

    private struct Header: Decodable {
        let schema_version: Int
        let type: String
    }

    private struct Sample: Decodable {
        let received_bytes, analysed_samples: UInt64
        let frame_bytes, sample_bytes: Int
        let elapsed_ms, shannon_bits_per_byte, receive_wait_ms: Double
        let shannon_assessment: String
        let waterfall_prefix_base64: String?
    }

    // The fixed local profile expects whole 1 MiB frames, each analysed in
    // full. With changed options the frame size follows the server's limits
    // and the analysed prefix may be shorter than the frame.
    // A waterfall prefix is accepted only when this window asked for it.
    static func report(_ record: Data, frameBytes: Int = MonitorSettings.frameBytes,
                       custom: Bool = false, waterfall: Bool = false) throws -> Reading? {
        guard record.count <= limit else { throw MonitorError.tooLarge }
        let decoder = JSONDecoder()
        let header = try decoder.decode(Header.self, from: record)
        guard header.schema_version == 1 else { throw MonitorError.invalidResponse }
        switch header.type {
        case "run_start", "measurement_start", "run_summary": return nil
        case "sample": break
        default: throw MonitorError.invalidResponse
        }
        let sample = try decoder.decode(Sample.self, from: record)
        let expected = custom ? (1...MonitorSettings.largestFrame).contains(sample.frame_bytes)
                              : sample.frame_bytes == frameBytes
        let analysed = custom ? sample.sample_bytes >= 1 && sample.sample_bytes <= sample.frame_bytes
                              : sample.sample_bytes == sample.frame_bytes && sample.analysed_samples > 0
        guard expected, analysed,
              sample.received_bytes >= UInt64(sample.frame_bytes),
              sample.elapsed_ms > 0, sample.receive_wait_ms >= 0,
              (0...8).contains(sample.shannon_bits_per_byte),
              (custom ? ["OK", "WARN", "NO_SAMPLE"] : ["OK", "WARN"]).contains(sample.shannon_assessment)
        else { throw MonitorError.invalidResponse }
        var row: [UInt8]? = nil
        if let prefix = sample.waterfall_prefix_base64 {
            guard waterfall, let bytes = Waterfall.decode(prefix, sampleBytes: sample.sample_bytes)
            else { throw MonitorError.invalidResponse }
            row = bytes
        }
        let received = Double(sample.received_bytes)
        let rate = received * 1000 / sample.elapsed_ms
        guard rate.isFinite else { throw MonitorError.invalidResponse }
        let mib = Double(1 << 20)
        let frames = sample.frame_bytes % (1 << 20) == 0 ? "\(sample.frame_bytes >> 20) MiB"
                                                         : "\(sample.frame_bytes) byte"
        return Reading(ready: true, status: "Receiving",
                       detail: custom ? "Receiving \(frames) frames from the selected endpoint."
                                      : "Receiving 1 MiB frames over the local WebSocket.",
                       metrics: [
                        Metric(label: "Throughput", value: String(format: "%.2f MiB/s", rate / mib)),
                        Metric(label: "Received", value: String(format: "%.1f MiB", received / mib)),
                        Metric(label: "Samples", value: String(sample.analysed_samples)),
                        Metric(label: "Shannon", value: String(format: "%.6f bits/B", sample.shannon_bits_per_byte)),
                        Metric(label: "Assessment", value: sample.shannon_assessment == "NO_SAMPLE"
                               ? "No sample" : sample.shannon_assessment),
                        Metric(label: "Receive wait", value: String(format: "%.1f ms", sample.receive_wait_ms))
                       ], point: rate, row: row)
    }
}

// FileHandle.bytes.lines would accumulate a whole unterminated line.
struct ReportReader {
    private var record = Data()
    private let frameBytes: Int
    private let custom: Bool
    private let waterfall: Bool

    init(frameBytes: Int = MonitorSettings.frameBytes, custom: Bool = false, waterfall: Bool = false) {
        self.frameBytes = frameBytes
        self.custom = custom
        self.waterfall = waterfall
    }

    mutating func append(_ byte: UInt8) throws -> Reading? {
        if byte == 10 {
            defer { record.removeAll(keepingCapacity: true) }
            return try Reading.report(record, frameBytes: frameBytes, custom: custom, waterfall: waterfall)
        }
        guard record.count < Reading.limit else { throw MonitorError.tooLarge }
        record.append(byte)
        return nil
    }
}
