// swift-tools-version: 5.9
import PackageDescription

// Build the shipping Finder sources as a SwiftPM target so CodeQL can
// trace the Swift compiler and its Objective-C adapter on a clean runner.
let package = Package(
    name: "EntropyMonitor",
    platforms: [.macOS(.v12)],
    targets: [
        .target(name: "GTKAdapter", path: "desktop-gui/macos", publicHeadersPath: "."),
        .executableTarget(name: "EntropyMonitor", dependencies: ["GTKAdapter"],
                          path: "native-macos", exclude: ["tests"])
    ]
)
