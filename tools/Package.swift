// swift-tools-version: 5.9
import PackageDescription

// Build the shipping Finder sources as a SwiftPM target so CodeQL can
// trace the Swift compiler on a clean runner.
let package = Package(
    name: "EntropyMonitor",
    platforms: [.macOS("15.0")],
    targets: [
        .executableTarget(name: "EntropyMonitor", path: "native-macos", exclude: ["tests"])
    ]
)
