import Foundation
import SwiftUI

// One signed executable per app. It opens the native window and nothing
// else: the app takes its role from its bundle and starts no interpreter.
@main
enum EntropyLauncher {
    static let usage = """
        Entropy Server and Entropy Client open a native window from Finder.
        They need macOS 15 or later and take no options.
        For command-line use, run the tool inside the app with -h:
        Contents/Helpers/entropy-server or Contents/Helpers/entropy-client.
        """

    @MainActor static func main() {
        // Launch Services may still pass a process serial number.
        let args = CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("-psn_") }
        if args.count == 1 && (args.first == "--help" || args.first == "-h") {
            print(usage)
            return
        }
        if let unknown = args.first(where: { $0.hasPrefix("--") }) {
            // GTK mode and its long options ended with v2.17.0. Refuse them
            // rather than opening a window that ignores what was asked.
            // Single-dash arguments stay with AppKit, which reads them as
            // defaults such as -AppleLanguages.
            FileHandle.standardError.write(Data("Unsupported option: \(unknown)\n\(usage)\n".utf8))
            exit(64)
        }
        NativeEntropyApp.main()
    }
}
