import SwiftUI

@main
struct PCRemoteApp: App {
    @StateObject private var manager = ConnectionManager()
    @StateObject private var awake = AwakeBrightnessManager()
    @StateObject private var wallpaper = WallpaperManager()
    @StateObject private var gestures = GestureSettings()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(manager)
                .environmentObject(awake)
                .environmentObject(wallpaper)
                .environmentObject(gestures)
                .preferredColorScheme(.dark)
                .onAppear {
                    awake.startMonitoring()
                }
        }
        .onChange(of: scenePhase) { newPhase in
            if newPhase == .active {
                awake.startMonitoring()
                Task { await manager.reconnectIfNeeded() }
            } else {
                awake.stopMonitoring()
            }
        }
    }
}
