import AppKit
import SwiftUI

// Figures from the server's own metrics, read from the loopback listener
// this window monitors. Counts only; no request or client detail.
@available(macOS 15.0, *)
@MainActor
struct ActivityView: View {
    let tiles: [Metric]
    let rate: [Double]
    let accent: Color
    let columns: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Server activity")
                .font(.title2.bold())
                .accessibilityAddTraits(.isHeader)
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: columns), spacing: 10) {
                ForEach(tiles) { tile in
                    VStack(alignment: .leading, spacing: 6) {
                        Text(tile.label)
                            .foregroundStyle(.secondary)
                        Text(tile.value)
                            .font(.system(.title3, design: .rounded, weight: .semibold))
                            .monospacedDigit()
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                            .textSelection(.enabled)
                    }
                    .frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
                    .panel()
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(tile.label)
                    .accessibilityValue(tile.value)
                }
            }
            HistoryView(title: "Generation rate (B/s)", values: rate, accent: accent, height: 112)
            Text("Counted by the server since it started. The rate is the change between two health checks.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// The first bytes of the newest samples, one row per sample with the newest
// on top, and how often each byte value occurs in them. A picture of the
// bytes cannot establish source quality.
@available(macOS 15.0, *)
@MainActor
struct WaterfallView: View {
    let rows: [[UInt8]]
    let histogram: [Int]
    let accent: Color

    // One grey pixel per byte, newest row on top; rows that have not arrived
    // stay black. A bitmap keeps the drawing cheap and needs no GPU.
    private var bitmap: CGImage? {
        let width = Waterfall.rowBytes
        let height = Waterfall.rows
        var pixels = [UInt8](repeating: 0, count: width * height)
        for (line, row) in rows.reversed().enumerated() where line < height {
            for (column, byte) in row.enumerated() where column < width {
                pixels[line * width + column] = byte
            }
        }
        guard let provider = CGDataProvider(data: Data(pixels) as CFData) else { return nil }
        return CGImage(width: width, height: height, bitsPerComponent: 8, bitsPerPixel: 8, bytesPerRow: width,
                       space: CGColorSpaceCreateDeviceGray(),
                       bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue),
                       provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
    }

    private func bars(_ size: CGSize) -> Path {
        let most = CGFloat(max(1, histogram.max() ?? 1))
        let width = size.width / 256
        var path = Path()
        for (value, count) in histogram.enumerated() where count > 0 {
            let height = size.height * CGFloat(count) / most
            path.addRect(CGRect(x: CGFloat(value) * width, y: size.height - height,
                                width: max(1, width - 0.5), height: height))
        }
        return path
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Waterfall")
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Text(rows.isEmpty ? "Waiting for samples" : "\(rows.count) of \(Waterfall.rows) rows")
                    .font(.callout.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            Group {
                if let bitmap {
                    Image(decorative: bitmap, scale: 1)
                        .interpolation(.none)
                        .resizable()
                } else {
                    Color.black
                }
            }
            .frame(height: 192)
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .accessibilityElement()
            .accessibilityLabel("Waterfall")
            .accessibilityValue(rows.isEmpty ? "No samples yet"
                                : "The first 256 bytes of the newest \(rows.count) samples, as shades of grey")

            Text("Byte values 0 to 255")
                .font(.headline)
                .accessibilityAddTraits(.isHeader)
            GeometryReader { area in
                bars(area.size).fill(accent)
            }
            .frame(height: 72)
            .accessibilityElement()
            .accessibilityLabel("Byte value histogram")
            .accessibilityValue(histogram.isEmpty ? "No samples yet" : "Counts of each byte value in the rows above")

            Text("Each row is the first 256 bytes of one sample. They stay in this window's memory and are dropped when the client stops.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .panel()
    }
}

// Guided creation of a self-signed identity with the bundled tool.
@available(macOS 15.0, *)
@MainActor
struct CertificateView: View {
    @ObservedObject var monitor: Monitor
    @Environment(\.dismiss) private var dismiss
    @State private var folder: URL?
    @State private var hosts = "localhost,127.0.0.1,::1"
    @State private var validity = "168h"
    @State private var working = false

    init(monitor: Monitor, folder: URL? = nil) {
        self.monitor = monitor
        _folder = State(initialValue: folder)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Set up HTTPS")
                .font(.title2.bold())
                .accessibilityAddTraits(.isHeader)
            Text("The bundled tool creates a self-signed certificate and an owner-only private key in a folder you choose, and this window turns on the HTTPS listener for this Mac only. Browsers and clients must be told to trust the certificate. For a public service, use a certificate from a certificate authority instead.")
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 10) {
                GridRow {
                    Text("Folder")
                    HStack {
                        Text(folder?.path ?? "Choose a private folder that only you can write to")
                            .font(folder == nil ? .body : .system(.body, design: .monospaced))
                            .foregroundStyle(folder == nil ? .secondary : .primary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                        Spacer()
                        Button("Choose…") {
                            choose()
                        }
                        .accessibilityLabel("Choose the folder for the certificate and key")
                    }
                }
                GridRow {
                    Text("Names")
                    TextField("Names", text: $hosts, prompt: Text("localhost,127.0.0.1,::1"))
                        .labelsHidden()
                        .textFieldStyle(.roundedBorder)
                        .font(.system(.body, design: .monospaced))
                        .accessibilityLabel("Names and addresses the certificate is valid for")
                }
                GridRow {
                    Text("Valid for")
                    Picker("Valid for", selection: $validity) {
                        Text("7 days").tag("168h")
                        Text("30 days").tag("720h")
                        Text("1 year").tag("8760h")
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .frame(width: 260)
                }
            }
            Text("Existing files are never overwritten. A valid pair already in the folder for the same names is reused. Renewal is explicit: create a new pair before this one expires.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)

            if let note = monitor.identityNote {
                Label(note, systemImage: monitor.identityReady ? "checkmark.seal.fill" : "info.circle")
                    .foregroundStyle(monitor.identityReady ? Color.green : Color.primary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }

            HStack {
                Spacer()
                Button(monitor.identityReady ? "Done" : "Cancel") {
                    dismiss()
                }
                .keyboardShortcut(.cancelAction)
                Button("Create") {
                    guard let folder else { return }
                    working = true
                    Task {
                        await monitor.createIdentity(in: folder, hosts: hosts, validity: validity)
                        working = false
                    }
                }
                .keyboardShortcut(.defaultAction)
                .disabled(folder == nil || working || monitor.identityReady)
            }
        }
        .padding(20)
        .frame(width: 560)
    }

    private func choose() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.message = "Choose a private folder for the certificate and its key"
        if panel.runModal() == .OK, let url = panel.url {
            folder = url
            monitor.forgetIdentityNote()
        }
    }
}
