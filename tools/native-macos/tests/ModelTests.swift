import Foundation

@main
struct ModelTests {
    static func main() throws {
        checkOptions()
        try checkHealth()
        try checkReports()
    }

    static func checkOptions() {
        for bad in ["", "0", "00", "65536", "-1", "+80", "80 ", "1\n", "https://example.org",
                    "80/other", "80@host", "80?token=x", "80#test", "８０", "123456789"] {
            precondition(MonitorSettings(role: "server", port: bad, interval: 1) == nil)
        }
        precondition(MonitorSettings(role: "../other", port: "80", interval: 1) == nil)
        for bad in [-1, 0, 3, 4, 6, Int.max] {
            precondition(MonitorSettings(role: "client", port: "8080", interval: bad) == nil)
        }
        for port in ["1", "8080", "65535"] {
            let server = MonitorSettings(role: "server", port: port, interval: 1)!
            precondition(server.webURL?.absoluteString == "http://127.0.0.1:\(port)/")
            precondition(server.arguments == [
                "-device=macos-csprng", "-http=127.0.0.1:\(port)", "-private-http=",
                "-enable-https=false", "-enable-lab=false", "-on-reseed-failure=stop"
            ])
        }
        for seconds in [1, 2, 5] {
            let client = MonitorSettings(role: "client", port: "08080", interval: seconds)!
            precondition(client.webURL?.absoluteString == "http://127.0.0.1:8080/")
            precondition(client.arguments == [
                "-mode=push", "-wsurl=ws://127.0.0.1:8080/stream", "-slice=1048576",
                "-refresh=\(seconds)s", "-analysis-interval=0", "-headless", "-report=-"
            ])
        }
    }

    static func reject(_ operation: () throws -> Void) {
        do {
            try operation()
            preconditionFailure("Invalid input was accepted")
        } catch {}
    }

    static func checkHealth() throws {
        let live = Data(#"{"status":"ok"}"#.utf8)
        let good = """
        {"status":"ok","ready":true,"seed_state":"fresh","on_reseed_failure":"stop",
         "generation_allowed":true,"rng_drbg":"ChaCha20","rng_source":"macos-csprng",
         "reseed_age_ms":2500,"reseed_failures_total":2}
        """
        let degraded = """
        {"status":"degraded","ready":false,"seed_state":"failed","on_reseed_failure":"stop",
         "generation_allowed":false,"rng_drbg":"untrusted","rng_source":"untrusted",
         "reseed_age_ms":60001,"reseed_failures_total":3,"last_reseed_error":"untrusted"}
        """
        func read(_ body: String, _ status: Int) throws -> Reading {
            try Reading.health(live: live, liveCode: 200, response: Data(body.utf8), code: status)
        }
        let valid = try read(good, 200)
        precondition(valid.ready && valid.point == 2.5 && valid.metrics.count == 6)
        let failed = try read(degraded, 503)
        precondition(!failed.ready && failed.status == "Degraded")
        precondition(!failed.metrics.contains { $0.value.contains("untrusted") })
        precondition(failed.metrics.contains { $0.label == "Generation" && $0.value == "Paused" })
        let permissive = degraded.replacingOccurrences(of: "stop", with: "continue")
            .replacingOccurrences(of: "allowed\":false", with: "allowed\":true")
        let stillServing = try read(permissive, 503)
        precondition(!stillServing.ready)
        precondition(stillServing.metrics.contains { $0.label == "Generation" && $0.value == "Allowed" })
        reject { _ = try read(degraded, 200) }
        reject { _ = try read(good, 503) }
        reject { _ = try read(good, 302) }
        reject { _ = try read("{}", 200) }
        reject { _ = try read(good + String(repeating: " ", count: Reading.limit), 200) }
        reject { _ = try Reading.health(live: live, liveCode: 401, response: Data(good.utf8), code: 200) }
        reject { _ = try read(good.replacingOccurrences(of: "fresh", with: "stale"), 200) }
        let recovered = try read(good, 200)
        precondition(recovered.ready)
    }

    static func checkReports() throws {
        let start = #"{"schema_version":1,"type":"run_start"}"#
        let measurement = #"{"schema_version":1,"type":"measurement_start"}"#
        let summary = #"{"schema_version":1,"type":"run_summary"}"#
        let sample = """
        {"schema_version":1,"type":"sample","elapsed_ms":4000,"received_bytes":2097152,
        "analysed_samples":2,"frame_bytes":1048576,"sample_bytes":1048576,
        "shannon_bits_per_byte":7.999,"shannon_assessment":"OK","receive_wait_ms":990}
        """.replacingOccurrences(of: "\n", with: "")
        var reader = ReportReader()
        var readings: [Reading] = []
        let stream = [start, measurement, sample, summary, ""].joined(separator: "\n")
        for byte in stream.utf8 {
            if let result = try reader.append(byte) { readings.append(result) }
        }
        precondition(readings.count == 1 && readings[0].point == 524288)
        precondition(readings[0].metrics.count == 6)
        let warning = try Reading.report(Data(sample.replacingOccurrences(of: "OK", with: "WARN").utf8))
        precondition(warning?.metrics.contains(where: { $0.value == "WARN" }) == true)
        for bad in ["{}", "partial", #"{"schema_version":1,"type":"unknown"}"#,
                    sample.replacingOccurrences(of: "4000", with: "0"),
                    sample.replacingOccurrences(of: "1048576", with: "1048575"),
                    sample.replacingOccurrences(of: "7.999", with: "9"),
                    sample.replacingOccurrences(of: "OK", with: "other"),
                    sample.replacingOccurrences(of: "version\":1", with: "version\":2")] {
            reject { _ = try Reading.report(Data(bad.utf8)) }
        }
        // Accept exactly the line budget. Reject one byte over even if the
        // sender never supplies a newline.
        for byte in start.utf8 { _ = try reader.append(byte) }
        for _ in start.utf8.count..<Reading.limit { _ = try reader.append(32) }
        _ = try reader.append(10)
        for _ in 0..<Reading.limit { _ = try reader.append(32) }
        reject { _ = try reader.append(32) }
    }
}
