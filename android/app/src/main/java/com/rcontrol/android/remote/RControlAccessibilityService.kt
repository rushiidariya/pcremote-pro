package com.rcontrol.android.remote

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.os.Build
import android.os.Bundle
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

/**
 * Input injection for laptop -> phone control (tap / swipe / text / keys).
 *
 * The user must enable this by hand in Android Settings > Accessibility —
 * the app cannot enable it silently, by design. Commands only arrive from
 * the paired laptop through AgentService, and only while the phone-side
 * "input" toggle AND the laptop toggle are both on.
 */
class RControlAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile var instance: RControlAccessibilityService? = null
        fun isEnabled() = instance != null
    }

    override fun onServiceConnected() { instance = this }
    override fun onDestroy() { if (instance === this) instance = null; super.onDestroy() }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    private fun gesture(path: Path, durationMs: Long): Boolean {
        val stroke = GestureDescription.StrokeDescription(path, 0, durationMs.coerceIn(1, 3000))
        return dispatchGesture(GestureDescription.Builder().addStroke(stroke).build(), null, null)
    }

    fun tap(x: Float, y: Float) = gesture(Path().apply { moveTo(x, y) }, 60)
    fun longPress(x: Float, y: Float) = gesture(Path().apply { moveTo(x, y) }, 650)
    fun swipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long) =
        gesture(Path().apply { moveTo(x1, y1); lineTo(x2, y2) }, durationMs)

    /** Type into the focused field: ACTION_SET_TEXT, else clipboard + paste. */
    fun typeText(text: String): Boolean {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        if (focused != null) {
            val args = Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
            }
            if (focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return true
            // Append-style fields: paste keeps existing text.
            val cm = getSystemService(CLIPBOARD_SERVICE) as android.content.ClipboardManager
            cm.setPrimaryClip(android.content.ClipData.newPlainText("R Control", text))
            if (focused.performAction(AccessibilityNodeInfo.ACTION_PASTE)) return true
        }
        return false
    }

    fun global(action: String): Boolean = when (action) {
        "back" -> performGlobalAction(GLOBAL_ACTION_BACK)
        "home" -> performGlobalAction(GLOBAL_ACTION_HOME)
        "recents" -> performGlobalAction(GLOBAL_ACTION_RECENTS)
        "notifications" -> performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS)
        "lock" -> if (Build.VERSION.SDK_INT >= 28)
            performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN) else false
        else -> false
    }
}
