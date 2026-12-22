import CoreMotion
import SwiftUI
import UIKit

@MainActor
final class AwakeBrightnessManager: ObservableObject {
    @Published var keepAwake: Bool = UserDefaults.standard.object(forKey: "rc_keep_awake") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(keepAwake, forKey: "rc_keep_awake")
            applyIdleTimer()
        }
    }

    @Published var autoDimWhenFlat: Bool = UserDefaults.standard.object(forKey: "rc_auto_dim") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(autoDimWhenFlat, forKey: "rc_auto_dim")
            if !autoDimWhenFlat {
                restoreBrightness()
            }
        }
    }

    @Published var isDimmed: Bool = false

    private let motion = CMMotionManager()
    private var normalBrightness: CGFloat = UIScreen.main.brightness
    private var flatSince: Date?
    private var isConnected: Bool = false

    func setConnected(_ connected: Bool) {
        isConnected = connected
        applyIdleTimer()
    }

    func applyIdleTimer() {
        UIApplication.shared.isIdleTimerDisabled = keepAwake
    }

    func startMonitoring() {
        normalBrightness = max(0.25, UIScreen.main.brightness)
        applyIdleTimer()
        guard motion.isDeviceMotionAvailable else { return }
        motion.deviceMotionUpdateInterval = 0.5
        motion.startDeviceMotionUpdates(to: .main) { [weak self] data, _ in
            Task { @MainActor in
                self?.processMotion(data)
            }
        }
    }

    func stopMonitoring() {
        motion.stopDeviceMotionUpdates()
        restoreBrightness()
        UIApplication.shared.isIdleTimerDisabled = false
    }

    func registerUserTouch() {
        flatSince = nil
        if isDimmed {
            restoreBrightness()
        }
    }

    private func processMotion(_ data: CMDeviceMotion?) {
        guard keepAwake && autoDimWhenFlat, let data else {
            if isDimmed { restoreBrightness() }
            return
        }
        let g = data.gravity
        let rot = data.rotationRate
        let isFlat = abs(g.z) > 0.92
        let isStill = abs(rot.x) < 0.08 && abs(rot.y) < 0.08 && abs(rot.z) < 0.08

        if isFlat && isStill {
            if flatSince == nil {
                flatSince = Date()
            } else if let start = flatSince, Date().timeIntervalSince(start) >= 3.5, !isDimmed {
                normalBrightness = max(0.2, UIScreen.main.brightness)
                UIScreen.main.brightness = 0.02
                isDimmed = true
            }
        } else {
            flatSince = nil
            if isDimmed {
                restoreBrightness()
            }
        }
    }

    func restoreBrightness() {
        if isDimmed {
            UIScreen.main.brightness = normalBrightness
            isDimmed = false
        }
    }
}
