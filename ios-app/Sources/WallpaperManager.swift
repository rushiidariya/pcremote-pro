import SwiftUI
import UIKit
import Vision

@MainActor
final class WallpaperManager: ObservableObject {
    @Published var customImage: UIImage?
    @Published var subjectCenter: CGPoint = CGPoint(x: 0.5, y: 0.5)

    @AppStorage("wp_smart_subject") var smartSubjectFraming: Bool = true
    @AppStorage("wp_zoom") var zoomScale: Double = 1.0
    @AppStorage("wp_offset_x") var offsetX: Double = 0.0
    @AppStorage("wp_offset_y") var offsetY: Double = 0.0
    @AppStorage("wp_brightness") var brightness: Double = 0.92
    @AppStorage("wp_blur") var blurRadius: Double = 0.0

    private var savedURL: URL {
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return docs.appendingPathComponent("custom_wallpaper.jpg")
    }

    init() {
        loadSaved()
    }

    func loadSaved() {
        if let data = try? Data(contentsOf: savedURL), let img = UIImage(data: data) {
            customImage = img
            analyzeMainSubject(of: img)
        } else if let defImg = UIImage(named: "DefaultWallpaper") {
            analyzeMainSubject(of: defImg)
        }
    }

    func save(data: Data) {
        if let img = UIImage(data: data), let jpg = img.jpegData(compressionQuality: 0.92) {
            try? jpg.write(to: savedURL)
            customImage = img
            offsetX = 0
            offsetY = 0
            zoomScale = 1.0
            analyzeMainSubject(of: img)
        }
    }

    func saveFromFileURL(_ url: URL) {
        let granted = url.startAccessingSecurityScopedResource()
        defer { if granted { url.stopAccessingSecurityScopedResource() } }
        if let data = try? Data(contentsOf: url) {
            save(data: data)
        }
    }

    func resetToDefault() {
        try? FileManager.default.removeItem(at: savedURL)
        customImage = nil
        zoomScale = 1.0
        offsetX = 0
        offsetY = 0
        brightness = 0.92
        blurRadius = 0
        if let defImg = UIImage(named: "DefaultWallpaper") {
            analyzeMainSubject(of: defImg)
        } else {
            subjectCenter = CGPoint(x: 0.5, y: 0.5)
        }
    }

    /// Uses Apple Vision attention-based saliency to find the main subject so rotation never cuts it off.
    func analyzeMainSubject(of image: UIImage) {
        guard let cgImage = image.cgImage else {
            subjectCenter = CGPoint(x: 0.5, y: 0.5)
            return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let req = VNGenerateAttentionBasedSaliencyImageRequest()
            let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
            var center = CGPoint(x: 0.5, y: 0.5)
            if (try? handler.perform([req])) != nil,
               let obs = req.results?.first as? VNSaliencyImageObservation,
               let salient = obs.salientObjects?.first {
                let box = salient.boundingBox
                // Vision origin is bottom-left; convert Y to top-left
                center = CGPoint(x: box.midX, y: 1.0 - box.midY)
            }
            Task { @MainActor in
                self?.subjectCenter = center
            }
        }
    }

    /// Computes edge-to-edge smart offset that keeps the detected main subject centered without any black bars.
    func smartEdgeToEdgeOffset(imageSize: CGSize, viewportSize: CGSize) -> CGSize {
        guard imageSize.width > 0, imageSize.height > 0, viewportSize.width > 0, viewportSize.height > 0 else {
            return .zero
        }
        let scaleFill = max(viewportSize.width / imageSize.width, viewportSize.height / imageSize.height) * CGFloat(zoomScale)
        let drawnW = imageSize.width * scaleFill
        let drawnH = imageSize.height * scaleFill
        let maxShiftX = max(0, (drawnW - viewportSize.width) / 2.0)
        let maxShiftY = max(0, (drawnH - viewportSize.height) / 2.0)

        var targetX: CGFloat = 0
        var targetY: CGFloat = 0
        if smartSubjectFraming {
            targetX = (0.5 - subjectCenter.x) * drawnW
            targetY = (0.5 - subjectCenter.y) * drawnH
        }
        targetX += CGFloat(offsetX) * maxShiftX
        targetY += CGFloat(offsetY) * maxShiftY

        // Clamp strictly within overflow bounds so ZERO black bars can ever appear
        let clampedX = min(maxShiftX, max(-maxShiftX, targetX))
        let clampedY = min(maxShiftY, max(-maxShiftY, targetY))
        return CGSize(width: clampedX, height: clampedY)
    }
}
