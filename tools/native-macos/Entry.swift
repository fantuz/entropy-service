import Foundation
import SwiftUI
#if SWIFT_PACKAGE
import GTKAdapter
#endif

// Keep one signed executable per app. Normal Finder launches on current
// systems never run the Python bootstrapper, even when it is installed.
@main
enum EntropyLauncher {
    @MainActor static func main() {
        let args = CommandLine.arguments.dropFirst().filter { !$0.hasPrefix("-psn_") }
        // The native windows are exercised on macOS 15 and 26, the versions
        // with a hosted test runner. Older systems keep the GTK interface.
        if #available(macOS 15, *) {
            if args.count == 1 && (args.first == "--help" || args.first == "-h") {
                print("""
                Open from Finder for the native local monitor. No Homebrew is required.
                Use --gtk for the advanced GTK interface or --gtk --help for its options.
                The app selects --view server or --view client from its bundle.
                """)
                return
            }
            if !args.contains(where: { $0.hasPrefix("--") }) {
                NativeEntropyApp.main()
                return
            }
        }
        // The GTK adapter supplies its own argv[0]. Consume the selector
        // only in first position, leaving option values untouched.
        let skip = CommandLine.arguments.dropFirst().first == "--gtk" ? 1 : 0
        exit(entropy_gtk_main(CommandLine.argc - Int32(skip), CommandLine.unsafeArgv + skip))
    }
}
