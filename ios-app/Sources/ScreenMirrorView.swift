import SwiftUI

struct ScreenMirrorView: View {
    @EnvironmentObject var manager: ConnectionManager
    @State private var fps: Double = 60
    @State private var quality: Double = 55
    @State private var selectedMonitor: Int = 1

    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Button(manager.isStreaming ? "Stop" : "Start 60 FPS") {
                    if manager.isStreaming {
                        manager.stopScreenStream()
                    } else {
                        manager.startScreenStream(fps: Int(fps), quality: Int(quality), monitor: selectedMonitor)
                    }
                }
                .buttonStyle(.borderedProminent)

                if manager.monitorCount > 1 {
                    Picker("Monitor", selection: $selectedMonitor) {
                        ForEach(1...manager.monitorCount, id: \.self) { idx in
                            Text("M\(idx)").tag(idx)
                        }
                    }
                    .pickerStyle(.segmented)
                    .frame(maxWidth: 110)
                    .onChange(of: selectedMonitor) { newVal in
                        if manager.isStreaming {
                            manager.startScreenStream(fps: Int(fps), quality: Int(quality), monitor: newVal)
                        }
                    }
                }

                Spacer()
                Text("\(Int(fps)) FPS")
                    .font(.caption.monospacedDigit())
                Slider(value: $fps, in: 15...60, step: 5)
                    .frame(width: 95)
            }

            GeometryReader { geo in
                ZStack {
                    Color.black
                    if let image = manager.latestFrame {
                        Image(uiImage: image)
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: geo.size.width, maxHeight: geo.size.height)
                            .gesture(
                                SpatialTapGesture()
                                    .onEnded { value in
                                        let nx = max(0, min(1, value.location.x / max(1, geo.size.width)))
                                        let ny = max(0, min(1, value.location.y / max(1, geo.size.height)))
                                        manager.send([
                                            "type": "screen_tap",
                                            "nx": nx,
                                            "ny": ny,
                                            "button": "left",
                                            "monitor": selectedMonitor,
                                        ])
                                    }
                            )
                    } else {
                        Text("Tap Start 60 FPS to mirror your Windows PC screen.\nTap anywhere on the stream to click.")
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                            .padding()
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: 14))
            }
        }
        .padding()
        .onDisappear {
            manager.stopScreenStream()
        }
    }
}
