// Check window ownership and geometry without user input or screen capture.
import CoreGraphics
import Foundation

let pid = Int(CommandLine.arguments[1])!
let deadline = ProcessInfo.processInfo.systemUptime + 20
repeat {
    let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                             kCGNullWindowID) as? [[String: Any]] ?? []
    for window in windows {
        if window[kCGWindowOwnerPID as String] as? Int == pid,
           window[kCGWindowLayer as String] as? Int == 0,
           let bounds = window[kCGWindowBounds as String] as? [String: Double],
           (bounds["Width"] ?? 0) > 200, (bounds["Height"] ?? 0) > 100 {
            exit(0)
        }
    }
    Thread.sleep(forTimeInterval: 0.2)
} while ProcessInfo.processInfo.systemUptime < deadline

FileHandle.standardError.write(Data("No on-screen GUI window for PID \(pid)\n".utf8))
exit(1)
