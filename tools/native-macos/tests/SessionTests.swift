// Exercise the observable model against the actual macOS release helpers.
// This executable is built separately and never enters a release archive.
import Foundation

@main
enum SessionTests {
    @MainActor static func wait(_ description: String, _ predicate: () -> Bool) async throws {
        let deadline = ProcessInfo.processInfo.systemUptime + 18
        while !predicate() {
            if ProcessInfo.processInfo.systemUptime >= deadline {
                throw NSError(domain: "Timeout waiting for " + description, code: 1)
            }
            try await Task.sleep(for: .milliseconds(100))
        }
    }

    @MainActor static func main() async throws {
        let server = Monitor(role: "server")
        let observer = Monitor(role: "server")
        let client = Monitor(role: "client")
        defer {
            client.shutdown()
            observer.shutdown()
            server.shutdown()
        }
        precondition(!server.active && !client.active)
        server.port = "0"
        server.start()
        precondition(!server.active && server.webURL == nil)
        for monitor in [server, observer, client] { monitor.port = CommandLine.arguments[1] }
        observer.connect()
        try await wait("unavailable listener") { observer.status == "Unavailable" }
        server.start()
        try await wait("server and observer recovery") {
            server.ready && server.ownsProcess && observer.ready && !observer.ownsProcess
        }
        precondition(!server.history.isEmpty && server.metrics.count == 6)
        observer.stop()
        precondition(!observer.active && server.ready)
        client.start()
        try await wait("client statistics") {
            client.ready && client.ownsProcess && !client.history.isEmpty
        }
        precondition(client.metrics.count == 6)
        client.stop()
        try await wait("client stop") { !client.active && !client.ownsProcess }
        client.start()
        try await wait("client restart") { client.ready }
        client.shutdown()
        server.shutdown()
        precondition(!client.active && !server.active)

        // The options window lists what the helpers themselves describe.
        // Every name its tables mention must still exist in the helper.
        await server.loadOptions()
        await client.loadOptions()
        for monitor in [server, client] {
            precondition(monitor.catalogProblem == nil && monitor.entries.count >= 30)
            let names = Set(monitor.entries.map(\.option.name))
            let missing = OptionCatalog.mentioned(role: monitor.role).subtracting(names)
            precondition(missing.isEmpty, "Options no longer offered by entropy-\(monitor.role): \(missing.sorted())")
            precondition(monitor.entries.contains { $0.option.name == "describe-json" && $0.locked != nil })
        }
        func entry(_ monitor: Monitor, _ name: String) -> OptionEntry {
            monitor.entries.first { $0.option.name == name }!
        }
        precondition(entry(server, "http").base == "127.0.0.1:" + CommandLine.arguments[1])
        precondition(entry(server, "private-http").base.isEmpty && entry(server, "enable-https").base == "false")
        precondition(entry(client, "headless").locked != nil && entry(client, "wsurl").locked == nil)

        // The helper itself refuses a bad value before anything is started.
        server.set("0", for: entry(server, "reseed-ms"))
        precondition(server.changedOptions == 1 && server.commandLine.hasSuffix("-reseed-ms=0"))
        server.start()
        try await wait("refused option") { !server.active && server.status == "Invalid options" }
        precondition(server.detail.contains("reseed-ms") && !server.ownsProcess)

        // A changed generator and a changed frame size reach both helpers.
        server.set(entry(server, "reseed-ms").base, for: entry(server, "reseed-ms"))
        // The default generator depends on the CPU, so choose the other one.
        let other = entry(server, "drbg").base == "chacha20" ? ("aes-256-ctr", "AES-256-CTR") : ("chacha20", "ChaCha20")
        server.set(other.0, for: entry(server, "drbg"))
        precondition(server.changedOptions == 1)
        server.start()
        try await wait("server with a changed generator") { server.ready && server.ownsProcess }
        precondition(server.metrics.contains { $0.label == "Generator" && $0.value == other.1 })
        client.set("65536", for: entry(client, "slice"))
        client.start()
        try await wait("client with a changed frame size") { client.ready && !client.history.isEmpty }
        precondition(client.detail.contains("65536 byte frames"))
        client.shutdown()
        server.resetOptions()
        precondition(server.changedOptions == 1, "options stay fixed while a session is active")
        server.shutdown()
        server.resetOptions()
        precondition(server.changedOptions == 0 && !client.active && !server.active)

        // The server window shows figures from its own metrics; the client
        // shows sample bytes only when asked, and drops them when it stops.
        server.start()
        try await wait("server activity") { server.ready && !server.activity.isEmpty }
        precondition(server.activity.contains { $0.label == "Reseeds" })
        precondition(server.activity.contains { $0.label == "HTTPS" && $0.value == "Off" })
        client.start()
        try await wait("client without a waterfall") { client.ready && client.history.count >= 2 }
        precondition(client.rows.isEmpty && client.histogram.isEmpty)
        try await wait("generation rate") { server.activityRate.contains { $0 > 0 } }
        precondition(server.activity.contains { $0.label == "WebSocket clients" && $0.value.hasPrefix("1 of ") })
        client.shutdown()
        client.waterfall = true
        client.start()
        try await wait("waterfall rows") { client.rows.count >= 2 }
        precondition(client.rows.allSatisfy { $0.count == 256 })
        precondition(client.histogram.count == 256 && client.histogram.reduce(0, +) == client.rows.count * 256)
        client.waterfall = false
        precondition(client.waterfall == false && !client.rows.isEmpty, "the switch changes the next session only")
        client.shutdown()
        precondition(client.rows.isEmpty && client.histogram.isEmpty)
        server.shutdown()
        precondition(server.activity.isEmpty && server.activityRate.isEmpty)

        // Guided HTTPS: the tool creates the identity, the window turns on a
        // loopback HTTPS listener, and the server reports it.
        let folder = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("identity-" + CommandLine.arguments[1])
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        await server.createIdentity(in: folder, hosts: "localhost,127.0.0.1", validity: "168h")
        precondition(server.identityReady, server.identityNote ?? "no note")
        let key = folder.appendingPathComponent("entropy-server-key.pem").path
        let mode = try FileManager.default.attributesOfItem(atPath: key)[.posixPermissions] as? NSNumber
        precondition(mode?.intValue == 0o600 && FileManager.default.fileExists(atPath: folder.appendingPathComponent("entropy-server-cert.pem").path))
        precondition(server.changedOptions == 4 && entry(server, "https").base != "127.0.0.1:8443")
        server.set("127.0.0.1:" + CommandLine.arguments[2], for: entry(server, "https"))
        server.start()
        try await wait("server with HTTPS") { server.ready && server.activity.contains { $0.label == "HTTPS" && $0.value == "On" } }
        server.shutdown()
        // The same names reuse the pair; other names are refused and nothing changes.
        await server.createIdentity(in: folder, hosts: "localhost,127.0.0.1", validity: "168h")
        precondition(server.identityReady)
        await server.createIdentity(in: folder, hosts: "other.example.test", validity: "168h")
        precondition(!server.identityReady && (server.identityNote ?? "").contains("does not cover"))
        await server.createIdentity(in: folder, hosts: "localhost", validity: "forever")
        precondition(!server.identityReady)
        server.resetOptions()
        try FileManager.default.removeItem(at: folder)
        print("Verified local recovery, observer isolation, client statistics, restart, shutdown, changed options, "
              + "server activity, the waterfall and guided HTTPS")
    }
}
