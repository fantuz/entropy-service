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
        print("Verified local recovery, observer isolation, client statistics, restart, shutdown and changed options")
    }
}
