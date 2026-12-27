import UIKit
import UniformTypeIdentifiers

/**
 * R Drop Share — iOS Share Extension ("Send with R 💧").
 *
 * Appears in the iOS share sheet from Photos / Files / any app, like
 * AirDrop. Reads the paired laptop from the App Group (mirrored by
 * ConnectionManager), creates an offer, waits for the laptop accept
 * prompt, then uploads. Bytes move only after accept.
 *
 * NOTE: compile/signing/device verification pending (needs Xcode +
 * provisioning with the App Group entitlement). A PWA cannot appear
 * in the iOS share sheet; this native extension is the only route.
 */
final class ShareViewController: UIViewController {

    private let statusLabel = UILabel()
    private let progressView = UIProgressView(progressViewStyle: .default)

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.20, green: 0.15, blue: 0.10, alpha: 1)
        let title = UILabel()
        title.text = "💧 R Drop Share"
        title.textColor = .white
        title.font = .boldSystemFont(ofSize: 22)
        title.textAlignment = .center
        statusLabel.text = "Taiyaar karu chhu…"
        statusLabel.textColor = UIColor(red: 1, green: 0.91, blue: 0.79, alpha: 1)
        statusLabel.numberOfLines = 0
        statusLabel.textAlignment = .center
        let close = UIButton(type: .system)
        close.setTitle("Bandh kar", for: .normal)
        close.addTarget(self, action: #selector(closeTapped), for: .touchUpInside)
        let stack = UIStackView(arrangedSubviews: [title, statusLabel, progressView, close])
        stack.axis = .vertical
        stack.spacing = 18
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            stack.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 28),
            stack.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -28),
        ])
        Task { await runShare() }
    }

    @objc private func closeTapped() {
        extensionContext?.completeRequest(returningItems: nil)
    }

    private func say(_ msg: String) async {
        await MainActor.run { statusLabel.text = msg }
    }

    private struct StagedFile { let name: String; let url: URL; let size: Int64 }

    private func runShare() async {
        let group = UserDefaults(suiteName: "group.com.rcontrol.app")
        let host = (group?.string(forKey: "pcremote_host") ?? "")
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let pin = group?.string(forKey: "pcremote_pin") ?? ""
        guard !host.isEmpty, !pin.isEmpty else {
            await say("Pehla R Control app kholi ne laptop sathe pair kar bhai 📱")
            return
        }
        var staged: [StagedFile] = []
        var text = ""
        let items = (extensionContext?.inputItems as? [NSExtensionItem]) ?? []
        for item in items {
            for provider in item.attachments ?? [] {
                if staged.count >= 20 { break }
                if provider.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) {
                    if let file = await loadFile(provider) { staged.append(file) }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                    if let file = await loadImage(provider) { staged.append(file) }
                } else if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                    text = await loadText(provider) ?? text
                }
            }
        }
        guard !staged.isEmpty || !text.isEmpty else {
            await say("Share ma kai malyu nahi bhai 😅")
            return
        }
        do {
            await say("Laptop ne puchhu chhu… tya accept karje 👍🏻")
            let files: [[String: Any]] = staged.map {
                ["name": $0.name, "size": $0.size]
            }
            let offer = try await postJSON(
                "\(host)/api/drop-share/offers?pin=\(pin)",
                ["sender_name": "Rushi's iPhone", "sender_platform": "iOS",
                 "files": files, "text": text])
            guard let offerId = offer["id"] as? String else {
                throw NSError(domain: "RDropShare", code: 1,
                              userInfo: [NSLocalizedDescriptionKey: "Offer na banyu"])
            }
            var state = offer["status"] as? String ?? "pending"
            var tries = 0
            while state == "pending", tries < 60 {
                try await Task.sleep(nanoseconds: 2_000_000_000)
                tries += 1
                let st = try await getJSON(
                    "\(host)/api/drop-share/offers/\(offerId)?pin=\(pin)")
                state = st["status"] as? String ?? state
            }
            if state == "declined" {
                await say("Laptop par decline thai gayu bhai 😅")
                return
            }
            guard state == "accepted" || state == "completed" else {
                await say("Accept no jawab na malyo bhai ⏳")
                return
            }
            for (i, file) in staged.enumerated() {
                await say("Moklu chhu: \(file.name)…")
                try await upload(
                    "\(host)/api/drop-share/offers/\(offerId)/files/\(i)?pin=\(pin)",
                    file: file)
                await MainActor.run {
                    progressView.progress = Float(i + 1) / Float(max(1, staged.count))
                }
            }
            await say("Badhu laptop par pahonchi gayu bhai 🎉")
        } catch {
            await say("Na gayu bhai 😅 \(error.localizedDescription)")
        }
    }

    private func loadFile(_ provider: NSItemProvider) async -> StagedFile? {
        await withCheckedContinuation { continuation in
            provider.loadFileRepresentation(
                forTypeIdentifier: UTType.fileURL.identifier) { [weak self] url, _ in
                guard let self, let url else {
                    continuation.resume(returning: nil)
                    return
                }
                continuation.resume(returning: self.copyToTemp(url))
            }
        }
    }

    private func loadImage(_ provider: NSItemProvider) async -> StagedFile? {
        await withCheckedContinuation { continuation in
            provider.loadDataRepresentation(
                forTypeIdentifier: UTType.image.identifier) { data, _ in
                guard let data, data.count <= 1024 * 1024 * 1024 else {
                    continuation.resume(returning: nil)
                    return
                }
                let name = "photo-\(Int(Date().timeIntervalSince1970)).jpg"
                let dest = FileManager.default.temporaryDirectory
                    .appendingPathComponent(name)
                do {
                    try data.write(to: dest)
                    continuation.resume(returning: StagedFile(
                        name: name, url: dest, size: Int64(data.count)))
                } catch {
                    continuation.resume(returning: nil)
                }
            }
        }
    }

    private func loadText(_ provider: NSItemProvider) async -> String? {
        await withCheckedContinuation { continuation in
            provider.loadObject(ofClass: NSString.self) { object, _ in
                continuation.resume(returning: object as? String)
            }
        }
    }

    private func copyToTemp(_ url: URL) -> StagedFile? {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let name = url.lastPathComponent.isEmpty ? "shared-file.bin" : url.lastPathComponent
        let dest = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(UUID().uuidString)-\(name)")
        do {
            try FileManager.default.copyItem(at: url, to: dest)
            let size = (try? FileManager.default.attributesOfItem(
                atPath: dest.path)[.size] as? Int64) ?? 0
            if size > 1024 * 1024 * 1024 {
                try? FileManager.default.removeItem(at: dest)
                return nil
            }
            return StagedFile(name: name, url: dest, size: size)
        } catch {
            return nil
        }
    }

    private func postJSON(_ urlString: String,
                          _ body: [String: Any]) async throws -> [String: Any] {
        guard let url = URL(string: urlString) else { throw URLError(.badURL) }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, _) = try await URLSession.shared.data(for: req)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    private func getJSON(_ urlString: String) async throws -> [String: Any] {
        guard let url = URL(string: urlString) else { throw URLError(.badURL) }
        let (data, _) = try await URLSession.shared.data(from: url)
        return (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    private func upload(_ urlString: String, file: StagedFile) async throws {
        guard let url = URL(string: urlString) else { throw URLError(.badURL) }
        let boundary = "RDropShare\(UUID().uuidString)"
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("multipart/form-data; boundary=\(boundary)",
                     forHTTPHeaderField: "Content-Type")
        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(file.name)\"\r\n"
            .data(using: .utf8)!)
        body.append("Content-Type: application/octet-stream\r\n\r\n".data(using: .utf8)!)
        body.append(try Data(contentsOf: file.url))
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        let (_, response) = try await URLSession.shared.upload(for: req, from: body)
        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            throw NSError(domain: "RDropShare", code: http.statusCode,
                          userInfo: [NSLocalizedDescriptionKey: "HTTP \(http.statusCode)"])
        }
    }
}
