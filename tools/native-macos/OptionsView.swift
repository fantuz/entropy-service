import AppKit
import SwiftUI

// Every option of the bundled command-line tool, listed from its own help
// text. Values are checked by that tool when the session starts, so this
// window never keeps a second copy of its validation rules.
@available(macOS 15.0, *)
@MainActor
struct OptionsView: View {
    @ObservedObject var monitor: Monitor
    @Environment(\.dismiss) private var dismiss
    @State private var search = ""
    @State private var settingUpHTTPS = false

    private var visible: [OptionEntry] {
        let words = search.trimmingCharacters(in: .whitespaces).lowercased()
        guard !words.isEmpty else { return monitor.entries }
        return monitor.entries.filter { entry in
            entry.option.name.contains(words) || entry.option.usage.lowercased().contains(words)
                || entry.group.lowercased().contains(words)
        }
    }

    private var groups: [String] {
        var seen: [String] = []
        for entry in visible where !seen.contains(entry.group) {
            seen.append(entry.group)
        }
        return seen
    }

    private var summary: String {
        let editable = monitor.entries.filter { $0.locked == nil }.count
        let changed = monitor.changedOptions
        return "\(editable) of \(monitor.entries.count) editable · \(changed) changed"
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            content
            Divider()
            footer
        }
        .frame(minWidth: 620, idealWidth: 720, minHeight: 480, idealHeight: 640)
        .task {
            await monitor.loadOptions()
        }
        .sheet(isPresented: $settingUpHTTPS) {
            CertificateView(monitor: monitor)
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(monitor.role == "server" ? "Server options" : "Client options")
                    .font(.title2.bold())
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                if !monitor.entries.isEmpty {
                    Text(summary)
                        .foregroundStyle(.secondary)
                        .monospacedDigit()
                }
            }
            if monitor.role == "server" {
                Button {
                    monitor.forgetIdentityNote()
                    settingUpHTTPS = true
                } label: {
                    Label("Set Up HTTPS…", systemImage: "lock.shield")
                }
                .help("Create a self-signed certificate and turn on the HTTPS listener for this Mac")
            }
            TextField("Search options", text: $search, prompt: Text("Search by name or description"))
                .textFieldStyle(.roundedBorder)
                .accessibilityLabel("Search options")
            Text((monitor.role == "server"
                  ? "Unchanged options keep the local profile: this Mac only, no HTTPS and no LAB routes. "
                  : "Unchanged options keep the local profile: the server on this Mac, 1 MiB frames over WebSocket. ")
                 + "Your changes are checked by the tool itself when you start.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(18)
    }

    @ViewBuilder private var content: some View {
        if let problem = monitor.catalogProblem {
            ContentUnavailableView("Options unavailable", systemImage: "exclamationmark.triangle",
                                   description: Text(problem))
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if monitor.entries.isEmpty {
            ProgressView("Reading options…")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if visible.isEmpty {
            ContentUnavailableView.search(text: search)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            List {
                ForEach(groups, id: \.self) { group in
                    Section(group) {
                        ForEach(visible.filter { $0.group == group }) { entry in
                            OptionRow(entry: entry, changed: monitor.changed(entry),
                                      value: Binding(get: { monitor.value(of: entry) },
                                                     set: { monitor.set($0, for: entry) }),
                                      reset: { monitor.set(entry.base, for: entry) })
                        }
                    }
                }
            }
            .listStyle(.inset)
        }
    }

    private var footer: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(monitor.commandLine)
                .font(.system(.caption, design: .monospaced))
                .lineLimit(3)
                .truncationMode(.middle)
                .textSelection(.enabled)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityLabel("Command")
                .accessibilityValue(monitor.commandLine)
            HStack {
                Button("Reset All") {
                    monitor.resetOptions()
                }
                .disabled(monitor.changedOptions == 0)
                Button("Copy Command") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(monitor.commandLine, forType: .string)
                }
                .help("Copy the equivalent Terminal command")
                Spacer()
                Button("Done") {
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(18)
    }
}

@available(macOS 15.0, *)
@MainActor
private struct OptionRow: View {
    let entry: OptionEntry
    let changed: Bool
    @Binding var value: String
    let reset: () -> Void

    private var choices: [String] {
        entry.choices.contains(value) ? entry.choices : entry.choices + [value]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Text("-" + entry.option.name)
                    .font(.system(.body, design: .monospaced))
                    .fontWeight(changed ? .semibold : .regular)
                    .textSelection(.enabled)
                if changed {
                    Text("Changed")
                        .font(.caption)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.accentColor.opacity(0.18), in: Capsule())
                }
                Spacer(minLength: 12)
                control
                if changed {
                    Button("Reset", action: reset)
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Reset " + entry.option.name)
                }
            }
            Text(entry.locked ?? entry.option.usage)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder private var control: some View {
        if entry.locked != nil {
            Image(systemName: "lock")
                .foregroundStyle(.secondary)
                .accessibilityLabel("Not editable")
        } else if entry.option.kind == .toggle {
            Toggle(entry.option.name, isOn: Binding(get: { value == "true" },
                                                    set: { value = $0 ? "true" : "false" }))
                .labelsHidden()
                .toggleStyle(.switch)
        } else if !entry.choices.isEmpty {
            Picker(entry.option.name, selection: $value) {
                ForEach(choices, id: \.self) { choice in
                    Text(choice).tag(choice)
                }
            }
            .labelsHidden()
            .frame(width: 230)
        } else {
            HStack(spacing: 6) {
                TextField(entry.option.name, text: $value, prompt: Text(entry.base.isEmpty ? "Not set" : entry.base))
                    .labelsHidden()
                    .textFieldStyle(.roundedBorder)
                    .font(.system(.body, design: .monospaced))
                    .frame(width: entry.path == .none ? 230 : 160)
                    .accessibilityLabel(entry.option.name)
                if entry.path != .none {
                    Button("Choose…") {
                        choose()
                    }
                    .accessibilityLabel("Choose a file for " + entry.option.name)
                }
            }
        }
    }

    // Only the chosen path is kept. The file is opened by the tool, not here.
    private func choose() {
        let panel: NSSavePanel
        if entry.path == .open {
            let open = NSOpenPanel()
            open.canChooseFiles = true
            open.canChooseDirectories = false
            open.allowsMultipleSelection = false
            panel = open
        } else {
            panel = NSSavePanel()
        }
        panel.message = "-" + entry.option.name
        if panel.runModal() == .OK, let url = panel.url {
            value = url.path
        }
    }
}
