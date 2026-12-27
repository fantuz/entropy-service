import AppKit
import SwiftUI

// The single Finder window owns one session. Closing it and choosing Quit
// take the same cleanup path, including when the process is still starting.
@available(macOS 14.0, *)
@MainActor
private final class EntropyDelegate: NSObject, NSApplicationDelegate {
    private(set) lazy var monitor: Monitor? = {
        guard let role = Bundle.main.object(forInfoDictionaryKey: "EntropyView") as? String,
              role == "server" || role == "client" else { return nil }
        return Monitor(role: role, store: .standard)
    }()

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        monitor?.shutdown()
    }
}

@available(macOS 14.0, *)
@MainActor
struct NativeEntropyApp: App {
    @NSApplicationDelegateAdaptor(EntropyDelegate.self) private var delegate

    private var title: String {
        guard let monitor = delegate.monitor else { return "Entropy Service" }
        return monitor.role == "server" ? "Entropy Server" : "Entropy Client"
    }

    var body: some Scene {
        Window(Text(title), id: "monitor") {
            if let monitor = delegate.monitor {
                MonitorView(monitor: monitor)
                    .frame(minWidth: 710, minHeight: 490)
            } else {
                ContentUnavailableView(
                    "Unable to identify this app",
                    systemImage: "exclamationmark.triangle",
                    description: Text("Reinstall Entropy Server or Entropy Client from a verified release.")
                )
                .frame(minWidth: 420, minHeight: 250)
            }
        }
        .defaultSize(width: 960, height: 630)
        .windowResizability(.contentMinSize)
    }
}
