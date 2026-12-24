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
        print("Verified local recovery, observer isolation, client statistics, restart and shutdown")
    }
}
