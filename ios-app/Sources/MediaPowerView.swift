import SwiftUI

struct MediaPowerView: View {
    @EnvironmentObject var manager: ConnectionManager
    @State private var pendingPowerAction: String?

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                GroupBox("Media & Volume") {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 3), spacing: 10) {
                        mediaBtn("Prev", action: "prev")
                        mediaBtn("Play/Pause", action: "play_pause")
                        mediaBtn("Next", action: "next")
                        mediaBtn("Vol -", action: "vol_down")
                        mediaBtn("Mute", action: "mute")
                        mediaBtn("Vol +", action: "vol_up")
                    }
                    .padding(.top, 6)
                }

                GroupBox {
                    if let s = manager.stats {
                        LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                            statCard("CPU", "\(Int(s.cpu_percent))%")
                            statCard("RAM", "\(Int(s.ram_percent))% (\(s.ram_used_gb)/\(s.ram_total_gb) GB)")
                            statCard("Disk", "\(Int(s.disk_percent))%")
                            statCard("Battery", s.battery_percent.map { "\(Int($0))%" } ?? "AC")
                        }
                        .padding(.top, 6)
                    } else {
                        Text("Tap Refresh to load PC stats.")
                            .foregroundStyle(.secondary)
                    }
                } label: {
                    HStack {
                        Text("System Monitor")
                        Spacer()
                        Button("Refresh") {
                            Task { await manager.refreshStats() }
                        }
                        .font(.caption)
                    }
                }

                GroupBox("Power Controls") {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                        Button("Lock PC") { Task { await manager.runPowerAction("lock") } }
                            .buttonStyle(.bordered)
                        Button("Sleep") { Task { await manager.runPowerAction("sleep") } }
                            .buttonStyle(.bordered)
                        Button("Restart", role: .destructive) { pendingPowerAction = "restart" }
                            .buttonStyle(.bordered)
                        Button("Shutdown", role: .destructive) { pendingPowerAction = "shutdown" }
                            .buttonStyle(.bordered)
                    }
                    .padding(.top, 6)
                }
            }
            .padding()
        }
        .alert("Confirm Power Action", isPresented: Binding(
            get: { pendingPowerAction != nil },
            set: { if !$0 { pendingPowerAction = nil } }
        )) {
            Button("Cancel", role: .cancel) { pendingPowerAction = nil }
            Button("Confirm", role: .destructive) {
                if let action = pendingPowerAction {
                    Task { await manager.runPowerAction(action) }
                }
                pendingPowerAction = nil
            }
        } message: {
            Text("Are you sure you want to \(pendingPowerAction ?? "") your Windows PC?")
        }
    }

    private func mediaBtn(_ title: String, action: String) -> some View {
        Button(title) {
            manager.send(["type": "media", "action": action])
        }
        .buttonStyle(.bordered)
        .frame(maxWidth: .infinity)
    }

    private func statCard(_ title: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.headline)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Color(white: 0.14))
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}
