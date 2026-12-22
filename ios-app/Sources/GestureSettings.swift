import SwiftUI

@MainActor
final class GestureSettings: ObservableObject {
    @AppStorage("g_tap_click") var tapToClick: Bool = true
    @AppStorage("g_double_tap_drag") var doubleTapDrag: Bool = true
    @AppStorage("g_two_finger_right_click") var twoFingerRightClick: Bool = true
    @AppStorage("g_corner_right_click") var bottomRightCornerClick: Bool = true
    @AppStorage("g_two_finger_scroll") var twoFingerScroll: Bool = true
    @AppStorage("g_natural_scroll") var naturalScroll: Bool = true
    @AppStorage("g_pinch_zoom") var pinchToZoom: Bool = true
    @AppStorage("g_smart_zoom") var twoFingerSmartZoom: Bool = true
    @AppStorage("g_two_finger_rotate") var twoFingerRotate: Bool = false
    @AppStorage("g_force_click") var forceClickLookup: Bool = true
    @AppStorage("g_three_finger_drag") var threeFingerDrag: Bool = false
    @AppStorage("g_three_finger_tap") var threeFingerTapSearch: Bool = true
    @AppStorage("g_three_finger_ud") var threeFingerTaskViewDesktop: Bool = true
    @AppStorage("g_three_finger_lr") var threeFingerSwitchApps: Bool = true
    @AppStorage("g_four_finger_tap") var fourFingerNotificationCenter: Bool = true
    @AppStorage("g_four_finger_ud") var fourFingerTaskViewDesktop: Bool = true
    @AppStorage("g_four_finger_lr") var fourFingerSwitchDesktops: Bool = true
    @AppStorage("g_four_finger_pinch") var fourFingerPinchStartDesktop: Bool = true
    @AppStorage("g_right_edge_notif") var twoFingerRightEdgeNotif: Bool = true
}
