import Foundation

// One command-line option, exactly as the bundled helper describes it in
// its own help text. Reading the help keeps this window in step with the
// helper it ships with: a new flag appears here without a second catalogue.
struct CLIOption: Equatable {
    enum Kind: Equatable {
        case toggle, integer, number, duration, text
    }

    let name: String
    let kind: Kind
    let usage: String
    // The default as the helper prints it. Empty when the help names none.
    let fallback: String

    static let helpLimit = 256 * 1024

    // Parse the option list printed by Go's flag package:
    //
    //   -name type
    //     \tusage text (default value)
    //
    // Boolean flags have no type word. Lines outside that shape are ignored.
    static func parse(help: String) -> [CLIOption] {
        guard help.utf8.count <= helpLimit else { return [] }
        var names: [String] = []
        var types: [String] = []
        var usages: [String] = []
        var open = false
        for raw in help.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = String(raw)
            if line.hasPrefix("  -") {
                let words = line.dropFirst(3).split(separator: " ", omittingEmptySubsequences: true)
                guard let first = words.first, words.count <= 2, validName(String(first)),
                      !names.contains(String(first)) else {
                    open = false
                    continue
                }
                names.append(String(first))
                types.append(words.count == 2 ? String(words[1]) : "bool")
                usages.append("")
                open = true
            } else if open, line.hasPrefix("    \t") {
                let piece = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                let index = usages.count - 1
                usages[index] = usages[index].isEmpty ? piece : usages[index] + " " + piece
            } else if !line.trimmingCharacters(in: .whitespaces).isEmpty {
                open = false
            }
        }
        var options: [CLIOption] = []
        for index in names.indices {
            let (usage, fallback) = splitDefault(usages[index])
            options.append(CLIOption(name: names[index], kind: kind(types[index]), usage: usage, fallback: fallback))
        }
        return options
    }

    static func validName(_ name: String) -> Bool {
        guard let first = name.utf8.first, name.utf8.count <= 64, first != 45 else { return false }
        return name.utf8.allSatisfy { byte in
            (48...57).contains(byte) || (97...122).contains(byte) || (65...90).contains(byte) || byte == 45
        }
    }

    private static func kind(_ type: String) -> Kind {
        switch type {
        case "bool": return .toggle
        case "int", "int64", "uint", "uint64": return .integer
        case "float", "float64": return .number
        case "duration": return .duration
        default: return .text
        }
    }

    // Go appends " (default X)" to the usage. A quoted X is a string; an
    // unquoted one is a number, duration or boolean and holds no space.
    private static func splitDefault(_ usage: String) -> (String, String) {
        let marker = " (default "
        guard usage.hasSuffix(")"), let range = usage.range(of: marker, options: .backwards) else {
            return (usage, "")
        }
        var value = String(usage[range.upperBound...].dropLast())
        if value.count >= 2, value.hasPrefix("\""), value.hasSuffix("\"") {
            value = String(value.dropFirst().dropLast())
                .replacingOccurrences(of: "\\\"", with: "\"")
                .replacingOccurrences(of: "\\\\", with: "\\")
        } else if value.isEmpty || value.contains(" ") || value.contains("(") {
            return (usage, "")
        }
        return (String(usage[..<range.lowerBound]), value)
    }
}

// How one option appears in the options window.
struct OptionEntry: Identifiable, Equatable {
    let option: CLIOption
    let group: String
    // The value used when the user has not changed the option: the local
    // profile's value where it sets one, otherwise the helper's default.
    let base: String
    let choices: [String]
    let path: OptionCatalog.PathKind
    // Why the option cannot be edited here. Nil for an editable option.
    let locked: String?

    var id: String { option.name }
}

// Presentation of the helper's options: grouping, fixed choices, file
// pickers and the few options this window sets itself. An option the tables
// do not mention is still listed and editable, under "Other".
enum OptionCatalog {
    enum PathKind: Equatable {
        case none, open, save
    }

    static let groupOrder = [
        "Connection", "Sampling", "Assessment", "Run limits", "Output",
        "Seed and generator", "Listeners and TLS", "Reseed policy", "Limits", "Timeouts",
        "LAB sources", "Pages and streams", "Other", "Deprecated", "Set by this window", "Not used in this window"
    ]

    private static let groups: [String: [String: String]] = [
        "server": [
            "device": "Seed and generator", "drbg": "Seed and generator", "require-device": "Seed and generator",
            "cpu-mix": "Seed and generator", "rdrand-mix": "Seed and generator",
            "http": "Listeners and TLS", "private-http": "Listeners and TLS", "enable-https": "Listeners and TLS",
            "https": "Listeners and TLS", "cert-file": "Listeners and TLS", "key-file": "Listeners and TLS",
            "trusted-hosts": "Listeners and TLS", "cookie": "Listeners and TLS", "debug": "Listeners and TLS",
            "reseed-ms": "Reseed policy", "max-reseed-age": "Reseed policy", "on-reseed-failure": "Reseed policy",
            "buffer-reseed": "Reseed policy", "source-timeout": "Reseed policy",
            "max-bytes": "Limits", "http-max-requests": "Limits", "http-memory-mib": "Limits",
            "ws-max-connections": "Limits", "ws-memory-mib": "Limits", "public-max-connections": "Limits",
            "private-max-connections": "Limits", "debug-max-connections": "Limits", "fingerprint": "Limits",
            "http-idle-timeout": "Timeouts", "http-read-header-timeout": "Timeouts", "http-read-timeout": "Timeouts",
            "http-write-timeout": "Timeouts", "http-sample-idle-timeout": "Timeouts",
            "http-sample-max-timeout": "Timeouts",
            "enable-lab": "LAB sources", "lab-sources": "LAB sources", "lab-allow-remote": "LAB sources",
            "lab-allowed-hosts": "LAB sources", "lab-max-connections": "LAB sources", "lab-memory-mib": "LAB sources",
            "refresh": "Pages and streams", "refresh-ms": "Pages and streams", "refresh-colors-ms": "Pages and streams",
            "words": "Pages and streams",
            "buffer-entropy": "Deprecated", "buffer-qrng": "Deprecated"
        ],
        "client": [
            "mode": "Connection", "url": "Connection", "wsurl": "Connection", "request-timeout": "Connection",
            "capabilities": "Connection", "metrics-url": "Connection", "metrics-ca-file": "Connection",
            "slice": "Sampling", "refresh": "Sampling", "analysis-bytes": "Sampling", "analysis-interval": "Sampling",
            "adaptive": "Sampling", "adaptive-max-interval": "Sampling",
            "shannon-threshold": "Assessment",
            "duration": "Run limits", "retries": "Run limits", "retry-delay": "Run limits",
            "output": "Output", "output-bytes": "Output", "report-performance": "Output"
        ]
    ]

    private static let choiceLists: [String: [String: [String]]] = [
        "server": [
            "drbg": ["aes-256-ctr", "chacha20", "rdrand-experimental"],
            "on-reseed-failure": ["stop", "continue"]
        ],
        "client": [
            "mode": ["pull", "push"],
            "capabilities": ["auto", "off", "required"]
        ]
    ]

    private static let paths: [String: PathKind] = [
        "cert-file": .open, "key-file": .open, "lab-sources": .open, "metrics-ca-file": .open, "output": .save
    ]

    // Defaults the help text states in words instead of "(default X)".
    private static let statedDefaults: [String: [String: String]] = [
        "server": ["on-reseed-failure": "stop"],
        "client": [:]
    ]

    private static let ownReason = "Set by this window."
    private static let terminalReason = "Terminal display only. It has no effect in this window."
    private static let linuxReason = "Linux only."

    private static let lockedOptions: [String: [String: String]] = [
        "server": [
            "describe-json": "Used by this window to check your options before Start."
        ],
        "client": [
            "describe-json": "Used by this window to check your options before Start.",
            "headless": "Always on. This window replaces the terminal display.",
            "report": "Always standard output. This window reads the statistics from it.",
            "report-waterfall": "Set by Show waterfall in the client window. Off unless you turn it on there.",
            "color": terminalReason, "dashboard": terminalReason, "debug": terminalReason,
            "display-interval": terminalReason, "graph": terminalReason, "histogram": terminalReason,
            "layout": terminalReason, "matrix": terminalReason, "preview": terminalReason,
            "waterfall": terminalReason, "waterfall-columns": terminalReason, "waterfall-rows": terminalReason,
            "waterfall-mode": terminalReason,
            "output-device": linuxReason, "writeout": linuxReason
        ]
    ]

    static func locked(_ name: String, role: String) -> String? {
        lockedOptions[role]?[name]
    }

    // Every option name these tables mention. Each must exist in the helper,
    // so a renamed or removed flag is noticed by the session test.
    static func mentioned(role: String) -> Set<String> {
        var names = Set<String>()
        for table in [groups[role] ?? [:], lockedOptions[role] ?? [:], statedDefaults[role] ?? [:]] {
            names.formUnion(table.keys)
        }
        names.formUnion((choiceLists[role] ?? [:]).keys)
        return names
    }

    static func group(_ name: String, role: String) -> String {
        if let reason = locked(name, role: role) {
            let unused = reason == terminalReason || reason == linuxReason
            return unused ? "Not used in this window" : "Set by this window"
        }
        return groups[role]?[name] ?? "Other"
    }

    // Build the rows of the options window. `profile` holds the values the
    // local monitor passes by default, which replace the helper's defaults.
    static func entries(role: String, options: [CLIOption], profile: [String: String]) -> [OptionEntry] {
        let rows = options.map { option -> OptionEntry in
            var base = profile[option.name] ?? option.fallback
            if base.isEmpty, let stated = statedDefaults[role]?[option.name] { base = stated }
            if option.kind == .toggle, base.isEmpty { base = "false" }
            return OptionEntry(option: option, group: group(option.name, role: role), base: base,
                               choices: choiceLists[role]?[option.name] ?? [],
                               path: paths[option.name] ?? .none,
                               locked: locked(option.name, role: role))
        }
        return rows.sorted { left, right in
            let first = groupOrder.firstIndex(of: left.group) ?? groupOrder.count
            let second = groupOrder.firstIndex(of: right.group) ?? groupOrder.count
            return first == second ? left.option.name < right.option.name : first < second
        }
    }

    // A value may be kept between launches unless it is a URL that carries
    // credentials or a query string, which can hold a token.
    static func mayPersist(_ name: String, _ value: String) -> Bool {
        guard ["url", "wsurl", "metrics-url"].contains(name) else { return true }
        return !value.contains("@") && !value.contains("?")
    }

    // Accept a stored or typed override: a known shape of name, a bounded
    // single-line value, and never one of the options this window sets.
    static func acceptable(_ name: String, _ value: String, role: String) -> Bool {
        CLIOption.validName(name) && locked(name, role: role) == nil && value.utf8.count <= 4096
            && !value.utf8.contains { $0 < 32 || $0 == 127 }
    }
}

// A listen address such as ":8080" or "127.0.0.1:8080", reduced to the
// address this Mac can use to reach its own server.
struct ListenAddress: Equatable {
    let host: String
    let port: UInt16

    init?(_ value: String) {
        guard let colon = value.lastIndex(of: ":") else { return nil }
        let digits = value[value.index(after: colon)...]
        guard (1...5).contains(digits.utf8.count), digits.utf8.allSatisfy({ (48...57).contains($0) }),
              let number = UInt16(digits), number > 0 else { return nil }
        let name = String(value[..<colon])
        switch name {
        case "", "0.0.0.0", "localhost":
            host = "127.0.0.1"
        case "::", "[::]":
            host = "[::1]"
        default:
            let bracketed = name.hasPrefix("[") && name.hasSuffix("]")
            let inner = bracketed ? String(name.dropFirst().dropLast()) : name
            let allowed: (UInt8) -> Bool = { byte in
                (48...57).contains(byte) || (97...122).contains(byte) || (65...90).contains(byte)
                    || byte == 45 || byte == 46 || (bracketed && byte == 58)
            }
            guard !inner.isEmpty, inner.utf8.count <= 253, inner.utf8.allSatisfy(allowed) else { return nil }
            host = name
        }
        port = number
    }

    var url: URL? { URL(string: "http://\(host):\(port)/") }
}

enum GoDuration {
    // Seconds in a Go duration such as "250ms", "1.5s" or "1m30s".
    static func seconds(_ text: String) -> Double? {
        if text == "0" { return 0 }
        let units: [(String, Double)] = [("ns", 1e-9), ("us", 1e-6), ("µs", 1e-6), ("ms", 1e-3),
                                         ("s", 1), ("m", 60), ("h", 3600)]
        var rest = Substring(text)
        var total = 0.0
        guard !rest.isEmpty else { return nil }
        while !rest.isEmpty {
            let number = rest.prefix(while: { $0.isNumber || $0 == "." })
            guard !number.isEmpty, let value = Double(number) else { return nil }
            rest = rest.dropFirst(number.count)
            guard let unit = units.first(where: { rest.hasPrefix($0.0) }) else { return nil }
            rest = rest.dropFirst(unit.0.count)
            total += value * unit.1
        }
        return total.isFinite ? total : nil
    }
}

// The origin of a client endpoint, for the "Open web interface" link and
// the status line. Credentials, path, query and fragment are dropped.
enum EndpointOrigin {
    static func web(_ endpoint: String) -> URL? {
        guard let parts = URLComponents(string: endpoint), let scheme = parts.scheme?.lowercased(),
              let host = parts.host, !host.isEmpty else { return nil }
        var origin = URLComponents()
        switch scheme {
        case "http", "ws": origin.scheme = "http"
        case "https", "wss": origin.scheme = "https"
        default: return nil
        }
        // An IPv6 literal needs its brackets back when the origin is rebuilt.
        origin.host = host.contains(":") && !host.hasPrefix("[") ? "[" + host + "]" : host
        origin.port = parts.port
        origin.path = "/"
        return origin.url
    }

    static func label(_ endpoint: String) -> String {
        guard let url = web(endpoint), let host = url.host else { return "the selected endpoint" }
        return url.port.map { "\(host) on port \($0)" } ?? host
    }
}

// The answer of the bundled helper to a short question that opens no
// listener, device or connection: its help text or its option check.
struct HelperAnswer {
    let code: Int32
    let text: String

    // The first meaningful line of a refusal, without the log prefix,
    // shortened and limited to printable characters.
    var reason: String? {
        for raw in text.split(separator: "\n") {
            var line = String(raw).trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            for tool in ["entropy-server ", "entropy-client "] where line.hasPrefix(tool) {
                let rest = line.dropFirst(tool.count)
                // "2026/12/27 03:39:50 message"
                if rest.count > 20, rest.prefix(19).allSatisfy({ $0.isNumber || $0 == "/" || $0 == ":" || $0 == " " }) {
                    line = String(rest.dropFirst(20))
                }
            }
            var scalars = String.UnicodeScalarView()
            for scalar in line.unicodeScalars where scalar.value >= 32 && scalar.value != 127 {
                if scalars.count >= 240 { break }
                scalars.append(scalar)
            }
            return scalars.isEmpty ? nil : String(scalars)
        }
        return nil
    }

    static func query(_ helper: URL, _ arguments: [String]) async -> HelperAnswer? {
        await Task.detached(priority: .userInitiated) { () -> HelperAnswer? in
            let process = Process()
            process.executableURL = helper
            process.arguments = arguments
            process.environment = ["NO_PROXY": "*"]
            process.standardInput = FileHandle.nullDevice
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            do {
                try process.run()
            } catch {
                return nil
            }
            // A question that has not answered within five seconds is abandoned.
            let timeout = DispatchWorkItem {
                if process.isRunning { process.terminate() }
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + 5, execute: timeout)
            let handle = pipe.fileHandleForReading
            var data = Data()
            while data.count <= CLIOption.helpLimit {
                let chunk = handle.availableData
                if chunk.isEmpty { break }
                data.append(chunk)
            }
            if data.count > CLIOption.helpLimit, process.isRunning { process.terminate() }
            process.waitUntilExit()
            timeout.cancel()
            try? handle.close()
            guard data.count <= CLIOption.helpLimit, let text = String(data: data, encoding: .utf8) else {
                return nil
            }
            return HelperAnswer(code: process.terminationStatus, text: text)
        }.value
    }
}
