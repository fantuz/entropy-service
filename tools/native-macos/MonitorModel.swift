import Foundation

struct Metric: Identifiable {
    let label: String
    let value: String
    var id: String { label }
}

// A port is the only part of the destination supplied by the user.
struct MonitorSettings {
    static let frameBytes = 1 << 20
    let role: String
    let port: UInt16
    let interval: Int

    init?(role: String, port: String, interval: Int) {
        guard role == "server" || role == "client",
              [1, 2, 5].contains(interval),
              (1...5).contains(port.utf8.count),
              port.utf8.allSatisfy({ (48...57).contains($0) }),
              let number = UInt16(port), number > 0 else { return nil }
        self.role = role
        self.port = number
        self.interval = interval
    }

    private var address: String { "127.0.0.1:\(port)" }
    var webURL: URL? { URL(string: "http://\(address)/") }

    var arguments: [String] {
        if role == "server" {
            // Combine the routes on a single loopback socket. No additional
            // private port, certificates, or optional hardware are needed.
            return ["-device=macos-csprng", "-http=\(address)", "-private-http=",
                    "-enable-https=false", "-enable-lab=false", "-on-reseed-failure=stop"]
        }
        // The WebSocket handshake rejects redirects. Keep stdout strictly
        // statistics-only, with no raw output file or waterfall prefixes.
        return ["-mode=push", "-wsurl=ws://\(address)/stream", "-slice=\(Self.frameBytes)",
                "-refresh=\(interval)s", "-analysis-interval=0", "-headless", "-report=-"]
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
    }

    static func report(_ record: Data) throws -> Reading? {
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
        guard sample.frame_bytes == MonitorSettings.frameBytes,
              sample.sample_bytes == sample.frame_bytes,
              sample.received_bytes >= UInt64(sample.frame_bytes), sample.analysed_samples > 0,
              sample.elapsed_ms > 0, sample.receive_wait_ms >= 0,
              (0...8).contains(sample.shannon_bits_per_byte),
              ["OK", "WARN"].contains(sample.shannon_assessment)
        else { throw MonitorError.invalidResponse }
        let received = Double(sample.received_bytes)
        let rate = received * 1000 / sample.elapsed_ms
        guard rate.isFinite else { throw MonitorError.invalidResponse }
        let mib = Double(1 << 20)
        return Reading(ready: true, status: "Receiving",
                       detail: "Receiving 1 MiB frames over the local WebSocket.",
                       metrics: [
                        Metric(label: "Throughput", value: String(format: "%.2f MiB/s", rate / mib)),
                        Metric(label: "Received", value: String(format: "%.1f MiB", received / mib)),
                        Metric(label: "Samples", value: String(sample.analysed_samples)),
                        Metric(label: "Shannon", value: String(format: "%.6f bits/B", sample.shannon_bits_per_byte)),
                        Metric(label: "Assessment", value: sample.shannon_assessment),
                        Metric(label: "Receive wait", value: String(format: "%.1f ms", sample.receive_wait_ms))
                       ], point: rate)
    }
}

// FileHandle.bytes.lines would accumulate a whole unterminated line.
struct ReportReader {
    private var record = Data()

    mutating func append(_ byte: UInt8) throws -> Reading? {
        if byte == 10 {
            defer { record.removeAll(keepingCapacity: true) }
            return try Reading.report(record)
        }
        guard record.count < Reading.limit else { throw MonitorError.tooLarge }
        record.append(byte)
        return nil
    }
}
