import SwiftUI
import UIKit

struct TrackpadView: View {
    @EnvironmentObject var manager: ConnectionManager
    @State private var inputText = ""
    @State private var lastLocation: CGPoint?
    @State private var dragLocked = false

    private let haptic = UIImpactFeedbackGenerator(style: .light)

    var body: some View {
        VStack(spacing: 10) {
            ZStack(alignment: .bottom) {
                RoundedRectangle(cornerRadius: 18)
                    .fill(Color(white: 0.12))
                    .overlay(
                        RoundedRectangle(cornerRadius: 18)
                            .stroke(Color.blue.opacity(0.35), lineWidth: 1)
                    )
                Text("Drag to move cursor • Tap to click")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .padding(.bottom, 12)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { value in
                        if let prev = lastLocation {
                            let dx = (value.location.x - prev.x) * manager.sensitivity
                            let dy = (value.location.y - prev.y) * manager.sensitivity
                            manager.send(["type": "mouse_move", "dx": dx, "dy": dy])
                        }
                        lastLocation = value.location
                    }
                    .onEnded { value in
                        let dist = hypot(value.translation.width, value.translation.height)
                        if dist < 5 {
                            haptic.impactOccurred()
                            manager.send(["type": "mouse_click", "button": "left"])
                        }
                        lastLocation = nil
                    }
            )

            HStack {
                Text("Sensitivity \(String(format: "%.1fx", manager.sensitivity))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Slider(value: $manager.sensitivity, in: 0.8...3.5, step: 0.1) { _ in
                    manager.saveSensitivity()
                }
            }

            HStack(spacing: 10) {
                Button("Left Click") {
                    haptic.impactOccurred()
                    manager.send(["type": "mouse_click", "button": "left"])
                }
                .buttonStyle(.bordered)
                .frame(maxWidth: .infinity)

                Button(dragLocked ? "Drag: On" : "Drag: Off") {
                    dragLocked.toggle()
                    haptic.impactOccurred()
                    manager.send(["type": dragLocked ? "mouse_down" : "mouse_up", "button": "left"])
                }
                .buttonStyle(.borderedProminent)
                .tint(dragLocked ? .blue : .gray)
                .frame(maxWidth: .infinity)

                Button("Right Click") {
                    haptic.impactOccurred()
                    manager.send(["type": "mouse_click", "button": "right"])
                }
                .buttonStyle(.bordered)
                .frame(maxWidth: .infinity)
            }

            HStack {
                TextField("Type text to send...", text: $inputText)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit { sendText() }
                Button("Send") { sendText() }
                    .buttonStyle(.borderedProminent)
            }

            LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 4), spacing: 8) {
                shortcutButton("Esc", key: "esc")
                shortcutButton("Tab", key: "tab")
                shortcutButton("Win", key: "win")
                shortcutButton("⌫", key: "backspace")
                shortcutButton("↵", key: "enter")
                hotkeyButton("Copy", keys: ["ctrl", "c"])
                hotkeyButton("Paste", keys: ["ctrl", "v"])
                hotkeyButton("Alt+Tab", keys: ["alt", "tab"])
            }
        }
        .padding()
    }

    private func sendText() {
        guard !inputText.isEmpty else { return }
        manager.send(["type": "key_text", "text": inputText])
        inputText = ""
    }

    private func shortcutButton(_ title: String, key: String) -> some View {
        Button(title) {
            manager.send(["type": "key_press", "key": key])
        }
        .buttonStyle(.bordered)
        .frame(maxWidth: .infinity)
    }

    private func hotkeyButton(_ title: String, keys: [String]) -> some View {
        Button(title) {
            manager.send(["type": "hotkey", "keys": keys])
        }
        .buttonStyle(.bordered)
        .frame(maxWidth: .infinity)
    }
}
