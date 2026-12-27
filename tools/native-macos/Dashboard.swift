import Foundation

// A bounded read of the server's Prometheus text exposition. Only plain
// series without labels are kept; that covers every figure shown here.
struct MetricsScrape: Equatable {
    static let limit = 128 * 1024
    static let lineLimit = 4096
    static let lines = 1024
    static let series = 256

    let values: [String: Double]

    static func parse(_ data: Data) throws -> MetricsScrape {
        guard data.count <= limit else { throw MonitorError.tooLarge }
        guard let text = String(data: data, encoding: .utf8) else { throw MonitorError.invalidResponse }
        var values: [String: Double] = [:]
        var count = 0
        for raw in text.split(separator: "\n", omittingEmptySubsequences: true) {
            count += 1
            guard count <= lines, raw.utf8.count <= lineLimit else { throw MonitorError.tooLarge }
            // Comments carry HELP and TYPE. A labelled series is not shown.
            if raw.hasPrefix("#") || raw.contains("{") { continue }
            let parts = raw.split(separator: " ", omittingEmptySubsequences: true)
            // "name value" with an optional timestamp.
            guard parts.count == 2 || parts.count == 3, validName(parts[0]),
                  let value = Double(parts[1]), values[String(parts[0])] == nil,
                  values.count < series else { throw MonitorError.invalidResponse }
            if value.isFinite { values[String(parts[0])] = value }
        }
        guard !values.isEmpty else { throw MonitorError.invalidResponse }
        return MetricsScrape(values: values)
    }

    private static func validName(_ name: Substring) -> Bool {
        guard let first = name.utf8.first, name.utf8.count <= 128, !(48...57).contains(first) else { return false }
        return name.utf8.allSatisfy { byte in
            (48...57).contains(byte) || (97...122).contains(byte) || (65...90).contains(byte) || byte == 95 || byte == 58
        }
    }

    static func bytes(_ value: Double) -> String {
        let units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"]
        var amount = max(0, value)
        var unit = 0
        while amount >= 1024, unit < units.count - 1 {
            amount /= 1024
            unit += 1
        }
        return unit == 0 ? String(format: "%.0f B", amount) : String(format: "%.1f %@", amount, units[unit])
    }

    private static func whole(_ value: Double) -> String {
        value >= 0 && value < 9e15 ? String(Int64(value.rounded())) : "—"
    }

    private func count(_ name: String) -> String? {
        values[name].map(Self.whole)
    }

    private func share(_ active: String, _ limit: String) -> String? {
        guard let used = values[active] else { return nil }
        guard let most = values[limit], most > 0 else { return Self.whole(used) }
        return Self.whole(used) + " of " + Self.whole(most)
    }

    // The figures of the activity panel, in display order. A figure whose
    // series is absent is left out, never shown as zero.
    func tiles() -> [Metric] {
        var tiles: [Metric] = []
        func add(_ label: String, _ value: String?) {
            if let value { tiles.append(Metric(label: label, value: value)) }
        }
        add("Generated", values["rng_bytes_generated_total"].map(Self.bytes))
        add("Peak rate", values["rng_generation_peak_bytes_per_second"].map { Self.bytes($0) + "/s" })
        add("Reseeds", count("rng_reseeds_total"))
        add("HTTP requests", count("http_requests_total"))
        add("WebSocket payloads", count("wss_payloads_total"))
        add("WebSocket clients", share("ws_connections_active", "ws_connections_limit"))
        let refusals = ["http_generation_rejected_requests_total", "http_generation_rejected_memory_total",
                        "http_generation_rejected_size_total", "ws_rejected_connections_total",
                        "ws_rejected_memory_total", "ws_rejected_size_total", "tcp_connections_rejected_total"]
        let known = refusals.compactMap { values[$0] }
        add("Refused", known.isEmpty ? nil : Self.whole(known.reduce(0, +)))
        add("HTTPS", values["rng_https_enabled"].map { $0 == 1 ? "On" : "Off" })
        return tiles
    }
}

// The newest waterfall rows of a client session. Each row is the first
// bytes of one analysed sample, as reported by the client on request. Rows
// live only in memory and are dropped when the session ends.
struct Waterfall: Equatable {
    static let rowBytes = 256
    static let rows = 96
    // Base64 text of rowBytes bytes.
    static let encodedLimit = 344

    private(set) var lines: [[UInt8]] = []
    private(set) var histogram = [Int](repeating: 0, count: 256)

    mutating func append(_ row: [UInt8]) {
        guard !row.isEmpty, row.count <= Self.rowBytes else { return }
        lines.append(row)
        for byte in row { histogram[Int(byte)] += 1 }
        if lines.count > Self.rows {
            for byte in lines.removeFirst() { histogram[Int(byte)] -= 1 }
        }
    }

    static func decode(_ text: String, sampleBytes: Int) -> [UInt8]? {
        guard text.utf8.count <= encodedLimit, let data = Data(base64Encoded: text), !data.isEmpty,
              data.count <= min(rowBytes, sampleBytes) else { return nil }
        return [UInt8](data)
    }
}
