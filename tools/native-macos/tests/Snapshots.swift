import AppKit
import SwiftUI

// Render the real windows of the native apps to PNG files, so their layout
// can be reviewed without a Mac at hand. Run inside a bundle that holds the
// two helpers, like SessionTests. The images show aggregate readings only.
@main
@MainActor
struct Snapshots {
    static var output = URL(fileURLWithPath: ".")
    static var written = 0

    static func wait(_ description: String, _ predicate: () -> Bool) async throws {
        let deadline = ProcessInfo.processInfo.systemUptime + 25
        while !predicate() {
            if ProcessInfo.processInfo.systemUptime >= deadline {
                throw NSError(domain: "Timeout waiting for " + description, code: 1)
            }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
    }

    // Host one view in a real window, let it settle and draw it into a
    // bitmap. Also ask the system for a capture of the same window; that one
    // includes the title bar and materials but may be refused without the
    // screen recording permission, so it is optional.
    static func render<Content: View>(_ name: String, width: CGFloat, height: CGFloat, dark: Bool = false,
                                      @ViewBuilder _ content: () -> Content) async throws {
        let size = NSSize(width: width, height: height)
        let window = NSWindow(contentRect: NSRect(origin: NSPoint(x: 60, y: 60), size: size),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.title = name
        window.appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        let host = NSHostingView(rootView: content().frame(width: width, height: height))
        window.contentView = host
        window.orderFrontRegardless()
        try await Task.sleep(nanoseconds: 1_500_000_000)
        host.layoutSubtreeIfNeeded()
        guard let bitmap = host.bitmapImageRepForCachingDisplay(in: host.bounds) else {
            throw NSError(domain: "No bitmap for " + name, code: 2)
        }
        host.cacheDisplay(in: host.bounds, to: bitmap)
        guard let png = bitmap.representation(using: .png, properties: [:]), png.count > 2_000 else {
            throw NSError(domain: "Empty image for " + name, code: 3)
        }
        try png.write(to: output.appendingPathComponent(name + ".png"))
        written += 1

        let capture = Process()
        capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        capture.arguments = ["-x", "-o", "-l", String(window.windowNumber),
                             output.appendingPathComponent(name + "-screen.png").path]
        capture.standardOutput = FileHandle.nullDevice
        capture.standardError = FileHandle.nullDevice
        if (try? capture.run()) != nil {
            capture.waitUntilExit()
        }
        window.close()
    }

    static func entry(_ monitor: Monitor, _ name: String) -> OptionEntry {
        monitor.entries.first { $0.option.name == name }!
    }

    static func main() async throws {
        guard CommandLine.arguments.count == 3 else {
            fatalError("usage: snapshots PORT DIRECTORY")
        }
        let port = CommandLine.arguments[1]
        output = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
        NSApplication.shared.setActivationPolicy(.accessory)

        let server = Monitor(role: "server")
        let client = Monitor(role: "client")
        server.port = port
        client.port = port
        try await render("01-server-idle", width: 960, height: 630) { MonitorView(monitor: server) }
        try await render("02-client-idle-minimum", width: 710, height: 490) { MonitorView(monitor: client) }

        // The options sheet, as read from the real helpers, with changes.
        await server.loadOptions()
        await client.loadOptions()
        precondition(server.catalogProblem == nil && client.catalogProblem == nil)
        server.set(":" + port, for: entry(server, "http"))
        server.set("true", for: entry(server, "cookie"))
        try await render("03-server-options", width: 720, height: 640) { OptionsView(monitor: server) }
        try await render("04-server-options-dark", width: 720, height: 640, dark: true) { OptionsView(monitor: server) }
        try await render("05-server-idle-changed", width: 960, height: 630) { MonitorView(monitor: server) }
        client.set("wss://entropy.example.test:8443/stream", for: entry(client, "wsurl"))
        try await render("06-client-options-minimum", width: 620, height: 480) { OptionsView(monitor: client) }
        client.resetOptions()
        server.resetOptions()

        // A value the helper refuses.
        server.set("0", for: entry(server, "reseed-ms"))
        server.start()
        try await wait("refused option") { !server.active && server.status == "Invalid options" }
        try await render("07-server-refused", width: 960, height: 630) { MonitorView(monitor: server) }
        server.resetOptions()

        // A running local session.
        server.start()
        try await wait("server") { server.ready && server.history.count >= 3 }
        try await render("08-server-running", width: 960, height: 630) { MonitorView(monitor: server) }
        client.start()
        try await wait("client") { client.ready && client.history.count >= 3 }
        try await render("09-client-running", width: 960, height: 630) { MonitorView(monitor: client) }
        try await render("10-client-running-dark", width: 960, height: 630, dark: true) { MonitorView(monitor: client) }
        try await render("11-server-running-dark-minimum", width: 710, height: 490, dark: true) {
            MonitorView(monitor: server)
        }
        client.shutdown()
        server.shutdown()
        precondition(!client.active && !server.active && written == 11)
        print("Rendered \(written) native window images to \(output.path)")
    }
}
