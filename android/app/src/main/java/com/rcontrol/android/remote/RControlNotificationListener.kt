package com.rcontrol.android.remote

import android.app.Notification
import android.app.RemoteInput
import android.content.Intent
import android.os.Bundle
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONArray
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * Notification read / reply / dismiss for laptop -> phone control.
 *
 * User enables by hand: Settings > Notifications > Device & app notifications
 * > R Control. Forwarding happens only while the agent runs AND both the
 * phone + laptop "notifications" toggles are on (server drops events too).
 */
class RControlNotificationListener : NotificationListenerService() {

    companion object {
        @Volatile var instance: RControlNotificationListener? = null
        fun isEnabled() = instance != null
    }

    override fun onListenerConnected() { instance = this }
    override fun onListenerDisconnected() { if (instance === this) instance = null }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        sbn ?: return
        if (!AgentService.running) return
        if (!RemotePrefs.toggle(this, "notifications")) return
        val n = sbn.notification ?: return
        val extras = n.extras ?: Bundle()
        val event = JSONObject()
            .put("kind", "notification")
            .put("key", sbn.key)
            .put("app", sbn.packageName)
            .put("title", extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: "")
            .put("text", extras.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: "")
            .put("can_reply", replyAction(n) != null)
        thread { try { RemoteHttp.postJson(this, "/api/phone/event", event) } catch (_: Exception) {} }
    }

    fun listJson(): JSONArray {
        val arr = JSONArray()
        for (sbn in activeNotifications ?: emptyArray()) {
            val n = sbn.notification ?: continue
            val extras = n.extras ?: Bundle()
            arr.put(JSONObject()
                .put("key", sbn.key).put("app", sbn.packageName)
                .put("title", extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: "")
                .put("text", extras.getCharSequence(Notification.EXTRA_TEXT)?.toString() ?: "")
                .put("can_reply", replyAction(n) != null))
        }
        return arr
    }

    private fun replyAction(n: Notification): Notification.Action? =
        n.actions?.firstOrNull { a -> a.remoteInputs?.isNotEmpty() == true }

    /** Reply through the notification's own RemoteInput (e.g. WhatsApp). */
    fun reply(key: String, text: String): Boolean {
        val sbn = (activeNotifications ?: emptyArray()).firstOrNull { it.key == key } ?: return false
        val action = replyAction(sbn.notification ?: return false) ?: return false
        val intent = Intent()
        val bundle = Bundle()
        for (ri in action.remoteInputs) bundle.putCharSequence(ri.resultKey, text)
        RemoteInput.addResultsToIntent(action.remoteInputs, intent, bundle)
        return try { action.actionIntent.send(this, 0, intent); true } catch (_: Exception) { false }
    }

    fun dismiss(key: String): Boolean = try { cancelNotification(key); true }
        catch (_: Exception) { false }
}
