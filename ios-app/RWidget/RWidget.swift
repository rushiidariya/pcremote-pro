import SwiftUI
import WidgetKit

/**
 * R home-screen / lock-screen widget (small + medium).
 * Shows pairing status from the App Group; tap opens R Control.
 * Compile/signing/device verification pending (Xcode + provisioning).
 */
struct REntry: TimelineEntry {
    let date: Date
    let paired: Bool
    let host: String
}

struct RProvider: TimelineProvider {
    func placeholder(in context: Context) -> REntry {
        REntry(date: Date(), paired: false, host: "")
    }

    func getSnapshot(in context: Context,
                     completion: @escaping (REntry) -> Void) {
        completion(currentEntry())
    }

    func getTimeline(in context: Context,
                     completion: @escaping (Timeline<REntry>) -> Void) {
        let next = Calendar.current.date(byAdding: .minute, value: 30, to: Date())
            ?? Date().addingTimeInterval(1800)
        completion(Timeline(entries: [currentEntry()], policy: .after(next)))
    }

    private func currentEntry() -> REntry {
        let group = UserDefaults(suiteName: "group.com.rcontrol.app")
        let host = group?.string(forKey: "pcremote_host") ?? ""
        let pin = group?.string(forKey: "pcremote_pin") ?? ""
        return REntry(date: Date(), paired: !host.isEmpty && !pin.isEmpty, host: host)
    }
}

struct RWidgetView: View {
    var entry: REntry
    @Environment(\.widgetFamily) var family

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("💧 R")
                .font(.system(size: family == .systemSmall ? 30 : 36, weight: .bold))
            Text(entry.paired ? "Laptop sathe pair chhe" : "Pair karva tap kar")
                .font(.caption)
                .foregroundColor(.secondary)
            if family != .systemSmall {
                Text("Share file mokalva: koi pan app ma Share → Send with R")
                    .font(.caption2)
                    .foregroundColor(.secondary)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .padding()
        .widgetURL(URL(string: "rcontrol://share"))
    }
}

struct RWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "RWidget", provider: RProvider()) { entry in
            RWidgetView(entry: entry)
        }
        .configurationDisplayName("R Control")
        .description("Laptop status ane R Drop Share")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

@main
struct RWidgetBundle: WidgetBundle {
    var body: some Widget {
        RWidget()
    }
}
