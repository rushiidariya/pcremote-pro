import Darwin
import Foundation

struct DiscoveredPC: Identifiable, Equatable {
    var id: String { deviceId }
    let deviceId: String
    let hostname: String
    let ip: String
    let port: Int
    var lastSeen: Date

    var urlString: String { "http://\(ip):\(port)" }
}

@MainActor
final class DeviceDiscoveryManager: ObservableObject {
    @Published var discovered: [DiscoveredPC] = []

    private var socketFD: Int32 = -1
    private var running = false
    var onDiscovered: ((DiscoveredPC) -> Void)?

    func startListening() {
        guard !running else { return }
        running = true
        DispatchQueue.global(qos: .utility).async { [weak self] in
            self?.listenLoop()
        }
    }

    func stopListening() {
        running = false
        if socketFD >= 0 {
            Darwin.close(socketFD)
            socketFD = -1
        }
    }

    private func listenLoop() {
        let fd = Darwin.socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard fd >= 0 else { return }
        socketFD = fd

        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        setsockopt(fd, SOL_SOCKET, SO_REUSEPORT, &yes, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = UInt16(48765).bigEndian
        addr.sin_addr = in_addr(s_addr: INADDR_ANY.bigEndian)

        let bindRes = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindRes == 0 else {
            Darwin.close(fd)
            socketFD = -1
            return
        }

        var buf = [UInt8](repeating: 0, count: 2048)
        while running {
            let n = Darwin.recv(fd, &buf, buf.count, 0)
            if n <= 0 { break }
            let data = Data(buf[0..<n])
            if let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               obj["service"] as? String == "r-control",
               let devId = obj["device_id"] as? String,
               let host = obj["hostname"] as? String,
               let ip = obj["ip"] as? String,
               let port = obj["port"] as? Int,
               !devId.isEmpty {
                let pc = DiscoveredPC(deviceId: devId, hostname: host, ip: ip, port: port, lastSeen: Date())
                Task { @MainActor [weak self] in
                    self?.upsert(pc)
                }
            }
        }
    }

    private func upsert(_ pc: DiscoveredPC) {
        if let idx = discovered.firstIndex(where: { $0.deviceId == pc.deviceId }) {
            discovered[idx] = pc
        } else {
            discovered.append(pc)
        }
        // Prune stale entries older than 30s
        let cutoff = Date().addingTimeInterval(-30)
        discovered.removeAll { $0.lastSeen < cutoff }
        onDiscovered?(pc)
    }
}
