import SwiftUI
import UIKit
import WebKit

/// Full-screen WKWebView shell that loads the live, editable R Control mobile UI
/// directly from the connected Windows PC (or a custom URL) with zero cache,
/// while bridging native iOS hardware capabilities (haptics, AirPlay, Keep Awake,
/// physical volume buttons, UDP auto-discovery, and native SwiftUI fallback).
struct AutoUpdateWebView: UIViewRepresentable {
    let url: URL
    let reloadToken: UUID
    let onTouchActivity: () -> Void
    let onOpenDevices: () -> Void
    let onOpenCastMirror: () -> Void
    let onSwitchToNative: () -> Void
    let onRequestReload: () -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(self)
    }

    func makeUIView(context: Context) -> WKWebView {
        let contentController = WKUserContentController()
        contentController.add(context.coordinator, name: "rcontrol")

        let config = WKWebViewConfiguration()
        config.userContentController = contentController
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        config.websiteDataStore = .default()

        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.isOpaque = false
        webView.backgroundColor = .black
        webView.scrollView.backgroundColor = .black
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        webView.scrollView.isScrollEnabled = false
        webView.scrollView.bounces = false
        webView.allowsBackForwardNavigationGestures = false

        context.coordinator.lastLoadedURL = url
        context.coordinator.lastReloadToken = reloadToken
        loadFresh(webView, url: url)
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        context.coordinator.parent = self
        if context.coordinator.lastLoadedURL != url || context.coordinator.lastReloadToken != reloadToken {
            context.coordinator.lastLoadedURL = url
            context.coordinator.lastReloadToken = reloadToken
            loadFresh(webView, url: url)
        }
    }

    static func dismantleUIView(_ uiView: WKWebView, coordinator: Coordinator) {
        uiView.configuration.userContentController.removeScriptMessageHandler(forName: "rcontrol")
    }

    private func loadFresh(_ webView: WKWebView, url: URL) {
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 15)
        req.setValue("no-cache", forHTTPHeaderField: "Cache-Control")
        webView.load(req)
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
        var parent: AutoUpdateWebView
        var lastLoadedURL: URL?
        var lastReloadToken: UUID?

        private let lightHaptic = UIImpactFeedbackGenerator(style: .light)
        private let mediumHaptic = UIImpactFeedbackGenerator(style: .medium)
        private let heavyHaptic = UIImpactFeedbackGenerator(style: .heavy)
        private let selectHaptic = UISelectionFeedbackGenerator()

        init(_ parent: AutoUpdateWebView) {
            self.parent = parent
            super.init()
            lightHaptic.prepare()
            mediumHaptic.prepare()
        }

        func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
            guard message.name == "rcontrol",
                  let body = message.body as? [String: Any],
                  let action = body["action"] as? String else { return }

            DispatchQueue.main.async {
                switch action {
                case "haptic":
                    let style = (body["style"] as? String) ?? "light"
                    switch style {
                    case "medium": self.mediumHaptic.impactOccurred()
                    case "heavy": self.heavyHaptic.impactOccurred()
                    case "selection": self.selectHaptic.selectionChanged()
                    default: self.lightHaptic.impactOccurred()
                    }
                case "touchActivity":
                    self.parent.onTouchActivity()
                case "openDevices":
                    self.parent.onOpenDevices()
                case "openCastMirror":
                    self.parent.onOpenCastMirror()
                case "switchToNative":
                    self.parent.onSwitchToNative()
                case "reload":
                    self.parent.onRequestReload()
                default:
                    break
                }
            }
        }
    }
}
