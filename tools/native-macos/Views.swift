import SwiftUI

@available(macOS 15.0, *)
@MainActor
struct MonitorView: View {
    @ObservedObject var monitor: Monitor
    @State private var showingOptions = false

    private var server: Bool { monitor.role == "server" }
    private var accent: Color { server ? .blue : .indigo }
    private var observing: Bool { server && monitor.active && !monitor.ownsProcess }
    private var extraPanel: Bool { server ? !monitor.activity.isEmpty : monitor.waterfall }

    var body: some View {
        HStack(spacing: 0) {
            ScrollView {
                controls.padding(20)
            }
            .frame(width: 248)
            .background(.regularMaterial)

            Divider()
            GeometryReader { window in
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        session
                        readings(columns: window.size.width >= 584 ? 3 : 2)
                        if !server && monitor.waterfall {
                            WaterfallView(rows: monitor.rows, histogram: monitor.histogram, accent: accent)
                        }
                        // The chart fills a window that shows nothing else. With a
                        // further panel it keeps a fixed height so that panel is in view.
                        HistoryView(
                            title: monitor.historyLabel,
                            values: monitor.history,
                            accent: accent,
                            height: extraPanel ? 112 : max(112, window.size.height - 436)
                        )
                        Text(server
                             ? "A successful reseed resets the age to zero. Readiness does not certify source quality."
                             : "The chart tracks average payload throughput since this run began. Each point represents one update.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        if server && !monitor.activity.isEmpty {
                            ActivityView(tiles: monitor.activity, rate: monitor.activityRate, accent: accent,
                                         columns: window.size.width >= 584 ? 3 : 2)
                        }
                    }
                    .padding(22)
                }
            }
        }
        .background(Color(nsColor: .windowBackgroundColor))
        .tint(accent)
        .sheet(isPresented: $showingOptions) {
            OptionsView(monitor: monitor)
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 10) {
                Image(systemName: server ? "server.rack" : "waveform")
                    .font(.title2.weight(.medium))
                    .foregroundStyle(.white)
                    .frame(width: 38, height: 38)
                    .background(accent.gradient, in: RoundedRectangle(cornerRadius: 10))
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(server ? "Local server" : "Local client")
                        .font(.headline)
                    Text(monitor.changedOptions == 0 ? "127.0.0.1" : monitor.target)
                        .font(.system(.body, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
            }

            VStack(alignment: .leading, spacing: 12) {
                LabeledContent("HTTP port") {
                    TextField("Port", text: $monitor.port, prompt: Text("8080"))
                        .labelsHidden()
                        .textFieldStyle(.roundedBorder)
                        .monospacedDigit()
                        .frame(width: 86)
                        .accessibilityLabel("Local server HTTP port")
                        .disabled(monitor.portFromOptions)
                }
                if monitor.portFromOptions {
                    Text("The address is set in Options.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                if let problem = monitor.problem {
                    Label(problem, systemImage: "exclamationmark.triangle")
                        .foregroundStyle(.red)
                        .fixedSize(horizontal: false, vertical: true)
                }

                VStack(alignment: .leading, spacing: 6) {
                    let interval = server ? "Health check interval" : "Update interval"
                    Text(interval).accessibilityHidden(true)
                    Picker(interval, selection: $monitor.refreshSeconds) {
                        Text("1 s").tag(1)
                        Text("2 s").tag(2)
                        Text("5 s").tag(5)
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .accessibilityLabel(interval)
                    .disabled(monitor.intervalFromOptions)
                }

                if !server {
                    VStack(alignment: .leading, spacing: 4) {
                        Toggle("Show waterfall", isOn: $monitor.waterfall)
                        Text("Sends the first 256 bytes of each sample to this window. Nothing is saved.")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }

                Button {
                    showingOptions = true
                } label: {
                    Label(monitor.changedOptions == 0 ? "Options…" : "Options… (\(monitor.changedOptions) changed)",
                          systemImage: "slider.horizontal.3")
                        .frame(maxWidth: .infinity)
                }
                .keyboardShortcut(",", modifiers: .command)
                .help("Change any option of the bundled command-line tool")
            }
            .disabled(monitor.active)

            actions
                .controlSize(.large)

            Text(controlsHint)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Divider()
            VStack(alignment: .leading, spacing: 6) {
                if let url = monitor.webURL {
                    Link(destination: url) {
                        Label("Open web interface", systemImage: "safari")
                    }
                    .keyboardShortcut("l", modifiers: .command)
                    .help("Open this server in your default browser")
                    Text(url.absoluteString)
                        .font(.system(.caption, design: .monospaced))
                        .textSelection(.enabled)
                        .foregroundStyle(.secondary)
                } else {
                    Label("Open web interface", systemImage: "safari")
                        .foregroundStyle(.secondary)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var actions: some View {
        if monitor.active {
            Button {
                monitor.stop()
            } label: {
                Label(observing ? "Disconnect" : (server ? "Stop server" : "Stop client"),
                      systemImage: observing ? "link" : "stop.fill")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .keyboardShortcut(".", modifiers: .command)
        } else {
            VStack(spacing: 8) {
                Button {
                    monitor.start()
                } label: {
                    Label(server ? "Start server" : "Start client", systemImage: "play.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut("r", modifiers: .command)
                if server {
                    Button {
                        monitor.connect()
                    } label: {
                        Label("Connect", systemImage: "link")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                    .keyboardShortcut("k", modifiers: .command)
                    .help("Monitor an existing server without taking ownership")
                }
            }
            .disabled(monitor.problem != nil)
        }
    }

    private var controlsHint: String {
        if observing { return "Disconnect to change settings. The existing server will keep running." }
        if monitor.active {
            return server
                ? "Stop to change settings. Closing this window also stops the server."
                : "Stop to change settings. The server runs independently."
        }
        if monitor.changedOptions > 0 {
            return server
                ? "Start checks your options first. Connect only checks health and leaves the existing server running."
                : "Start checks your options first. Only summary statistics appear in this window."
        }
        return server
            ? "Start uses the macOS random source. Connect only checks health and leaves the existing server running."
            : (monitor.waterfall
               ? "Start Entropy Server first, then use its port here. The waterfall shows sample bytes; the readings stay summaries."
               : "Start Entropy Server first, then use its port here. Only summary statistics appear in this window.")
    }

    private var session: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack {
                Text(server ? "Server health" : "Client activity")
                    .font(.title.bold())
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Label(monitor.status, systemImage: statusIcon)
                    .font(.headline)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(statusColor.opacity(0.15), in: Capsule())
                    .accessibilityLabel("Status")
                    .accessibilityValue(monitor.status)
            }
            Text(monitor.detail)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var statusIcon: String {
        if monitor.active && monitor.ready { return "checkmark.circle.fill" }
        if !monitor.active { return "stop.circle" }
        return monitor.metrics.isEmpty ? "clock" : "exclamationmark.triangle"
    }

    private var statusColor: Color {
        if monitor.active && monitor.ready { return .green }
        return monitor.active ? .orange : .secondary
    }

    // Keep the layout stable through startup and a lost connection. Never
    // substitute a zero or retain a previous reading for unavailable data.
    private var displayedMetrics: [Metric] {
        if !monitor.metrics.isEmpty { return monitor.metrics }
        let labels = server
            ? ["Seed age", "Generation", "Seed state", "Failures", "Generator", "Source"]
            : ["Throughput", "Received", "Samples", "Shannon", "Assessment", "Receive wait"]
        return labels.map { Metric(label: $0, value: "—") }
    }

    private func readings(columns: Int) -> some View {
        let grid = Array(repeating: GridItem(.flexible(), spacing: 10), count: columns)
        return LazyVGrid(columns: grid, spacing: 10) {
            ForEach(displayedMetrics) { metric in
                VStack(alignment: .leading, spacing: 6) {
                    Text(metric.label)
                        .foregroundStyle(.secondary)
                    Text(metric.value)
                        .font(.system(.title3, design: .rounded, weight: .semibold))
                        .monospacedDigit()
                        .lineLimit(2)
                        .minimumScaleFactor(0.8)
                        .textSelection(.enabled)
                }
                .frame(maxWidth: .infinity, minHeight: 50, alignment: .leading)
                .panel()
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(metric.label)
                .accessibilityValue(monitor.metrics.isEmpty ? "Unavailable" : metric.value)
            }
        }
    }
}

@available(macOS 15.0, *)
extension View {
    func panel() -> some View {
        padding(14)
            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 12))
            .overlay {
                RoundedRectangle(cornerRadius: 12)
                    .strokeBorder(Color.primary.opacity(0.08))
            }
    }
}

// Only the monitor's bounded sequence of aggregate readings enters the plot.
// Use observation order on the x axis because update intervals can vary.
@available(macOS 15.0, *)
struct HistoryView: View {
    let title: String
    let values: [Double]
    let accent: Color
    let height: CGFloat

    private var high: Double { max(1, values.max() ?? 0) }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(title)
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                if let latest = values.last {
                    Text(formatted(latest))
                        .font(.headline.monospacedDigit())
                        .accessibilityLabel("Latest reading")
                        .accessibilityValue(formatted(latest))
                }
            }

            if values.isEmpty {
                VStack(spacing: 7) {
                    Image(systemName: "chart.xyaxis.line")
                        .font(.title2)
                        .accessibilityHidden(true)
                    Text("The chart will appear after the first reading.")
                        .multilineTextAlignment(.center)
                }
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, minHeight: height + 24)
            } else {
                plot
            }
        }
        .panel()
    }

    private var plot: some View {
        VStack(spacing: 6) {
            HStack(spacing: 10) {
                VStack(alignment: .trailing) {
                    Text(formatted(high))
                    Spacer()
                    Text("0")
                }
                GeometryReader { geo in
                    let size = geo.size
                    let points = coordinates(size)
                    ZStack {
                        VStack(spacing: 0) {
                            Divider()
                            Spacer()
                            Divider()
                            Spacer()
                            Divider()
                        }
                        Path { path in
                            path.addLines(points)
                        }
                        .stroke(accent, style: StrokeStyle(lineWidth: 2, lineJoin: .round))
                        if let last = points.last {
                            Circle().fill(accent).frame(width: 7, height: 7).position(last)
                        }
                    }
                }
                .padding(.vertical, 7)
                .padding(.horizontal, 4)
            }
            .frame(height: height)
            HStack {
                Text(values.count == 1 ? "1 reading" : "\(values.count) recent readings")
                Spacer()
                Text("Latest")
            }
        }
        .font(.caption.monospacedDigit())
        .foregroundStyle(.secondary)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityValue("\(values.count) readings, minimum \(formatted(values.min() ?? 0)), maximum \(formatted(values.max() ?? 0))")
    }

    private func coordinates(_ size: CGSize) -> [CGPoint] {
        let scale = high
        let step = size.width / CGFloat(max(values.count - 1, 1))
        return values.enumerated().map { index, value in
            let x = values.count == 1 ? size.width : CGFloat(index) * step
            let y = size.height * (1 - CGFloat(value / scale))
            return CGPoint(x: x, y: y)
        }
    }

    private func formatted(_ value: Double) -> String {
        value.formatted(.number.precision(.fractionLength(0...2)))
    }
}
