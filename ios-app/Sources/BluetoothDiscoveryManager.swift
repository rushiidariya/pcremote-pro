import CoreBluetooth
import SwiftUI

@MainActor
final class BluetoothDiscoveryManager: NSObject, ObservableObject, CBCentralManagerDelegate {
    @Published var stateText: String = "Bluetooth Idle"
    @Published var discoveredNames: [String] = []
    private var central: CBCentralManager?

    func startScan() {
        discoveredNames.removeAll()
        if central == nil {
            central = CBCentralManager(delegate: self, queue: .main)
        } else if central?.state == .poweredOn {
            stateText = "Scanning Bluetooth devices..."
            central?.scanForPeripherals(withServices: nil, options: nil)
        }
    }

    func stopScan() {
        central?.stopScan()
        stateText = "Scan stopped"
    }

    nonisolated func centralManagerDidUpdateState(_ central: CBCentralManager) {
        Task { @MainActor in
            switch central.state {
            case .poweredOn:
                stateText = "Bluetooth Ready — Scanning..."
                central.scanForPeripherals(withServices: nil, options: nil)
            case .poweredOff:
                stateText = "Turn on Bluetooth in iPhone Settings"
            case .unauthorized:
                stateText = "Allow Bluetooth permission in Settings"
            default:
                stateText = "Bluetooth unavailable"
            }
        }
    }

    nonisolated func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        guard let name = peripheral.name, !name.isEmpty else { return }
        Task { @MainActor in
            if !discoveredNames.contains(name) {
                discoveredNames.append(name)
            }
        }
    }
}
