import AVFoundation
import MediaPlayer
import SwiftUI

@MainActor
final class PhysicalVolumeManager: NSObject, ObservableObject {
    @Published var enabled: Bool = UserDefaults.standard.object(forKey: "rc_hw_volume") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(enabled, forKey: "rc_hw_volume")
        }
    }

    private var volumeObservation: NSKeyValueObservation?
    private var lastVolume: Float = 0.5
    private var ignoreNextChange = false
    private var onVolumeStep: ((String) -> Void)?
    private weak var hiddenSlider: UISlider?

    func attachHiddenVolumeView() -> UIView {
        let volView = MPVolumeView(frame: CGRect(x: -1000, y: -1000, width: 1, height: 1))
        volView.alpha = 0.01
        for sub in volView.subviews {
            if let slider = sub as? UISlider {
                hiddenSlider = slider
                break
            }
        }
        return volView
    }

    func start(onStep: @escaping (String) -> Void) {
        self.onVolumeStep = onStep
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.ambient, options: [.mixWithOthers])
        try? session.setActive(true)
        lastVolume = session.outputVolume

        volumeObservation = session.observe(\.outputVolume, options: [.new]) { [weak self] _, change in
            guard let newVal = change.newValue else { return }
            Task { @MainActor in
                self?.handleVolumeChange(newVal)
            }
        }
    }

    func stop() {
        volumeObservation?.invalidate()
        volumeObservation = nil
    }

    private func handleVolumeChange(_ newVal: Float) {
        if ignoreNextChange {
            ignoreNextChange = false
            lastVolume = newVal
            return
        }
        guard enabled else {
            lastVolume = newVal
            return
        }

        if newVal > lastVolume + 0.005 {
            onVolumeStep?("vol_up")
        } else if newVal < lastVolume - 0.005 {
            onVolumeStep?("vol_down")
        }

        // Keep iPhone volume near midpoint if user hits edges so physical buttons keep firing
        if newVal >= 0.94 || newVal <= 0.06, let slider = hiddenSlider {
            ignoreNextChange = true
            slider.value = 0.5
            lastVolume = 0.5
        } else {
            lastVolume = newVal
        }
    }
}

struct HiddenVolumeCaptureView: UIViewRepresentable {
    @ObservedObject var volumeManager: PhysicalVolumeManager

    func makeUIView(context: Context) -> UIView {
        volumeManager.attachHiddenVolumeView()
    }

    func updateUIView(_ uiView: UIView, context: Context) {}
}
