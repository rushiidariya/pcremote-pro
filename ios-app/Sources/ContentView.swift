import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

struct ContentView: View {
    @EnvironmentObject var manager: ConnectionManager
    @EnvironmentObject var awake: AwakeBrightnessManager
    @EnvironmentObject var wallpaper: WallpaperManager
    @EnvironmentObject var gestures: GestureSettings
    @StateObject private var hwVolume = PhysicalVolumeManager()

    @State private var showDrawer = false
    @State private var showPairSheet = false
    @State private var showCastPopup = false
    @State private var showFullScreenPC = false
    @State private var showMirrorSheet = false
    @State private var airplayMessage = ""
    @State private var dragLocked = false
    @AppStorage("rc_live_ui_enabled") private var liveUIEnabled: Bool = true
    @AppStorage("rc_custom_live_url") private var customLiveURL: String = ""
    @State private var webReloadToken = UUID()

    private var resolvedLiveURL: URL? {
        let custom = customLiveURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if !custom.isEmpty, let u = URL(string: custom) {
            return u
        }
        guard manager.isConnected else { return nil }
        let base = (manager.activePC?.hostURL ?? manager.hostURL)
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let pin = (manager.activePC?.pin ?? manager.pin)
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? ""
        return URL(string: "\(base)/mobile-live?pin=\(pin)")
    }

    private let lightImpact = UIImpactFeedbackGenerator(style: .light)
    private let mediumImpact = UIImpactFeedbackGenerator(style: .medium)

    var body: some View {
        GeometryReader { geo in
            ZStack {
                // Hidden MPVolumeView so physical iPhone volume buttons control Windows PC volume in both Live & Native modes
                HiddenVolumeCaptureView(volumeManager: hwVolume)
                    .frame(width: 1, height: 1)
                    .opacity(0.01)

                if liveUIEnabled, let liveURL = resolvedLiveURL {
                    AutoUpdateWebView(
                        url: liveURL,
                        reloadToken: webReloadToken,
                        onTouchActivity: { awake.registerUserTouch() },
                        onOpenDevices: { showPairSheet = true },
                        onOpenCastMirror: {
                            Task {
                                airplayMessage = await manager.triggerWindowsAirPlay()
                                showMirrorSheet = true
                            }
                        },
                        onSwitchToNative: { liveUIEnabled = false },
                        onRequestReload: { webReloadToken = UUID() }
                    )
                    .ignoresSafeArea(.all)
                } else {
                // 100% Edge-to-Edge Smart Vision Wallpaper (adapts to 360° rotation with ZERO black bars)
                smartWallpaperLayer(viewport: geo.size)
                    .ignoresSafeArea(.all)

                // FULL-SCREEN PRECISION MULTI-TOUCH TRACKPAD
                PrecisionTrackpadView(
                    manager: manager,
                    gestures: gestures,
                    onTouchActivity: { awake.registerUserTouch() },
                    onSwipeUpDrawer: {
                        if !showDrawer { showDrawer = true }
                    }
                )
                .ignoresSafeArea(.all)

                // Minimal Top Multi-Laptop Switcher + Bottom Bar ([Snip] — [Swipe up for R Control] — [Cast])
                VStack {
                    HStack(spacing: 8) {
                        Button {
                            awake.registerUserTouch()
                            showPairSheet = true
                        } label: {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(manager.isConnected ? Color.green : Color.red)
                                    .frame(width: 8, height: 8)
                                Text(manager.isConnected ? (manager.latencyMs.map { "\(manager.statusText) • \($0) ms" } ?? manager.statusText) : "Tap to Pair")
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.white.opacity(0.94))
                                if manager.pairedPCs.count > 1 {
                                    Image(systemName: "chevron.down")
                                        .font(.caption2)
                                        .foregroundStyle(.white.opacity(0.7))
                                }
                            }
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .background(.ultraThinMaterial, in: Capsule())
                            .overlay(Capsule().stroke(Color(red: 0.83, green: 0.69, blue: 0.22).opacity(0.45), lineWidth: 1))
                        }

                        Spacer()

                        if manager.isConnected {
                            Button {
                                awake.registerUserTouch()
                                liveUIEnabled = true
                                webReloadToken = UUID()
                            } label: {
                                Text("Live UI")
                                    .font(.caption2.weight(.bold))
                                    .foregroundStyle(Color(red: 0.96, green: 0.82, blue: 0.44))
                                    .padding(.horizontal, 10)
                                    .padding(.vertical, 5)
                                    .background(.ultraThinMaterial, in: Capsule())
                                    .overlay(Capsule().stroke(Color(red: 0.83, green: 0.69, blue: 0.22).opacity(0.55), lineWidth: 1))
                            }
                        }

                        if awake.isDimmed {
                            Text("Auto-Dimmed")
                                .font(.caption2)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 4)
                                .background(.ultraThinMaterial, in: Capsule())
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 6)

                    Spacer()

                    // Bottom Edge Bar: [Snip] (Left) — [Swipe up for R Control] (Center) — [Cast] (Right)
                    HStack(spacing: 10) {
                        Spacer(minLength: 4)

                        // LEFT: Snipping Tool Overlay Button
                        Button {
                            awake.registerUserTouch()
                            if manager.hapticsEnabled { mediumImpact.impactOccurred() }
                            manager.send(["type": "snipping_tool"])
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "scissors")
                                    .font(.caption.weight(.bold))
                                Text("Snip")
                                    .font(.caption.weight(.bold))
                            }
                            .foregroundStyle(Color(red: 0.96, green: 0.82, blue: 0.44))
                            .padding(.horizontal, 13)
                            .padding(.vertical, 10)
                            .background(.ultraThinMaterial, in: Capsule())
                            .overlay(Capsule().stroke(Color(red: 0.83, green: 0.69, blue: 0.22).opacity(0.55), lineWidth: 1))
                        }

                        // CENTER: Swipe up for R Control
                        VStack(spacing: 3) {
                            Capsule()
                                .fill(Color(red: 0.96, green: 0.82, blue: 0.44).opacity(0.9))
                                .frame(width: 44, height: 4)
                            Text("Swipe up for R Control")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.white.opacity(0.88))
                                .lineLimit(1)
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 8)
                        .background(.ultraThinMaterial, in: Capsule())
                        .overlay(Capsule().stroke(Color.white.opacity(0.18), lineWidth: 1))
                        .onTapGesture {
                            awake.registerUserTouch()
                            if manager.hapticsEnabled { lightImpact.impactOccurred() }
                            showDrawer = true
                        }

                        // RIGHT: Cast Button
                        Button {
                            awake.registerUserTouch()
                            if manager.hapticsEnabled { lightImpact.impactOccurred() }
                            showCastPopup = true
                        } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "airplayvideo")
                                    .font(.caption.weight(.bold))
                                Text("Cast")
                                    .font(.caption.weight(.bold))
                            }
                            .foregroundStyle(Color(red: 0.96, green: 0.82, blue: 0.44))
                            .padding(.horizontal, 13)
                            .padding(.vertical, 10)
                            .background(.ultraThinMaterial, in: Capsule())
                            .overlay(Capsule().stroke(Color(red: 0.83, green: 0.69, blue: 0.22).opacity(0.55), lineWidth: 1))
                        }

                        Spacer(minLength: 4)
                    }
                    .padding(.bottom, 8)
                }
                }
            }
        }
        .confirmationDialog("Cast Screen", isPresented: $showCastPopup, titleVisibility: .visible) {
            Button("Control your connected device screen in real time") {
                showFullScreenPC = true
            }
            Button("Mirror iPhone screen") {
                Task {
                    airplayMessage = await manager.triggerWindowsAirPlay()
                    showMirrorSheet = true
                }
            }
            Button("Cancel", role: .cancel) {}
        }
        .fullScreenCover(isPresented: $showFullScreenPC) {
            FullScreenPCControlView()
        }
        .sheet(isPresented: $showMirrorSheet) {
            MirroriPhoneSheet(statusMessage: airplayMessage)
                .presentationDetents([.medium])
        }
        .sheet(isPresented: $showDrawer) {
            RControlDrawerView(dragLocked: $dragLocked, showPairSheet: $showPairSheet, hwVolume: hwVolume)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showPairSheet) {
            PairSheetView(isPresented: $showPairSheet)
        }
        .onAppear {
            lightImpact.prepare()
            mediumImpact.prepare()
            hwVolume.start { action in
                if manager.isConnected {
                    manager.send(["type": "media", "action": action])
                }
            }
        }
        .onDisappear {
            hwVolume.stop()
        }
        .task {
            await manager.reconnectIfNeeded()
            awake.setConnected(manager.isConnected)
            if !manager.isConnected && manager.pairedPCs.isEmpty {
                showPairSheet = true
            }
        }
        .onChange(of: manager.isConnected) { connected in
            awake.setConnected(connected)
        }
    }

    @ViewBuilder
    private func smartWallpaperLayer(viewport: CGSize) -> some View {
        let uiImg = wallpaper.customImage ?? UIImage(named: "DefaultWallpaper")
        let imgSize = uiImg?.size ?? CGSize(width: 1024, height: 1024)
        let offset = wallpaper.smartEdgeToEdgeOffset(imageSize: imgSize, viewportSize: viewport)

        ZStack {
            if let img = uiImg {
                Image(uiImage: img)
                    .resizable()
                    .aspectRatio(contentMode: .fill)
                    .scaleEffect(wallpaper.zoomScale)
                    .offset(offset)
                    .frame(width: viewport.width, height: viewport.height)
                    .clipped()
                    .blur(radius: wallpaper.blurRadius)
                    .brightness(wallpaper.brightness - 1.0)
            } else {
                Color.black
            }
            Color.black.opacity(0.18)
        }
    }
}

struct FullScreenPCControlView: View {
    @EnvironmentObject var manager: ConnectionManager
    @Environment(\.dismiss) private var dismiss
    @State private var selectedMonitor: Int = 1

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea(.all)

            GeometryReader { geo in
                if let image = manager.latestFrame {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFit()
                        .frame(width: geo.size.width, height: geo.size.height)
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
                    VStack(spacing: 12) {
                        ProgressView().tint(.white)
                        Text("Connecting to Windows screen...")
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .ignoresSafeArea(.all)

            VStack {
                HStack {
                    if manager.monitorCount > 1 {
                        Picker("Monitor", selection: $selectedMonitor) {
                            ForEach(1...manager.monitorCount, id: \.self) { idx in
                                Text("M\(idx)").tag(idx)
                            }
                        }
                        .pickerStyle(.segmented)
                        .frame(maxWidth: 120)
                        .onChange(of: selectedMonitor) { newVal in
                            manager.startScreenStream(fps: 60, quality: 55, monitor: newVal)
                        }
                    }
                    Spacer()
                    Button {
                        manager.stopScreenStream()
                        dismiss()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .font(.title2)
                            .foregroundStyle(.white.opacity(0.85))
                            .padding(6)
                            .background(.ultraThinMaterial, in: Circle())
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 10)
                Spacer()
            }
        }
        .onAppear {
            manager.startScreenStream(fps: 60, quality: 55, monitor: selectedMonitor)
        }
        .onDisappear {
            manager.stopScreenStream()
        }
    }
}

struct MirroriPhoneSheet: View {
    let statusMessage: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 18) {
                Image(systemName: "airplayvideo")
                    .font(.system(size: 46))
                    .foregroundStyle(Color(red: 0.96, green: 0.82, blue: 0.44))

                Text("Mirror iPhone to Windows")
                    .font(.title3.bold())

                Text(statusMessage.isEmpty ? "AirPlayServer launched on your Windows PC." : statusMessage)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal)

                HStack(spacing: 12) {
                    Text("Tap AirPlay Icon:")
                        .font(.subheadline.weight(.semibold))
                    AirPlayRoutePicker()
                        .frame(width: 44, height: 44)
                }
                .padding()
                .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 14))

                Text("Or swipe down from top-right for Control Center → Screen Mirroring → select your Windows PC.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal)

                Spacer()
            }
            .padding(.top, 24)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }
}

struct RControlDrawerView: View {
    @EnvironmentObject var manager: ConnectionManager
    @EnvironmentObject var awake: AwakeBrightnessManager
    @EnvironmentObject var wallpaper: WallpaperManager
    @EnvironmentObject var gestures: GestureSettings
    @Binding var dragLocked: Bool
    @Binding var showPairSheet: Bool
    @ObservedObject var hwVolume: PhysicalVolumeManager

    @State private var selectedSection = 0
    @State private var inputText = ""
    @State private var selectedPhotoItem: PhotosPickerItem?
    @State private var showWallpaperFileImporter = false

    private let haptic = UIImpactFeedbackGenerator(style: .medium)

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Picker("Section", selection: $selectedSection) {
                    Text("Controls").tag(0)
                    Text("Gamepad").tag(1)
                    Text("Media").tag(2)
                    Text("Files").tag(3)
                    Text("Settings").tag(4)
                }
                .pickerStyle(.segmented)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)

                Group {
                    switch selectedSection {
                    case 0: controlsTab
                    case 1: GamepadGyroView()
                    case 2: MediaPowerView()
                    case 3: FileTransferView()
                    default: settingsTab
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .navigationTitle("R Control")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Devices") { showPairSheet = true }
                }
            }
        }
    }

    private var controlsTab: some View {
        ScrollView {
            VStack(spacing: 14) {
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
                    .tint(dragLocked ? .yellow : .gray)
                    .frame(maxWidth: .infinity)

                    Button("Right Click") {
                        haptic.impactOccurred()
                        manager.send(["type": "mouse_click", "button": "right"])
                    }
                    .buttonStyle(.bordered)
                    .frame(maxWidth: .infinity)
                }

                HStack {
                    TextField("Type text to PC...", text: $inputText)
                        .textFieldStyle(.roundedBorder)
                        .onSubmit { sendText() }
                    Button("Send") { sendText() }
                        .buttonStyle(.borderedProminent)
                }

                GroupBox("R Control Windows Shortcuts") {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 3), spacing: 8) {
                        hkBtn("Calls", ["ctrl", "1"])
                        hkBtn("Messages", ["ctrl", "2"])
                        hkBtn("Photos", ["ctrl", "3"])
                        hkBtn("Apps", ["ctrl", "4"])
                        hkBtn("Phone Screen", ["ctrl", "p"])
                        hkBtn("DND Toggle", ["ctrl", "shift", "d"])
                        hkBtn("Audio Toggle", ["ctrl", "shift", "a"])
                        hkBtn("Vol Mode", ["ctrl", "shift", "v"])
                        hkBtn("Clear Notifs", ["ctrl", "alt", "k"])
                        hkBtn("Copy", ["ctrl", "c"])
                        hkBtn("Paste", ["ctrl", "v"])
                        hkBtn("Alt+Tab", ["alt", "tab"])
                    }
                    .padding(.top, 6)
                }

                GroupBox("Quick Keys") {
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible()), count: 4), spacing: 8) {
                        keyBtn("Esc", "esc")
                        keyBtn("Tab", "tab")
                        keyBtn("Win", "win")
                        keyBtn("⌫", "backspace")
                        keyBtn("↵", "enter")
                        keyBtn("◀", "left")
                        keyBtn("▶", "right")
                        keyBtn("Del", "delete")
                    }
                    .padding(.top, 6)
                }
            }
            .padding()
        }
    }

    private var settingsTab: some View {
        Form {
            Section("Screen & Hardware Buttons") {
                Toggle("Keep Screen Awake", isOn: $awake.keepAwake)
                Toggle("Auto-Dim When Put Down", isOn: $awake.autoDimWhenFlat)
                Toggle("Physical Volume Buttons → PC Volume", isOn: $hwVolume.enabled)
                Toggle("Touch Vibration (Haptics)", isOn: $manager.hapticsEnabled)
                VStack(alignment: .leading) {
                    Text("Cursor Sensitivity: \(String(format: "%.1fx", manager.sensitivity))")
                        .font(.subheadline)
                    Slider(value: $manager.sensitivity, in: 0.8...6.0, step: 0.1) { _ in
                        manager.saveSensitivity()
                    }
                }
            }

            Section("Windows 11 26H2 Touchpad Gestures") {
                Toggle("Tap to Click (1-Finger)", isOn: $gestures.tapToClick)
                Toggle("Double-Tap & Drag", isOn: $gestures.doubleTapDrag)
                Toggle("Two-Finger Tap (Right-Click)", isOn: $gestures.twoFingerRightClick)
                Toggle("Bottom-Right Corner Right-Click", isOn: $gestures.bottomRightCornerClick)
                Toggle("Two-Finger Smooth Scroll", isOn: $gestures.twoFingerScroll)
                Toggle("Natural Scroll Direction", isOn: $gestures.naturalScroll)
                Toggle("Pinch to Zoom", isOn: $gestures.pinchToZoom)
                Toggle("Two-Finger Smart Zoom", isOn: $gestures.twoFingerSmartZoom)
                Toggle("Two-Finger Rotate", isOn: $gestures.twoFingerRotate)
                Toggle("Force Press / Long Press Lookup", isOn: $gestures.forceClickLookup)
                Toggle("Two-Finger Right-Edge Notification Center", isOn: $gestures.twoFingerRightEdgeNotif)
            }

            Section("Advanced 3-Finger & 4-Finger Gestures") {
                Toggle("Three-Finger Drag Mode", isOn: $gestures.threeFingerDrag)
                Toggle("3-Finger Tap (Windows Search)", isOn: $gestures.threeFingerTapSearch)
                Toggle("3-Finger Swipe Up/Down (Task View / Desktop)", isOn: $gestures.threeFingerTaskViewDesktop)
                Toggle("3-Finger Swipe Left/Right (Switch Apps)", isOn: $gestures.threeFingerSwitchApps)
                Toggle("4-Finger Tap (Notification Center)", isOn: $gestures.fourFingerNotificationCenter)
                Toggle("4-Finger Swipe Up/Down (Task View / Desktop)", isOn: $gestures.fourFingerTaskViewDesktop)
                Toggle("4-Finger Swipe Left/Right (Virtual Desktops)", isOn: $gestures.fourFingerSwitchDesktops)
                Toggle("4-Finger Pinch/Spread (Start / Desktop)", isOn: $gestures.fourFingerPinchStartDesktop)
            }

            Section("Smart Wallpaper Studio") {
                PhotosPicker(selection: $selectedPhotoItem, matching: .images) {
                    Label("Choose from iPhone Gallery", systemImage: "photo.on.rectangle")
                }
                .onChange(of: selectedPhotoItem) { newItem in
                    Task {
                        if let data = try? await newItem?.loadTransferable(type: Data.self) {
                            wallpaper.save(data: data)
                        }
                    }
                }

                Button {
                    showWallpaperFileImporter = true
                } label: {
                    Label("Choose from iPhone Files", systemImage: "folder")
                }

                Toggle("Smart Subject Framing (Vision AI)", isOn: $wallpaper.smartSubjectFraming)

                VStack(alignment: .leading) {
                    Text("Crop / Zoom: \(String(format: "%.2fx", wallpaper.zoomScale))").font(.caption)
                    Slider(value: $wallpaper.zoomScale, in: 1.0...2.5, step: 0.05)
                }
                VStack(alignment: .leading) {
                    Text("Horizontal Crop Offset").font(.caption)
                    Slider(value: $wallpaper.offsetX, in: -1.0...1.0)
                }
                VStack(alignment: .leading) {
                    Text("Vertical Crop Offset").font(.caption)
                    Slider(value: $wallpaper.offsetY, in: -1.0...1.0)
                }
                VStack(alignment: .leading) {
                    Text("Wallpaper Brightness: \(Int(wallpaper.brightness * 100))%").font(.caption)
                    Slider(value: $wallpaper.brightness, in: 0.2...1.3)
                }
                VStack(alignment: .leading) {
                    Text("Wallpaper Blur: \(Int(wallpaper.blurRadius)) pt").font(.caption)
                    Slider(value: $wallpaper.blurRadius, in: 0...25)
                }

                Button("Reset to Default Royal R Wallpaper", role: .destructive) {
                    wallpaper.resetToDefault()
                }
            }
        }
        .fileImporter(
            isPresented: $showWallpaperFileImporter,
            allowedContentTypes: [.image],
            allowsMultipleSelection: false
        ) { result in
            if case .success(let urls) = result, let url = urls.first {
                wallpaper.saveFromFileURL(url)
            }
        }
    }

    private func sendText() {
        guard !inputText.isEmpty else { return }
        manager.send(["type": "key_text", "text": inputText])
        inputText = ""
    }

    private func keyBtn(_ title: String, _ key: String) -> some View {
        Button(title) {
            if manager.hapticsEnabled { haptic.impactOccurred() }
            manager.send(["type": "key_press", "key": key])
        }
        .buttonStyle(.bordered)
        .frame(maxWidth: .infinity)
    }

    private func hkBtn(_ title: String, _ keys: [String]) -> some View {
        Button(title) {
            if manager.hapticsEnabled { haptic.impactOccurred() }
            manager.send(["type": "hotkey", "keys": keys])
        }
        .buttonStyle(.bordered)
        .font(.caption)
        .frame(maxWidth: .infinity)
    }
}

struct PairSheetView: View {
    @EnvironmentObject var manager: ConnectionManager
    @Binding var isPresented: Bool
    @StateObject private var bt = BluetoothDiscoveryManager()
    @State private var mode = "Wi-Fi"
    @State private var isConnecting = false
    @AppStorage("rc_live_ui_enabled") private var liveUIEnabled: Bool = true
    @AppStorage("rc_custom_live_url") private var customLiveURL: String = ""

    var body: some View {
        NavigationStack {
            Form {
                if !manager.pairedPCs.isEmpty {
                    Section("Remembered Devices (Auto-Connect)") {
                        Toggle("Control All Connected Laptops Together", isOn: $manager.controlAllConnected)

                        ForEach(manager.pairedPCs) { pc in
                            HStack {
                                Circle()
                                    .fill(manager.connectedDeviceIds.contains(pc.deviceId) ? Color.green : Color.gray)
                                    .frame(width: 9, height: 9)
                                VStack(alignment: .leading) {
                                    Text(pc.hostname).font(.body.weight(pc.deviceId == manager.activeDeviceId ? .bold : .regular))
                                    Text(pc.hostURL).font(.caption2).foregroundStyle(.secondary)
                                }
                                Spacer()
                                if pc.deviceId == manager.activeDeviceId {
                                    Text("Active").font(.caption2).foregroundStyle(.green)
                                } else {
                                    Button("Switch") {
                                        manager.selectActivePC(pc)
                                    }
                                    .buttonStyle(.bordered)
                                }
                            }
                            .swipeActions {
                                Button("Remove", role: .destructive) {
                                    manager.removePairedPC(pc)
                                }
                            }
                        }
                    }
                }

                if !manager.discovery.discovered.isEmpty {
                    Section("Nearby R Control PCs (Auto-Detected)") {
                        ForEach(manager.discovery.discovered) { pc in
                            HStack {
                                VStack(alignment: .leading) {
                                    Text(pc.hostname).font(.body.weight(.semibold))
                                    Text(pc.urlString).font(.caption2).foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button("Select") {
                                    manager.hostURL = pc.urlString
                                    if let saved = manager.pairedPCs.first(where: { $0.deviceId == pc.deviceId }) {
                                        manager.pin = saved.pin
                                        Task { await manager.connect(silent: false) }
                                    }
                                }
                                .buttonStyle(.borderedProminent)
                            }
                        }
                    }
                }

                Section("Auto-Updating Live UI (No Re-Sideload)") {
                    Toggle("Enable Live Auto-Update UI", isOn: $liveUIEnabled)
                    TextField("Optional Custom URL (blank = connected PC)", text: $customLiveURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Text("Edit files in %APPDATA%\\RControl\\mobile-live on Windows and this app refreshes automatically.")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }

                Section("Pair New Device") {
                    Picker("Transport", selection: $mode) {
                        Text("Wi-Fi").tag("Wi-Fi")
                        Text("USB").tag("USB")
                        Text("Bluetooth").tag("Bluetooth")
                    }
                    .pickerStyle(.segmented)
                    .onChange(of: mode) { newMode in
                        if newMode == "USB" && !manager.hostURL.contains("172.20.10.") {
                            manager.hostURL = "http://172.20.10.2:8765"
                        } else if newMode == "Bluetooth" {
                            bt.startScan()
                        }
                    }

                    TextField("http://192.168.1.73:8765", text: $manager.hostURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()

                    TextField("6-Digit PIN (First Time Only)", text: $manager.pin)
                        .keyboardType(.numberPad)

                    Button {
                        isConnecting = true
                        Task {
                            await manager.connect(silent: false)
                            isConnecting = false
                            if manager.isConnected {
                                isPresented = false
                            }
                        }
                    } label: {
                        HStack {
                            Spacer()
                            if isConnecting { ProgressView() } else { Text("Connect & Remember PC").bold() }
                            Spacer()
                        }
                    }
                }

                if !manager.errorMessage.isEmpty {
                    Section {
                        Text(manager.errorMessage).foregroundStyle(.red)
                    }
                }

                if manager.isConnected {
                    Section {
                        Button("Disconnect All PCs", role: .destructive) {
                            manager.disconnect()
                        }
                    }
                }
            }
            .navigationTitle("R Control Devices")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Done") { isPresented = false }
                }
            }
            .onDisappear { bt.stopScan() }
        }
    }
}
