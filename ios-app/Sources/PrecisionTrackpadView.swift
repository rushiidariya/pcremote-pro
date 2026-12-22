import SwiftUI
import UIKit

struct PrecisionTrackpadView: UIViewRepresentable {
    @ObservedObject var manager: ConnectionManager
    @ObservedObject var gestures: GestureSettings
    let onTouchActivity: () -> Void
    let onSwipeUpDrawer: () -> Void

    func makeUIView(context: Context) -> TrackpadSurfaceUIView {
        let view = TrackpadSurfaceUIView()
        view.backgroundColor = .clear
        view.isMultipleTouchEnabled = true
        view.coordinator = context.coordinator
        context.coordinator.attachGestures(to: view)
        return view
    }

    func updateUIView(_ uiView: TrackpadSurfaceUIView, context: Context) {
        context.coordinator.manager = manager
        context.coordinator.gestures = gestures
        context.coordinator.onTouchActivity = onTouchActivity
        context.coordinator.onSwipeUpDrawer = onSwipeUpDrawer
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(manager: manager, gestures: gestures, onTouchActivity: onTouchActivity, onSwipeUpDrawer: onSwipeUpDrawer)
    }

    final class Coordinator: NSObject, UIGestureRecognizerDelegate {
        var manager: ConnectionManager
        var gestures: GestureSettings
        var onTouchActivity: () -> Void
        var onSwipeUpDrawer: () -> Void

        private let lightHaptic = UIImpactFeedbackGenerator(style: .light)
        private let mediumHaptic = UIImpactFeedbackGenerator(style: .medium)
        private let heavyHaptic = UIImpactFeedbackGenerator(style: .heavy)
        private let selectHaptic = UISelectionFeedbackGenerator()

        private var touchStartPoints: [ObjectIdentifier: CGPoint] = [:]
        private var maxSingleFingerTravel: CGFloat = 0
        private var sessionStartTime: Date = .distantPast
        private var lastCentroid: CGPoint?
        private var startCentroid: CGPoint?
        private var maxTouchesInSession: Int = 0
        private var gestureFiredInSession: Bool = false
        private var isScrollingInSession: Bool = false
        private var isDraggingWithMouseDown: Bool = false
        private var lastTapTime: Date = .distantPast
        private var lastHapticDist: CGFloat = 0
        private var smartZoomed: Bool = false
        private var lastPinchScale: CGFloat = 1.0
        private var lastRotation: CGFloat = 0.0
        private var scrollAccumX: CGFloat = 0
        private var scrollAccumY: CGFloat = 0

        init(
            manager: ConnectionManager,
            gestures: GestureSettings,
            onTouchActivity: @escaping () -> Void,
            onSwipeUpDrawer: @escaping () -> Void
        ) {
            self.manager = manager
            self.gestures = gestures
            self.onTouchActivity = onTouchActivity
            self.onSwipeUpDrawer = onSwipeUpDrawer
            super.init()
            lightHaptic.prepare()
            mediumHaptic.prepare()
            heavyHaptic.prepare()
            selectHaptic.prepare()
        }

        func attachGestures(to view: UIView) {
            let pinch = UIPinchGestureRecognizer(target: self, action: #selector(handlePinch(_:)))
            pinch.delegate = self
            view.addGestureRecognizer(pinch)

            let rotate = UIRotationGestureRecognizer(target: self, action: #selector(handleRotate(_:)))
            rotate.delegate = self
            view.addGestureRecognizer(rotate)

            let twoFingerDoubleTap = UITapGestureRecognizer(target: self, action: #selector(handleSmartZoom))
            twoFingerDoubleTap.numberOfTouchesRequired = 2
            twoFingerDoubleTap.numberOfTapsRequired = 2
            twoFingerDoubleTap.delegate = self
            view.addGestureRecognizer(twoFingerDoubleTap)

            let forcePress = UILongPressGestureRecognizer(target: self, action: #selector(handleForcePress(_:)))
            forcePress.minimumPressDuration = 0.55
            forcePress.allowableMovement = 8
            forcePress.delegate = self
            view.addGestureRecognizer(forcePress)
        }

        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith otherGestureRecognizer: UIGestureRecognizer) -> Bool {
            true
        }

        private func haptic(_ style: String) {
            guard manager.hapticsEnabled else { return }
            switch style {
            case "select": selectHaptic.selectionChanged()
            case "light": lightHaptic.impactOccurred()
            case "medium": mediumHaptic.impactOccurred()
            default: heavyHaptic.impactOccurred()
            }
        }

        @objc private func handlePinch(_ gr: UIPinchGestureRecognizer) {
            onTouchActivity()
            if gr.state == .began {
                lastPinchScale = 1.0
            } else if gr.state == .changed {
                let touches = gr.numberOfTouches
                let delta = gr.scale - lastPinchScale
                if touches >= 4 && gestures.fourFingerPinchStartDesktop {
                    if delta < -0.18 && !gestureFiredInSession {
                        gestureFiredInSession = true
                        haptic("heavy")
                        manager.send(["type": "gesture", "name": "start_menu"])
                    } else if delta > 0.18 && !gestureFiredInSession {
                        gestureFiredInSession = true
                        haptic("heavy")
                        manager.send(["type": "gesture", "name": "show_desktop"])
                    }
                } else if touches == 2 && gestures.pinchToZoom && !isScrollingInSession {
                    if delta > 0.14 {
                        lastPinchScale = gr.scale
                        haptic("light")
                        manager.send(["type": "gesture", "name": "zoom_in"])
                    } else if delta < -0.14 {
                        lastPinchScale = gr.scale
                        haptic("light")
                        manager.send(["type": "gesture", "name": "zoom_out"])
                    }
                }
            }
        }

        @objc private func handleRotate(_ gr: UIRotationGestureRecognizer) {
            // Never trigger rotate (Ctrl+R) while scrolling or when disabled!
            guard gestures.twoFingerRotate && !isScrollingInSession else { return }
            onTouchActivity()
            if gr.state == .began {
                lastRotation = 0
            } else if gr.state == .changed {
                let delta = gr.rotation - lastRotation
                if delta > 0.65 {
                    lastRotation = gr.rotation
                    haptic("light")
                    manager.send(["type": "gesture", "name": "rotate_cw"])
                } else if delta < -0.65 {
                    lastRotation = gr.rotation
                    haptic("light")
                    manager.send(["type": "gesture", "name": "rotate_ccw"])
                }
            }
        }

        @objc private func handleSmartZoom() {
            guard gestures.twoFingerSmartZoom else { return }
            onTouchActivity()
            haptic("medium")
            smartZoomed.toggle()
            manager.send(["type": "gesture", "name": smartZoomed ? "zoom_in" : "zoom_reset"])
        }

        @objc private func handleForcePress(_ gr: UILongPressGestureRecognizer) {
            guard gestures.forceClickLookup else { return }
            if gr.state == .began && maxTouchesInSession == 1 && !isDraggingWithMouseDown {
                onTouchActivity()
                gestureFiredInSession = true
                haptic("heavy")
                manager.send(["type": "gesture", "name": "force_lookup"])
            }
        }

        func touchesBegan(_ newTouches: Set<UITouch>, allTouches: Set<UITouch>, in view: UIView) {
            onTouchActivity()
            if touchStartPoints.isEmpty {
                sessionStartTime = Date()
                maxSingleFingerTravel = 0
                isScrollingInSession = false
                scrollAccumX = 0
                scrollAccumY = 0
            }
            for t in newTouches {
                touchStartPoints[ObjectIdentifier(t)] = t.location(in: view)
            }

            let count = allTouches.count
            if count > maxTouchesInSession { maxTouchesInSession = count }
            let c = centroid(of: allTouches, in: view)
            lastCentroid = c
            if startCentroid == nil { startCentroid = c }

            if count == 1 && gestures.doubleTapDrag && Date().timeIntervalSince(lastTapTime) < 0.28 {
                isDraggingWithMouseDown = true
                haptic("medium")
                manager.send(["type": "mouse_down", "button": "left"])
            }

            if count == 3 && gestures.threeFingerDrag && !isDraggingWithMouseDown {
                isDraggingWithMouseDown = true
                haptic("medium")
                manager.send(["type": "mouse_down", "button": "left"])
            }
        }

        func touchesMoved(_ allTouches: Set<UITouch>, in view: UIView) {
            onTouchActivity()
            for t in allTouches {
                if let origin = touchStartPoints[ObjectIdentifier(t)] {
                    let p = t.location(in: view)
                    let d = hypot(p.x - origin.x, p.y - origin.y)
                    if d > maxSingleFingerTravel { maxSingleFingerTravel = d }
                }
            }

            let count = allTouches.count
            if count > maxTouchesInSession { maxTouchesInSession = count }
            let c = centroid(of: allTouches, in: view)
            guard let prev = lastCentroid, let start = startCentroid else {
                lastCentroid = c
                return
            }

            let dx = c.x - prev.x
            let dy = c.y - prev.y
            let totalDx = c.x - start.x
            let totalDy = c.y - start.y

            // Bottom-edge swipe up opens R Control drawer
            if count == 1 && start.y > view.bounds.height - 65 && totalDy < -45 && !isDraggingWithMouseDown {
                gestureFiredInSession = true
                haptic("medium")
                onSwipeUpDrawer()
                lastCentroid = nil
                return
            }

            if count == 1 || (count == 3 && gestures.threeFingerDrag) {
                let sens = manager.sensitivity
                manager.send(["type": "mouse_move", "dx": dx * sens, "dy": dy * sens])
                lastHapticDist += hypot(dx, dy)
                if lastHapticDist >= 30 {
                    haptic("select")
                    lastHapticDist = 0
                }
            } else if count == 2 {
                if gestures.twoFingerRightEdgeNotif && start.x > view.bounds.width - 36 && totalDx < -60 && !gestureFiredInSession {
                    gestureFiredInSession = true
                    haptic("heavy")
                    manager.send(["type": "gesture", "name": "notification_center"])
                } else if gestures.twoFingerScroll && maxSingleFingerTravel > 12 {
                    // Silky-smooth 2-finger / 2-thumb scroll with fractional accumulator
                    isScrollingInSession = true
                    let dir: CGFloat = gestures.naturalScroll ? 1.0 : -1.0
                    scrollAccumY += dy * 4.2 * dir
                    scrollAccumX += dx * 3.0 * dir
                    let sendY = Int(scrollAccumY)
                    let sendX = Int(scrollAccumX)
                    if sendY != 0 || sendX != 0 {
                        scrollAccumY -= CGFloat(sendY)
                        scrollAccumX -= CGFloat(sendX)
                        manager.send(["type": "mouse_scroll", "dx": sendX, "dy": sendY])
                    }
                    lastHapticDist += hypot(dx, dy)
                    if lastHapticDist >= 42 {
                        haptic("select")
                        lastHapticDist = 0
                    }
                }
            } else if count == 3 && !gestures.threeFingerDrag && !gestureFiredInSession {
                if gestures.threeFingerTaskViewDesktop && abs(totalDy) > 55 && abs(totalDy) > abs(totalDx) {
                    gestureFiredInSession = true
                    haptic("heavy")
                    manager.send(["type": "gesture", "name": totalDy < 0 ? "task_view" : "show_desktop"])
                } else if gestures.threeFingerSwitchApps && abs(totalDx) > 65 && abs(totalDx) > abs(totalDy) {
                    gestureFiredInSession = true
                    haptic("medium")
                    manager.send(["type": "gesture", "name": totalDx > 0 ? "app_switch_next" : "app_switch_prev"])
                }
            } else if count >= 4 && !gestureFiredInSession {
                if gestures.fourFingerTaskViewDesktop && abs(totalDy) > 55 && abs(totalDy) > abs(totalDx) {
                    gestureFiredInSession = true
                    haptic("heavy")
                    manager.send(["type": "gesture", "name": totalDy < 0 ? "task_view" : "show_desktop"])
                } else if gestures.fourFingerSwitchDesktops && abs(totalDx) > 65 && abs(totalDx) > abs(totalDy) {
                    gestureFiredInSession = true
                    haptic("medium")
                    manager.send(["type": "gesture", "name": totalDx > 0 ? "desktop_right" : "desktop_left"])
                }
            }

            lastCentroid = c
        }

        func touchesEnded(_ remaining: Set<UITouch>, in view: UIView) {
            // Update centroid cleanly if one thumb lifted slightly before the other
            if !remaining.isEmpty {
                lastCentroid = centroid(of: remaining, in: view)
                return
            }

            let elapsed = Date().timeIntervalSince(sessionStartTime)

            if isDraggingWithMouseDown {
                manager.send(["type": "mouse_up", "button": "left"])
                isDraggingWithMouseDown = false
            } else if !gestureFiredInSession && !isScrollingInSession && maxSingleFingerTravel < 18 && elapsed < 0.38 {
                switch maxTouchesInSession {
                case 1:
                    if gestures.tapToClick, let start = startCentroid {
                        if gestures.bottomRightCornerClick && start.x > view.bounds.width * 0.78 && start.y > view.bounds.height * 0.78 {
                            haptic("heavy")
                            manager.send(["type": "mouse_click", "button": "right"])
                        } else {
                            let now = Date()
                            if now.timeIntervalSince(lastTapTime) < 0.28 {
                                haptic("heavy")
                                manager.send(["type": "mouse_click", "button": "left", "double": true])
                                lastTapTime = .distantPast
                            } else {
                                haptic("medium")
                                manager.send(["type": "mouse_click", "button": "left"])
                                lastTapTime = now
                            }
                        }
                    }
                case 2:
                    if gestures.twoFingerRightClick {
                        haptic("heavy")
                        manager.send(["type": "mouse_click", "button": "right"])
                    }
                case 3:
                    if gestures.threeFingerTapSearch {
                        haptic("heavy")
                        manager.send(["type": "gesture", "name": "search"])
                    }
                default:
                    if gestures.fourFingerNotificationCenter {
                        haptic("heavy")
                        manager.send(["type": "gesture", "name": "notification_center"])
                    }
                }
            }

            touchStartPoints.removeAll()
            lastCentroid = nil
            startCentroid = nil
            maxTouchesInSession = 0
            maxSingleFingerTravel = 0
            gestureFiredInSession = false
            isScrollingInSession = false
            lastHapticDist = 0
        }

        private func centroid(of touches: Set<UITouch>, in view: UIView) -> CGPoint {
            var sx: CGFloat = 0
            var sy: CGFloat = 0
            for t in touches {
                let p = t.location(in: view)
                sx += p.x
                sy += p.y
            }
            let n = CGFloat(max(1, touches.count))
            return CGPoint(x: sx / n, y: sy / n)
        }
    }
}

final class TrackpadSurfaceUIView: UIView {
    weak var coordinator: PrecisionTrackpadView.Coordinator?
    private var activeTouches = Set<UITouch>()

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        activeTouches.formUnion(touches)
        coordinator?.touchesBegan(touches, allTouches: activeTouches, in: self)
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        coordinator?.touchesMoved(activeTouches, in: self)
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        activeTouches.subtract(touches)
        coordinator?.touchesEnded(activeTouches, in: self)
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        activeTouches.subtract(touches)
        coordinator?.touchesEnded(activeTouches, in: self)
    }
}
