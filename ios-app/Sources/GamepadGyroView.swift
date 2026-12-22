import CoreMotion
import SwiftUI

final class GyroManager: ObservableObject {
    @Published var isActive = false
    private let motion = CMMotionManager()

    func start(onUpdate: @escaping (Double, Double) -> Void) {
        guard motion.isDeviceMotionAvailable else { return }
        motion.deviceMotionUpdateInterval = 1.0 / 30.0
        motion.startDeviceMotionUpdates(to: .main) { data, _ in
            guard let att = data?.attitude else { return }
            let beta = att.pitch * 180.0 / .pi
            let gamma = att.roll * 180.0 / .pi
            onUpdate(beta, gamma)
        }
        isActive = true
    }

    func stop() {
        motion.stopDeviceMotionUpdates()
        isActive = false
    }
}

struct GamepadGyroView: View {
    @EnvironmentObject var manager: ConnectionManager
    @StateObject private var gyro = GyroManager()
    @State private var gyroMode = "mouse"

    var body: some View {
        VStack(spacing: 16) {
            HStack {
                Picker("Mode", selection: $gyroMode) {
                    Text("Air Mouse").tag("mouse")
                    Text("Steering").tag("steering")
                }
                .pickerStyle(.segmented)

                Button(gyro.isActive ? "Stop Gyro" : "Start Gyro") {
                    if gyro.isActive {
                        gyro.stop()
                    } else {
                        gyro.start { beta, gamma in
                            manager.send(["type": "gyro", "beta": beta, "gamma": gamma, "mode": gyroMode])
                        }
                    }
                }
                .buttonStyle(.borderedProminent)
                .tint(gyro.isActive ? .red : .blue)
            }

            HStack(spacing: 10) {
                gpButton("LB", code: "LB")
                gpButton("BACK", code: "BACK")
                gpButton("START", code: "START")
                gpButton("RB", code: "RB")
            }

            Spacer()

            HStack(spacing: 24) {
                VStack(spacing: 8) {
                    gpButton("▲", code: "UP")
                    HStack(spacing: 8) {
                        gpButton("◀", code: "LEFT")
                        gpButton("▶", code: "RIGHT")
                    }
                    gpButton("▼", code: "DOWN")
                }

                Spacer()

                VStack(spacing: 8) {
                    gpButton("Y", code: "Y", color: .yellow)
                    HStack(spacing: 8) {
                        gpButton("X", code: "X", color: .blue)
                        gpButton("B", code: "B", color: .red)
                    }
                    gpButton("A", code: "A", color: .green)
                }
            }
            .padding(.horizontal)

            Spacer()
        }
        .padding()
        .onDisappear {
            if gyro.isActive { gyro.stop() }
        }
    }

    private func gpButton(_ label: String, code: String, color: Color = .secondary) -> some View {
        Text(label)
            .font(.headline)
            .frame(minWidth: 54, minHeight: 50)
            .background(color.opacity(0.22))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(color, lineWidth: 1.5))
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { _ in
                        manager.send(["type": "gamepad_button", "button": code, "pressed": true])
                    }
                    .onEnded { _ in
                        manager.send(["type": "gamepad_button", "button": code, "pressed": false])
                    }
            )
    }
}
