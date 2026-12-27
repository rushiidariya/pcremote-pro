import Foundation
import SwiftUI
import UIKit

struct SystemStats: Codable {
    let cpu_percent: Double
    let ram_percent: Double
    let ram_used_gb: Double
    let ram_total_gb: Double
    let disk_percent: Double
    let battery_percent: Double?
    let battery_plugged: Bool?
}

struct SharedFileItem: Codable, Identifiable {
    var id: String { name }
    let name: String
    let size: Int
    let modified: Int
}

struct FileListResponse: Codable {
    let directory: String
    let files: [SharedFileItem]
}

struct PairedPC: Codable, Identifiable, Equatable {
    var id: String { deviceId }
    let deviceId: String
    var hostname: String
    var hostURL: String
    var pin: String
}

@MainActor
final class ConnectionManager: ObservableObject {
    @Published var hostURL: String = UserDefaults.standard.string(forKey: "pcremote_host") ?? "http://192.168.1.73:8765"
    @Published var pin: String = UserDefaults.standard.string(forKey: "pcremote_pin") ?? ""
    // Default sensitivity 3.0x per user preference
    @Published var sensitivity: Double = UserDefaults.standard.object(forKey: "rc_sens_v33") as? Double ?? 3.0
    @Published var hapticsEnabled: Bool = UserDefaults.standard.object(forKey: "rc_haptics") as? Bool ?? true {
        didSet { UserDefaults.standard.set(hapticsEnabled, forKey: "rc_haptics") }
    }
    @Published var controlAllConnected: Bool = false

    @Published var pairedPCs: [PairedPC] = []
    @Published var connectedDeviceIds: Set<String> = []
    @Published var activeDeviceId: String = ""

    @Published var isConnected: Bool = false
    @Published var statusText: String = "Not connected"
    @Published var latencyMs: Int?
    @Published var monitorCount: Int = 1
    @Published var errorMessage: String = ""
    @Published var uploadStatus: String = ""
    @Published var latestFrame: UIImage?
    @Published var isStreaming: Bool = false
    @Published var stats: SystemStats?
    @Published var files: [SharedFileItem] = []

    let discovery = DeviceDiscoveryManager()

    private var controlSockets: [String: URLSessionWebSocketTask] = [:]
    private var screenTask: URLSessionWebSocketTask?
    private var pingTimer: Timer?
    private let session = URLSession(configuration: .default)
    private let pairedKey = "rc_paired_pcs_v33"

    init() {
        loadPairedPCs()
        discovery.onDiscovered = { [weak self] pc in
            Task { @MainActor in
                await self?.handleDiscoveredPC(pc)
            }
        }
        discovery.startListening()
    }

    var activePC: PairedPC? {
        pairedPCs.first(where: { $0.deviceId == activeDeviceId })
    }

    private func loadPairedPCs() {
        if let data = UserDefaults.standard.data(forKey: pairedKey),
           let decoded = try? JSONDecoder().decode([PairedPC].self, from: data) {
            pairedPCs = decoded
            if let first = pairedPCs.first {
                activeDeviceId = first.deviceId
                hostURL = first.hostURL
                pin = first.pin
            }
        }
    }

    private func savePairedPCs() {
        if let data = try? JSONEncoder().encode(pairedPCs) {
            UserDefaults.standard.set(data, forKey: pairedKey)
            // Mirror for the Share Extension / Widget (App Group), so
            // "Send with R" in the iOS share sheet knows the paired laptop.
            let group = UserDefaults(suiteName: "group.com.rcontrol.app")
            group?.set(data, forKey: pairedKey)
            group?.set(hostURL, forKey: "pcremote_host")
            group?.set(pin, forKey: "pcremote_pin")
        }
    }

    func saveSensitivity() {
        UserDefaults.standard.set(sensitivity, forKey: "rc_sens_v33")
    }

    private func cleanHost(_ raw: String) -> String {
        raw.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }

    private func wsURL(base: String, path: String) -> URL? {
        let b = cleanHost(base)
        let wsBase: String
        if b.hasPrefix("https://") {
            wsBase = "wss://" + b.dropFirst("https://".count)
        } else if b.hasPrefix("http://") {
            wsBase = "ws://" + b.dropFirst("http://".count)
        } else {
            wsBase = "ws://" + b
        }
        return URL(string: wsBase + path)
    }

    /// Auto-updates IP and auto-connects whenever a remembered Windows PC boots up with a new IP!
    private func handleDiscoveredPC(_ pc: DiscoveredPC) async {
        guard let idx = pairedPCs.firstIndex(where: { $0.deviceId == pc.deviceId }) else { return }
        let updatedURL = pc.urlString
        let urlChanged = pairedPCs[idx].hostURL != updatedURL
        pairedPCs[idx].hostURL = updatedURL
        pairedPCs[idx].hostname = pc.hostname
        if urlChanged { savePairedPCs() }

        if !connectedDeviceIds.contains(pc.deviceId) {
            await connectTo(host: updatedURL, pin: pairedPCs[idx].pin, silent: true)
        }
    }

    func reconnectIfNeeded() async {
        for pc in pairedPCs {
            if !connectedDeviceIds.contains(pc.deviceId) {
                await connectTo(host: pc.hostURL, pin: pc.pin, silent: true)
            }
        }
    }

    func connect(silent: Bool = false) async {
        await connectTo(host: hostURL, pin: pin, silent: silent)
    }

    func connectTo(host rawHost: String, pin rawPin: String, silent: Bool = false) async {
        if !silent { errorMessage = "" }
        let base = cleanHost(rawHost)
        let trimmedPin = rawPin.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedPin.isEmpty else {
            if !silent { errorMessage = "Enter the 6-digit PIN from your PC." }
            return
        }
        guard let authURL = URL(string: "\(base)/api/auth?pin=\(trimmedPin)") else {
            if !silent { errorMessage = "Invalid server URL." }
            return
        }

        do {
            let (data, response) = try await session.data(from: authURL)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                if !silent { errorMessage = "Invalid PIN or PC unreachable." }
                return
            }
            let json = (try? JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
            let hostname = json["hostname"] as? String ?? "Windows PC"
            let deviceId = (json["device_id"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? hostname
            monitorCount = max(1, json["monitor_count"] as? Int ?? 1)

            // Remember paired PC for zero-PIN future auto-connects
            let record = PairedPC(deviceId: deviceId, hostname: hostname, hostURL: base, pin: trimmedPin)
            if let idx = pairedPCs.firstIndex(where: { $0.deviceId == deviceId }) {
                pairedPCs[idx] = record
            } else {
                pairedPCs.append(record)
            }
            savePairedPCs()

            if activeDeviceId.isEmpty || !silent {
                activeDeviceId = deviceId
                hostURL = base
                pin = trimmedPin
            }
            UserDefaults.standard.set(base, forKey: "pcremote_host")
            UserDefaults.standard.set(trimmedPin, forKey: "pcremote_pin")

            controlSockets[deviceId]?.cancel(with: .goingAway, reason: nil)
            guard let socketURL = wsURL(base: base, path: "/ws/control?pin=\(trimmedPin)") else { return }
            let task = session.webSocketTask(with: socketURL)
            controlSockets[deviceId] = task
            task.resume()

            connectedDeviceIds.insert(deviceId)
            syncStatus()
            startHeartbeat()
            receiveControlLoop(deviceId: deviceId, task: task)
            if deviceId == activeDeviceId {
                await refreshStats()
                await refreshFiles()
            }
        } catch {
            if !silent { errorMessage = error.localizedDescription }
            syncStatus()
        }
    }

    func selectActivePC(_ pc: PairedPC) {
        activeDeviceId = pc.deviceId
        hostURL = pc.hostURL
        pin = pc.pin
        syncStatus()
        Task {
            if !connectedDeviceIds.contains(pc.deviceId) {
                await connectTo(host: pc.hostURL, pin: pc.pin, silent: true)
            }
            await refreshStats()
            await refreshFiles()
        }
    }

    func removePairedPC(_ pc: PairedPC) {
        disconnectDevice(pc.deviceId)
        pairedPCs.removeAll { $0.deviceId == pc.deviceId }
        savePairedPCs()
        if activeDeviceId == pc.deviceId {
            activeDeviceId = pairedPCs.first?.deviceId ?? ""
        }
        syncStatus()
    }

    func disconnectDevice(_ deviceId: String) {
        controlSockets[deviceId]?.cancel(with: .normalClosure, reason: nil)
        controlSockets.removeValue(forKey: deviceId)
        connectedDeviceIds.remove(deviceId)
        syncStatus()
    }

    func disconnect() {
        stopScreenStream()
        for (_, sock) in controlSockets {
            sock.cancel(with: .normalClosure, reason: nil)
        }
        controlSockets.removeAll()
        connectedDeviceIds.removeAll()
        pingTimer?.invalidate()
        pingTimer = nil
        latencyMs = nil
        syncStatus()
    }

    private func syncStatus() {
        isConnected = !connectedDeviceIds.isEmpty
        if controlAllConnected && connectedDeviceIds.count > 1 {
            statusText = "All \(connectedDeviceIds.count) PCs"
        } else if let pc = activePC, connectedDeviceIds.contains(pc.deviceId) {
            statusText = pc.hostname
        } else if isConnected {
            statusText = "Connected (\(connectedDeviceIds.count))"
        } else {
            statusText = "Tap to Pair"
        }
    }

    private func startHeartbeat() {
        pingTimer?.invalidate()
        pingTimer = Timer.scheduledTimer(withTimeInterval: 4.0, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.isConnected else { return }
                let nowMs = Int(Date().timeIntervalSince1970 * 1000)
                if let sock = self.controlSockets[self.activeDeviceId] ?? self.controlSockets.values.first,
                   let data = try? JSONSerialization.data(withJSONObject: ["type": "ping", "ts": nowMs]),
                   let text = String(data: data, encoding: .utf8) {
                    sock.send(.string(text)) { _ in }
                }
            }
        }
    }

    private func receiveControlLoop(deviceId: String, task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            Task { @MainActor in
                guard let self else { return }
                switch result {
                case .success(let message):
                    if case .string(let text) = message,
                       let data = text.data(using: .utf8),
                       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                       obj["type"] as? String == "pong",
                       let ts = obj["ts"] as? Int {
                        let nowMs = Int(Date().timeIntervalSince1970 * 1000)
                        self.latencyMs = max(1, nowMs - ts)
                    }
                    self.receiveControlLoop(deviceId: deviceId, task: task)
                case .failure:
                    if self.controlSockets[deviceId] === task {
                        self.controlSockets.removeValue(forKey: deviceId)
                        self.connectedDeviceIds.remove(deviceId)
                        self.syncStatus()
                    }
                }
            }
        }
    }

    func send(_ payload: [String: Any]) {
        guard isConnected else { return }
        guard let data = try? JSONSerialization.data(withJSONObject: payload),
              let text = String(data: data, encoding: .utf8) else { return }

        if controlAllConnected {
            for sock in controlSockets.values {
                sock.send(.string(text)) { _ in }
            }
        } else if let sock = controlSockets[activeDeviceId] ?? controlSockets.values.first {
            sock.send(.string(text)) { _ in }
        }
    }

    private func activeBaseAndPin() -> (String, String) {
        if let pc = activePC {
            return (cleanHost(pc.hostURL), pc.pin)
        }
        return (cleanHost(hostURL), pin.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    func startScreenStream(fps: Int = 60, quality: Int = 55, monitor: Int = 1) {
        stopScreenStream()
        let (base, p) = activeBaseAndPin()
        guard let url = wsURL(base: base, path: "/ws/screen?pin=\(p)&fps=\(fps)&quality=\(quality)&scale=0.55&monitor=\(monitor)") else { return }
        let task = session.webSocketTask(with: url)
        screenTask = task
        isStreaming = true
        task.resume()
        receiveScreenLoop(task: task)
    }

    func stopScreenStream() {
        screenTask?.cancel(with: .normalClosure, reason: nil)
        screenTask = nil
        isStreaming = false
    }

    private func receiveScreenLoop(task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            Task { @MainActor in
                guard let self else { return }
                switch result {
                case .success(let message):
                    if case .data(let data) = message, let img = UIImage(data: data) {
                        self.latestFrame = img
                    }
                    if self.screenTask === task {
                        self.receiveScreenLoop(task: task)
                    }
                case .failure:
                    if self.screenTask === task {
                        self.isStreaming = false
                    }
                }
            }
        }
    }

    func triggerWindowsAirPlay() async -> String {
        let (base, p) = activeBaseAndPin()
        guard let url = URL(string: "\(base)/api/airplay/start?pin=\(p)") else {
            return "Connect to your Windows PC first."
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        do {
            let (data, _) = try await session.data(for: req)
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let msg = obj["message"] as? String {
                return msg
            }
            return "AirPlayServer launched on Windows."
        } catch {
            return "Could not reach Windows PC: \(error.localizedDescription)"
        }
    }

    func refreshStats() async {
        let (base, p) = activeBaseAndPin()
        guard let url = URL(string: "\(base)/api/system?pin=\(p)") else { return }
        if let (data, _) = try? await session.data(from: url),
           let decoded = try? JSONDecoder().decode(SystemStats.self, from: data) {
            stats = decoded
        }
    }

    func runPowerAction(_ action: String) async {
        let (base, p) = activeBaseAndPin()
        guard let url = URL(string: "\(base)/api/power/\(action)?pin=\(p)") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        _ = try? await session.data(for: req)
    }

    func refreshFiles() async {
        let (base, p) = activeBaseAndPin()
        guard let url = URL(string: "\(base)/api/files?pin=\(p)") else { return }
        if let (data, _) = try? await session.data(from: url),
           let decoded = try? JSONDecoder().decode(FileListResponse.self, from: data) {
            files = decoded.files
        }
    }

    func uploadFile(url fileURL: URL) async {
        let (base, p) = activeBaseAndPin()
        guard let endpoint = URL(string: "\(base)/api/files/upload?pin=\(p)") else { return }

        let granted = fileURL.startAccessingSecurityScopedResource()
        defer { if granted { fileURL.stopAccessingSecurityScopedResource() } }

        do {
            let fileData = try Data(contentsOf: fileURL)
            let boundary = "Boundary-\(UUID().uuidString)"
            var req = URLRequest(url: endpoint)
            req.httpMethod = "POST"
            req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

            var body = Data()
            body.append("--\(boundary)\r\n".data(using: .utf8)!)
            body.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(fileURL.lastPathComponent)\"\r\n".data(using: .utf8)!)
            body.append("Content-Type: application/octet-stream\r\n\r\n".data(using: .utf8)!)
            body.append(fileData)
            body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

            uploadStatus = "Uploading \(fileURL.lastPathComponent)..."
            let (_, resp) = try await session.upload(for: req, from: body)
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                uploadStatus = "Uploaded \(fileURL.lastPathComponent)"
                await refreshFiles()
            } else {
                uploadStatus = "Upload failed."
            }
        } catch {
            uploadStatus = "Upload error: \(error.localizedDescription)"
        }
    }

    func downloadURL(for filename: String) -> URL? {
        let (base, p) = activeBaseAndPin()
        let encoded = filename.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? filename
        return URL(string: "\(base)/api/files/download/\(encoded)?pin=\(p)")
    }
}
