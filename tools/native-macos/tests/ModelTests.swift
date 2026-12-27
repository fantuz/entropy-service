import Foundation

@main
struct ModelTests {
    static func main() throws {
        checkOptions()
        checkCatalog()
        checkChangedOptions()
        try checkActivity()
        try checkWaterfall()
        try checkHealth()
        try checkReports()
    }

    static let help = [
        "Entropy Server",
        "Usage: entropy-server [options]",
        "Millisecond flags use plain integer milliseconds, e.g. 1000 (no unit suffix).",
        "  entropy-server [options]",
        "  -buffer-reseed int",
        "    \tBytes supplied to each root reseed (32-1048576) (default 256)",
        "  -cert-file string",
        "    \tTLS certificate chain PEM file (provision your own; see generate-cert -help) (default \"cert.pem\")",
        "  -cookie",
        "    \tremember HTTP byte/word preferences",
        "    \tin Secure, HttpOnly cookies",
        "  -describe-json",
        "    \tprint validated requested configuration as JSON and exit",
        "  -enable-https",
        "    \tEnable the HTTPS listener (default true)",
        "  -future-option string",
        "    \tAn option added after this window was written (default \"a \\\"quoted\\\" value\")",
        "  -http string",
        "    \tHTTP listen address (default \":8080\")",
        "  -on-reseed-failure value",
        "    \tReseed failure policy: stop (default) pauses generation; continue permits old-state output",
        "  -shannon-threshold float",
        "    \tthreshold in bits per byte (default 7.999)",
        "  -source-timeout duration",
        "    \tSource read timeout (1ms..5m) (default 3s)",
        "  -cookie",
        "    \ta repeated name is ignored",
        "  -three words here",
        "    \tnot an option line",
        "  --double string",
        "    \tnot an option name",
        ""
    ].joined(separator: "\n")

    static func checkCatalog() {
        let options = CLIOption.parse(help: help)
        precondition(options.map(\.name) == ["buffer-reseed", "cert-file", "cookie", "describe-json", "enable-https",
                                              "future-option", "http", "on-reseed-failure", "shannon-threshold",
                                              "source-timeout"])
        func option(_ name: String) -> CLIOption { options.first { $0.name == name }! }
        precondition(option("buffer-reseed").kind == .integer && option("buffer-reseed").fallback == "256")
        precondition(option("buffer-reseed").usage == "Bytes supplied to each root reseed (32-1048576)")
        precondition(option("cert-file").kind == .text && option("cert-file").fallback == "cert.pem")
        precondition(option("cert-file").usage.hasSuffix("see generate-cert -help)"))
        precondition(option("cookie").kind == .toggle && option("cookie").fallback.isEmpty)
        precondition(option("cookie").usage == "remember HTTP byte/word preferences in Secure, HttpOnly cookies")
        precondition(option("enable-https").fallback == "true")
        precondition(option("future-option").fallback == "a \"quoted\" value")
        precondition(option("http").fallback == ":8080")
        precondition(option("on-reseed-failure").kind == .text && option("on-reseed-failure").fallback.isEmpty)
        precondition(option("on-reseed-failure").usage.contains("stop (default) pauses"))
        precondition(option("shannon-threshold").kind == .number && option("shannon-threshold").fallback == "7.999")
        precondition(option("source-timeout").kind == .duration && option("source-timeout").fallback == "3s")
        precondition(CLIOption.parse(help: "").isEmpty && CLIOption.parse(help: "no options here\n").isEmpty)
        precondition(CLIOption.parse(help: help + String(repeating: " ", count: CLIOption.helpLimit)).isEmpty)
        for bad in ["", "-x", "a b", "a=b", "é", String(repeating: "a", count: 65)] {
            precondition(!CLIOption.validName(bad))
        }

        let profile = MonitorSettings(role: "server", port: "9000", interval: 1)!.profileValues
        let entries = OptionCatalog.entries(role: "server", options: options, profile: profile)
        func entry(_ name: String) -> OptionEntry { entries.first { $0.option.name == name }! }
        precondition(entries.count == options.count)
        // The local profile replaces the helper's defaults; a default stated
        // in words and an absent boolean default are filled in.
        precondition(entry("http").base == "127.0.0.1:9000" && entry("enable-https").base == "false")
        precondition(entry("on-reseed-failure").base == "stop" && entry("on-reseed-failure").choices == ["stop", "continue"])
        precondition(entry("cookie").base == "false" && entry("buffer-reseed").base == "256")
        precondition(entry("cert-file").path == .open && entry("http").path == .none)
        precondition(entry("describe-json").locked != nil && entry("describe-json").group == "Set by this window")
        // An option this window has never heard of is still listed and editable.
        precondition(entry("future-option").locked == nil && entry("future-option").group == "Other")
        precondition(entries.first?.group == "Listeners and TLS" && entries.last?.option.name == "describe-json")
        for name in ["headless", "report", "report-waterfall", "describe-json", "waterfall", "writeout"] {
            precondition(OptionCatalog.locked(name, role: "client") != nil)
        }
        precondition(OptionCatalog.group("dashboard", role: "client") == "Not used in this window")
        precondition(OptionCatalog.locked("wsurl", role: "client") == nil && OptionCatalog.locked("debug", role: "server") == nil)
        precondition(OptionCatalog.mentioned(role: "server").contains("lab-sources"))
        precondition(!OptionCatalog.mentioned(role: "server").contains("wsurl"))

        precondition(OptionCatalog.mayPersist("wsurl", "wss://example.org/stream"))
        precondition(!OptionCatalog.mayPersist("wsurl", "wss://user:secret@example.org/stream"))
        precondition(!OptionCatalog.mayPersist("url", "https://example.org/v1/data/random?token=secret"))
        precondition(OptionCatalog.mayPersist("trusted-hosts", "a@b"))
        precondition(!OptionCatalog.acceptable("http", "127.0.0.1:1\n-debug", role: "server"))
        precondition(!OptionCatalog.acceptable("http", String(repeating: "1", count: 4097), role: "server"))
        precondition(!OptionCatalog.acceptable("-http", ":1", role: "server"))

        for (text, seconds) in [("0", 0.0), ("0s", 0.0), ("250ms", 0.25), ("1.5s", 1.5), ("1m30s", 90.0),
                                ("2h", 7200.0), ("5µs", 0.000005), ("10us", 0.00001)] {
            precondition(abs((GoDuration.seconds(text) ?? -1) - seconds) < 1e-9)
        }
        for bad in ["", "s", "1", "1x", "1s2", "-1s", "１s", "1 s"] {
            precondition(GoDuration.seconds(bad) == nil)
        }

        for (value, host, port) in [(":8080", "127.0.0.1", 8080), ("0.0.0.0:9", "127.0.0.1", 9),
                                    ("localhost:65535", "127.0.0.1", 65535), ("[::]:8443", "[::1]", 8443),
                                    ("[::1]:80", "[::1]", 80), ("192.0.2.5:8080", "192.0.2.5", 8080),
                                    ("entropy.example.test:1", "entropy.example.test", 1)] {
            let address = ListenAddress(value)!
            precondition(address.host == host && Int(address.port) == port)
            precondition(address.url?.absoluteString == "http://\(host):\(port)/")
        }
        for bad in ["", "8080", ":0", ":65536", ":", "host:", "::1:80", "a b:80", "host/path:80", "user@host:80",
                    "[::1:80", ":80 ", ":-1", "http://127.0.0.1:80"] {
            precondition(ListenAddress(bad) == nil)
        }

        precondition(EndpointOrigin.web("wss://user:secret@example.org:8443/stream?token=x#y")?.absoluteString
                     == "https://example.org:8443/")
        precondition(EndpointOrigin.web("ws://127.0.0.1:8080/stream")?.absoluteString == "http://127.0.0.1:8080/")
        precondition(EndpointOrigin.web("https://example.org/v1/data/random")?.absoluteString == "https://example.org/")
        for bad in ["", "example.org", "ftp://example.org/", "file:///etc/hosts", "ws:///stream"] {
            precondition(EndpointOrigin.web(bad) == nil)
        }
        precondition(EndpointOrigin.label("wss://user:secret@example.org:8443/stream") == "example.org on port 8443")
        precondition(!EndpointOrigin.label("not a url").contains("not a url"))

        let refusal = HelperAnswer(code: 1, text: "\n entropy-client 2026/12/27 03:39:50 slice must be between 1 and 33554432 bytes\nUsage\n")
        precondition(refusal.reason == "slice must be between 1 and 33554432 bytes")
        precondition(HelperAnswer(code: 2, text: "flag provided but not defined: -x\nUsage").reason
                     == "flag provided but not defined: -x")
        precondition(HelperAnswer(code: 2, text: "bad\u{1B}[31m value").reason == "bad[31m value")
        precondition(HelperAnswer(code: 2, text: String(repeating: "x", count: 900)).reason?.count == 240)
        precondition(HelperAnswer(code: 2, text: " \n\n").reason == nil)
    }

    static func checkActivity() throws {
        let text = [
            "# HELP rng_bytes_generated_total Bytes generated.",
            "# TYPE rng_bytes_generated_total counter",
            "rng_bytes_generated_total 3.221225472e+09",
            "rng_generation_peak_bytes_per_second 1048576",
            "rng_reseeds_total 7",
            "http_requests_total 42 1766840000000",
            "wss_payloads_total 9",
            "ws_connections_active 2",
            "ws_connections_limit 64",
            "tcp_connections_active{boundary=\"public\"} 3",
            "http_generation_rejected_size_total 1",
            "ws_rejected_connections_total 2",
            "rng_https_enabled 1",
            "rng_reseed_age_seconds NaN",
            "build_info{version=\"2.17.0\",note=\"a b c\"} 1",
            ""
        ].joined(separator: "\n")
        let scrape = try MetricsScrape.parse(Data(text.utf8))
        precondition(scrape.values["rng_reseeds_total"] == 7 && scrape.values["http_requests_total"] == 42)
        // A labelled series and a value that is not a finite number are left out.
        precondition(scrape.values["build_info"] == nil && scrape.values["rng_reseed_age_seconds"] == nil)
        let tiles = scrape.tiles()
        func tile(_ label: String) -> String? { tiles.first { $0.label == label }?.value }
        precondition(tiles.map(\.label) == ["Generated", "Peak rate", "Reseeds", "HTTP requests", "WebSocket payloads",
                                            "WebSocket clients", "Refused", "HTTPS"])
        precondition(tile("Generated") == "3.0 GiB" && tile("Peak rate") == "1.0 MiB/s")
        precondition(tile("WebSocket clients") == "2 of 64" && tile("TCP connections") == nil)
        precondition(tile("Refused") == "3" && tile("HTTPS") == "On" && tile("Reseeds") == "7")
        // An absent series is left out, never shown as zero.
        let few = try MetricsScrape.parse(Data("rng_reseeds_total 1\n".utf8)).tiles()
        precondition(few.map(\.label) == ["Reseeds"])
        for (value, shown) in [(0.0, "0 B"), (1023, "1023 B"), (1024, "1.0 KiB"), (1536, "1.5 KiB"),
                               (1_073_741_824, "1.0 GiB"), (-5, "0 B")] {
            precondition(MetricsScrape.bytes(value) == shown)
        }
        for bad in ["", "# only a comment\n", "name\n", "name 1 2 3\n", "1name 1\n", "na-me 1\n", "name one\n",
                    "name 1\nname 2\n", "name{a=\"b\"} 1\n", String(repeating: "a", count: 129) + " 1\n"] {
            reject { _ = try MetricsScrape.parse(Data(bad.utf8)) }
        }
        reject { _ = try MetricsScrape.parse(Data(repeating: 32, count: MetricsScrape.limit + 1)) }
        reject { _ = try MetricsScrape.parse(Data(("a 1\n" + String(repeating: "b", count: 4097) + " 1\n").utf8)) }
        reject { _ = try MetricsScrape.parse(Data((0...1024).map { "m\($0) 1" }.joined(separator: "\n").utf8)) }
        reject { _ = try MetricsScrape.parse(Data([0xFF, 0xFE, 0x0A])) }

        // Metrics follow the private listener when one is set.
        let combined = MonitorSettings(role: "server", port: "8080", interval: 1)!
        precondition(combined.metricsURL?.absoluteString == "http://127.0.0.1:8080/metrics")
        let split = MonitorSettings(role: "server", port: "8080", interval: 1, overrides: ["private-http": "127.0.0.1:6061"])!
        precondition(split.metricsURL?.absoluteString == "http://127.0.0.1:6061/metrics")
        precondition(split.healthURL?.absoluteString == "http://127.0.0.1:8080/")
        precondition(MonitorSettings(role: "server", port: "8080", interval: 1, overrides: ["private-http": "nowhere"])!.metricsURL == nil)
        precondition(MonitorSettings(role: "client", port: "8080", interval: 1)!.metricsURL == nil)
    }

    static func checkWaterfall() throws {
        var fall = Waterfall()
        fall.append([])
        fall.append([UInt8](repeating: 1, count: Waterfall.rowBytes + 1))
        precondition(fall.lines.isEmpty && fall.histogram.reduce(0, +) == 0)
        for index in 0..<(Waterfall.rows + 5) {
            fall.append([UInt8](repeating: UInt8(index % 256), count: Waterfall.rowBytes))
        }
        // Only the newest rows are kept, and the histogram counts exactly them.
        precondition(fall.lines.count == Waterfall.rows && fall.lines.first?.first == 5)
        precondition(fall.histogram.reduce(0, +) == Waterfall.rows * Waterfall.rowBytes)
        precondition(fall.histogram[0] == 0 && fall.histogram[5] == Waterfall.rowBytes && fall.histogram[100] == Waterfall.rowBytes)

        let full = Data((0..<256).map { UInt8($0) }).base64EncodedString()
        precondition(full.utf8.count == Waterfall.encodedLimit)
        precondition(Waterfall.decode(full, sampleBytes: 1 << 20)?.count == 256)
        precondition(Waterfall.decode(full, sampleBytes: 255) == nil)
        precondition(Waterfall.decode(Data(count: 257).base64EncodedString(), sampleBytes: 1 << 20) == nil)
        precondition(Waterfall.decode("not base64!", sampleBytes: 1 << 20) == nil && Waterfall.decode("", sampleBytes: 16) == nil)

        // The client is asked for sample bytes only when the user turned the waterfall on.
        let plain = MonitorSettings(role: "client", port: "8080", interval: 1)!
        let shown = MonitorSettings(role: "client", port: "8080", interval: 1, waterfall: true)!
        precondition(!plain.arguments.contains("-report-waterfall") && !plain.waterfall)
        precondition(shown.arguments == plain.arguments + ["-report-waterfall"] && shown.waterfall && !shown.custom)
        precondition(!MonitorSettings(role: "server", port: "8080", interval: 1, waterfall: true)!.waterfall)
        precondition(MonitorSettings(role: "client", port: "8080", interval: 1, overrides: ["report-waterfall": "true"]) == nil)

        let sample = """
        {"schema_version":1,"type":"sample","elapsed_ms":4000,"received_bytes":2097152,
        "analysed_samples":2,"frame_bytes":1048576,"sample_bytes":1048576,
        "shannon_bits_per_byte":7.999,"shannon_assessment":"OK","receive_wait_ms":2.5,
        "waterfall_prefix_base64":"\(full)"}
        """.replacingOccurrences(of: "\n", with: "")
        let reading = try Reading.report(Data(sample.utf8), waterfall: true)
        precondition(reading?.row?.count == 256 && reading?.row?[255] == 255)
        // Sample bytes that were not asked for are refused, not ignored.
        reject { _ = try Reading.report(Data(sample.utf8)) }
        let long = sample.replacingOccurrences(of: full, with: Data(count: 257).base64EncodedString())
        reject { _ = try Reading.report(Data(long.utf8), waterfall: true) }
        var reader = ReportReader(waterfall: true)
        var rows = 0
        for byte in (sample + "\n").utf8 {
            if try reader.append(byte)?.row != nil { rows += 1 }
        }
        precondition(rows == 1)
        // With changed options a record without an analysed sample is a reading, not an error.
        let idle = sample.replacingOccurrences(of: "\"shannon_assessment\":\"OK\"", with: "\"shannon_assessment\":\"NO_SAMPLE\"")
            .replacingOccurrences(of: ",\"waterfall_prefix_base64\":\"\(full)\"", with: "")
        reject { _ = try Reading.report(Data(idle.utf8)) }
        let unsampled = try Reading.report(Data(idle.utf8), custom: true)
        precondition(unsampled?.metrics.first { $0.label == "Assessment" }?.value == "No sample" && unsampled?.row == nil)
    }

    static func checkChangedOptions() {
        let tuned = MonitorSettings(role: "server", port: "8080", interval: 2, overrides: [
            "http": ":9000", "enable-https": "true", "cert-file": "/Users/me/tls/cert.pem", "drbg": "chacha20"
        ])!
        // Profile options keep their position; other changes follow by name.
        precondition(tuned.arguments == [
            "-device=macos-csprng", "-http=:9000", "-private-http=", "-enable-https=true", "-enable-lab=false",
            "-on-reseed-failure=stop", "-cert-file=/Users/me/tls/cert.pem", "-drbg=chacha20"
        ])
        precondition(tuned.custom && tuned.problem == nil && tuned.target == "127.0.0.1 on port 9000")
        precondition(tuned.healthURL?.absoluteString == "http://127.0.0.1:9000/" && tuned.webURL == tuned.healthURL)
        let unmonitored = MonitorSettings(role: "server", port: "8080", interval: 1, overrides: ["http": ":0"])!
        precondition(unmonitored.problem != nil && unmonitored.healthURL == nil)
        let plain = MonitorSettings(role: "server", port: "8080", interval: 1)!
        precondition(!plain.custom && plain.problem == nil && plain.healthURL?.absoluteString == "http://127.0.0.1:8080/")

        // Options this window sets itself can never be supplied as a change.
        for (name, value) in [("headless", "false"), ("report", "/tmp/report.jsonl"), ("report-waterfall", "false"),
                              ("describe-json", "true"), ("dashboard", "true"), ("wsurl", "ws://h/\u{0}")] {
            precondition(MonitorSettings(role: "client", port: "8080", interval: 1, overrides: [name: value]) == nil)
        }
        precondition(MonitorSettings(role: "server", port: "8080", interval: 1, overrides: ["describe-json": "true"]) == nil)

        let remote = MonitorSettings(role: "client", port: "8080", interval: 5, overrides: [
            "wsurl": "wss://entropy.example.test:8443/stream", "slice": "4096", "refresh": "250ms", "retries": "3"
        ])!
        precondition(remote.arguments == [
            "-mode=push", "-wsurl=wss://entropy.example.test:8443/stream", "-slice=4096", "-refresh=250ms",
            "-analysis-interval=0", "-headless", "-report=-", "-retries=3"
        ])
        precondition(remote.frame == 4096 && remote.watchSeconds == 1 && remote.problem == nil)
        precondition(remote.webURL?.absoluteString == "https://entropy.example.test:8443/")
        precondition(remote.target == "entropy.example.test on port 8443" && remote.healthURL == nil)
        let pull = MonitorSettings(role: "client", port: "8080", interval: 1, overrides: [
            "mode": "pull", "url": "https://entropy.example.test/v1/data/random", "refresh": "90s"
        ])!
        precondition(pull.endpoint == "https://entropy.example.test/v1/data/random" && pull.watchSeconds == 90)
        precondition(pull.webURL?.absoluteString == "https://entropy.example.test/")
        let local = MonitorSettings(role: "client", port: "8080", interval: 5)!
        precondition(local.frame == MonitorSettings.frameBytes && local.watchSeconds == 5 && !local.custom)
        for (name, value) in [("output", "-"), ("slice", "0"), ("slice", "many"), ("slice", "33554433")] {
            precondition(MonitorSettings(role: "client", port: "8080", interval: 1, overrides: [name: value])?.problem != nil)
        }
        precondition(MonitorSettings(role: "client", port: "8080", interval: 1, overrides: ["output": "/tmp/sample.bin"])?.problem == nil)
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
        // With changed options the frame follows the server's limits and the
        // analysed prefix may be shorter. The fixed profile stays exact.
        let partial = sample.replacingOccurrences(of: "\"frame_bytes\":1048576,\"sample_bytes\":1048576",
                                                  with: "\"frame_bytes\":4096,\"sample_bytes\":2048")
            .replacingOccurrences(of: "\"analysed_samples\":2", with: "\"analysed_samples\":0")
        precondition(partial != sample)
        reject { _ = try Reading.report(Data(partial.utf8)) }
        reject { _ = try Reading.report(Data(partial.utf8), frameBytes: 4096) }
        let custom = try Reading.report(Data(partial.utf8), frameBytes: 4096, custom: true)
        precondition(custom?.detail == "Receiving 4096 byte frames from the selected endpoint.")
        for bad in [partial.replacingOccurrences(of: "\"sample_bytes\":2048", with: "\"sample_bytes\":0"),
                    partial.replacingOccurrences(of: "\"sample_bytes\":2048", with: "\"sample_bytes\":4097"),
                    partial.replacingOccurrences(of: "\"frame_bytes\":4096", with: "\"frame_bytes\":0"),
                    partial.replacingOccurrences(of: "\"frame_bytes\":4096", with: "\"frame_bytes\":33554433")] {
            reject { _ = try Reading.report(Data(bad.utf8), frameBytes: 4096, custom: true) }
        }
        var tuned = ReportReader(frameBytes: 4096, custom: true)
        var tunedReadings = 0
        for byte in (partial + "\n").utf8 {
            if try tuned.append(byte) != nil { tunedReadings += 1 }
        }
        precondition(tunedReadings == 1)
        // Accept exactly the line budget. Reject one byte over even if the
        // sender never supplies a newline.
        for byte in start.utf8 { _ = try reader.append(byte) }
        for _ in start.utf8.count..<Reading.limit { _ = try reader.append(32) }
        _ = try reader.append(10)
        for _ in 0..<Reading.limit { _ = try reader.append(32) }
        reject { _ = try reader.append(32) }
    }
}
