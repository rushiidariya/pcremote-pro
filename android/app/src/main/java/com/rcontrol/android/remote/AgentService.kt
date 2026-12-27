package com.rcontrol.android.remote

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.media.ImageReader
import android.media.Ringtone
import android.media.RingtoneManager
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.IBinder
import android.provider.MediaStore
import android.util.Base64
import android.util.DisplayMetrics
import android.view.WindowManager
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import kotlin.concurrent.thread

/**
 * Phone-control agent: long-polls the paired laptop for commands and runs
 * them ONLY if every gate allows it:
 *   laptop toggle (server refuses to queue otherwise)
 *   + phone toggle (checked again here)
 *   + Android consent (accessibility / notification access / MediaProjection)
 *
 * Started by hand from RemoteActivity, runs as a foreground service with a
 * persistent visible notification ("R Control phone agent ON — tap to stop").
 * Never silent, never auto-started on boot.
 */
class AgentService : Service() {

    companion object {
        @Volatile var running = false
        // MediaProjection consent result, handed over by RemoteActivity.
        // Android requires a fresh user consent dialog per capture session.
        @Volatile var projectionResultCode: Int = 0
        @Volatile var projectionData: Intent? = null

        fun start(ctx: Context) {
            val i = Intent(ctx, AgentService::class.java)
            if (Build.VERSION.SDK_INT >= 26) ctx.startForegroundService(i) else ctx.startService(i)
        }
        fun stop(ctx: Context) = ctx.stopService(Intent(ctx, AgentService::class.java))
    }

    @Volatile private var alive = false
    private var projection: MediaProjection? = null
    private var imageReader: ImageReader? = null
    @Volatile private var streaming = false
    private var ringtone: Ringtone? = null
    @Volatile private var ringing = false

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (alive) return START_STICKY
        alive = true; running = true
        startForeground(4711, buildNotification())
        thread(name = "r-phone-agent") { loop() }
        return START_STICKY
    }

    override fun onDestroy() {
        alive = false; running = false
        stopScreen(); stopRing()
        super.onDestroy()
    }

    private fun buildNotification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            nm.createNotificationChannel(NotificationChannel(
                "r_phone_agent", "R Control phone agent",
                NotificationManager.IMPORTANCE_LOW))
        }
        val open = PendingIntent.getActivity(this, 0,
            Intent(this, RemoteActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = if (Build.VERSION.SDK_INT >= 26)
            Notification.Builder(this, "r_phone_agent") else Notification.Builder(this)
        return b.setContentTitle("R Control phone agent ON 💧")
            .setContentText("Laptop thi control thai shake chhe. Bandh karva tap kar.")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentIntent(open).setOngoing(true).build()
    }

    private fun battery(): Int {
        val bm = getSystemService(BatteryManager::class.java)
        return bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
    }

    private fun hello() {
        val info = JSONObject()
            .put("model", Build.MODEL)
            .put("battery", battery())
            .put("phone_toggles", RemotePrefs.togglesJson(this))
            .put("permissions", JSONObject()
                .put("accessibility", RControlAccessibilityService.isEnabled())
                .put("notifications", RControlNotificationListener.isEnabled())
                .put("screen_consent", projectionData != null))
        RemoteHttp.postJson(this, "/api/phone/hello", info)
    }

    private fun loop() {
        while (alive) {
            try {
                hello()
                val r = RemoteHttp.getJson(this, "/api/phone/poll?wait=20")
                val cmds = r.optJSONArray("commands") ?: JSONArray()
                for (i in 0 until cmds.length()) execute(cmds.getJSONObject(i))
            } catch (_: Exception) {
                // Laptop asleep / Wi-Fi change: wait, then retry. Agent stays
                // visible in the notification; user can stop it any time.
                Thread.sleep(5000)
            }
        }
    }

    private fun capabilityOf(type: String): String? = when (type) {
        "screen_start", "screen_stop", "screenshot" -> "screen"
        "tap", "swipe", "long_press", "text", "key", "global" -> "input"
        "notif_list", "notif_reply", "notif_dismiss" -> "notifications"
        "file_list", "file_get", "file_put", "file_delete_installers" -> "files"
        "clipboard_get", "clipboard_set" -> "clipboard"
        "device_info", "find_phone", "lock_phone", "ring_stop", "app_list", "app_launch", "volume" -> "device"
        else -> null
    }

    private fun execute(cmd: JSONObject) {
        val id = cmd.optString("id")
        val type = cmd.optString("type")
        val p = cmd.optJSONObject("params") ?: JSONObject()
        val result = JSONObject().put("command_id", id)
        try {
            val cap = capabilityOf(type) ?: throw Exception("Unknown command $type")
            if (!RemotePrefs.toggle(this, cap))
                throw Exception("Phone par '$cap' OFF chhe bhai. R Control > Phone control ma on kar.")
            val data = run(type, p)
            result.put("ok", true).put("data", data)
        } catch (e: Exception) {
            result.put("ok", false).put("error", e.message ?: "failed")
        }
        try { RemoteHttp.postJson(this, "/api/phone/result", result) } catch (_: Exception) {}
    }

    private fun screenSize(): Pair<Int, Int> {
        val wm = getSystemService(WindowManager::class.java)
        return if (Build.VERSION.SDK_INT >= 30) {
            val b = wm.currentWindowMetrics.bounds; b.width() to b.height()
        } else {
            val m = DisplayMetrics()
            @Suppress("DEPRECATION") wm.defaultDisplay.getRealMetrics(m)
            m.widthPixels to m.heightPixels
        }
    }

    private fun a11y(): RControlAccessibilityService =
        RControlAccessibilityService.instance
            ?: throw Exception("Accessibility OFF chhe bhai. Settings > Accessibility > R Control on kar.")

    private fun run(type: String, p: JSONObject): Any {
        val (w, h) = screenSize()
        return when (type) {
            "tap" -> a11y().tap((p.optDouble("x") * w).toFloat(), (p.optDouble("y") * h).toFloat())
            "long_press" -> a11y().longPress((p.optDouble("x") * w).toFloat(), (p.optDouble("y") * h).toFloat())
            "swipe" -> a11y().swipe(
                (p.optDouble("x1") * w).toFloat(), (p.optDouble("y1") * h).toFloat(),
                (p.optDouble("x2") * w).toFloat(), (p.optDouble("y2") * h).toFloat(),
                p.optLong("duration_ms", 300))
            "text" -> a11y().typeText(p.optString("text"))
            "global", "key" -> a11y().global(p.optString("action", p.optString("key")))
            "lock_phone" -> a11y().global("lock")
            "screen_start" -> { startScreen(); "screen streaming chalu" }
            "screen_stop" -> { stopScreen(); "screen bandh" }
            "screenshot" -> { startScreen(oneShot = true); "screenshot moklyo" }
            "notif_list" -> (RControlNotificationListener.instance
                ?: throw Exception("Notification access OFF chhe bhai.")).listJson()
            "notif_reply" -> (RControlNotificationListener.instance
                ?: throw Exception("Notification access OFF chhe bhai."))
                .reply(p.optString("key"), p.optString("text"))
            "notif_dismiss" -> (RControlNotificationListener.instance
                ?: throw Exception("Notification access OFF chhe bhai."))
                .dismiss(p.optString("key"))
            "clipboard_get" -> clipboardGet()
            "clipboard_set" -> { clipboardSet(p.optString("text")); true }
            "device_info" -> JSONObject()
                .put("model", Build.MODEL).put("android", Build.VERSION.RELEASE)
                .put("battery", battery()).put("screen", "${w}x$h")
                .put("accessibility", RControlAccessibilityService.isEnabled())
                .put("notifications", RControlNotificationListener.isEnabled())
            "find_phone" -> { findPhone(); "ring chalu bhai 🔔" }
            "ring_stop" -> { stopRing(); true }
            "file_list" -> listFiles()
            "file_get" -> fileGet(p.optLong("id"))
            "file_put" -> filePut(p.optString("name"), p.optString("data_b64"))
            "file_delete_installers" -> com.rcontrol.android.FileCleaner.clean(this)
            "app_list" -> appList()
            "app_launch" -> appLaunch(p.optString("package"))
            "volume" -> volume(p.optString("action"))
            else -> throw Exception("Unknown command $type")
        }
    }

    private fun appList(): JSONArray {
        val arr = JSONArray()
        packageManager.getInstalledApplications(0)
            .filter { packageManager.getLaunchIntentForPackage(it.packageName) != null ||
                packageManager.getLeanbackLaunchIntentForPackage(it.packageName) != null }
            .take(200).forEach { arr.put(JSONObject()
                .put("package", it.packageName)
                .put("label", packageManager.getApplicationLabel(it).toString())) }
        return arr
    }
    private fun appLaunch(pkg: String): String {
        val i = packageManager.getLeanbackLaunchIntentForPackage(pkg)
            ?: packageManager.getLaunchIntentForPackage(pkg)
            ?: throw Exception("App na mali bhai: $pkg")
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); startActivity(i); return "kholyu: $pkg"
    }
    private fun volume(action: String): Int {
        val am = getSystemService(AudioManager::class.java)
        val dir = when (action) { "up" -> AudioManager.ADJUST_RAISE
            "down" -> AudioManager.ADJUST_LOWER; "mute" -> AudioManager.ADJUST_TOGGLE_MUTE
            else -> throw Exception("volume action up/down/mute") }
        am.adjustStreamVolume(AudioManager.STREAM_MUSIC, dir, AudioManager.FLAG_SHOW_UI)
        return am.getStreamVolume(AudioManager.STREAM_MUSIC)
    }
    // ---- clipboard (honest limit: Android 10+ blocks background READ;
    // get works only while R Control is in foreground; set always works) ----
    private fun clipboardGet(): String {
        val cm = getSystemService(ClipboardManager::class.java)
        val text = cm.primaryClip?.takeIf { it.itemCount > 0 }
            ?.getItemAt(0)?.coerceToText(this)?.toString() ?: ""
        if (text.isEmpty()) throw Exception(
            "Clipboard khali chhe athva Android background ma read nathi kartu bhai " +
            "(R Control phone par khullu hoy to j male).")
        return text
    }
    private fun clipboardSet(text: String) {
        getSystemService(ClipboardManager::class.java)
            .setPrimaryClip(ClipData.newPlainText("R Control", text))
    }

    // ---- find phone: loud ring + flashlight blink, stoppable ----
    private fun findPhone() {
        val am = getSystemService(AudioManager::class.java)
        am.setStreamVolume(AudioManager.STREAM_ALARM,
            am.getStreamMaxVolume(AudioManager.STREAM_ALARM), 0)
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
        ringtone = RingtoneManager.getRingtone(this, uri)?.apply {
            if (Build.VERSION.SDK_INT >= 28) isLooping = true
            play()
        }
        ringing = true
        thread {
            val cm = getSystemService(CameraManager::class.java)
            val cam = cm.cameraIdList.firstOrNull() ?: return@thread
            var on = false
            while (ringing) {
                on = !on
                try { cm.setTorchMode(cam, on) } catch (_: Exception) {}
                Thread.sleep(400)
            }
            try { cm.setTorchMode(cam, false) } catch (_: Exception) {}
        }
        thread { Thread.sleep(120_000); stopRing() } // auto-stop after 2 min
    }
    private fun stopRing() { ringing = false; ringtone?.stop(); ringtone = null }

    // ---- files via MediaStore (no broad storage permission needed) ----
    private fun listFiles(): JSONArray {
        val arr = JSONArray()
        val cols = arrayOf(MediaStore.Files.FileColumns._ID,
            MediaStore.Files.FileColumns.DISPLAY_NAME, MediaStore.Files.FileColumns.SIZE)
        contentResolver.query(MediaStore.Files.getContentUri("external"), cols,
            null, null, "${MediaStore.Files.FileColumns.DATE_MODIFIED} DESC")
            ?.use { c ->
                var n = 0
                while (c.moveToNext() && n < 100) {
                    arr.put(JSONObject().put("id", c.getLong(0))
                        .put("name", c.getString(1) ?: "").put("size", c.getLong(2)))
                    n++
                }
            }
        return arr
    }

    private fun fileGet(id: Long): JSONObject {
        val uri = android.content.ContentUris.withAppendedId(
            MediaStore.Files.getContentUri("external"), id)
        val bytes = contentResolver.openInputStream(uri)?.readBytes()
            ?: throw Exception("File na mali bhai")
        if (bytes.size > 20 * 1024 * 1024) throw Exception("File 20 MiB thi moti chhe bhai")
        return JSONObject().put("data_b64", Base64.encodeToString(bytes, Base64.NO_WRAP))
            .put("size", bytes.size)
    }

    private fun filePut(name: String, b64: String): String {
        val safe = name.substringAfterLast("/").substringAfterLast("\\")
            .ifBlank { "rcontrol-file" }
        val bytes = Base64.decode(b64, Base64.DEFAULT)
        if (Build.VERSION.SDK_INT >= 29) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, safe)
                put(MediaStore.Downloads.RELATIVE_PATH,
                    Environment.DIRECTORY_DOWNLOADS + "/RControl")
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: throw Exception("Save na thayu bhai")
            contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
        } else {
            val dir = java.io.File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                "RControl").apply { mkdirs() }
            java.io.File(dir, safe).writeBytes(bytes)
        }
        return "Downloads/RControl/$safe ma save thayu 👍🏻"
    }

    // ---- screen capture: MediaProjection (fresh consent per session) ----
    private fun startScreen(oneShot: Boolean = false) {
        if (streaming && !oneShot) return
        val data = projectionData ?: throw Exception(
            "Screen consent nathi bhai. Phone par R Control > Phone control > " +
            "\"Screen permission aap\" dabavi ne Allow kar, pachhi farethi try kar.")
        val mpm = getSystemService(MediaProjectionManager::class.java)
        if (projection == null) {
            projection = mpm.getMediaProjection(projectionResultCode, data)
            if (Build.VERSION.SDK_INT >= 34) {
                // Android 14+: must register a callback before createVirtualDisplay.
                projection?.registerCallback(object : MediaProjection.Callback() {
                    override fun onStop() { stopScreen() }
                }, null)
            }
        }
        val (w, h) = screenSize()
        val scale = 720f / maxOf(w, h).coerceAtLeast(1)
        val vw = (w * scale).toInt().coerceAtLeast(2)
        val vh = (h * scale).toInt().coerceAtLeast(2)
        imageReader?.close()
        imageReader = ImageReader.newInstance(vw, vh, PixelFormat.RGBA_8888, 2)
        projection?.createVirtualDisplay("RControlScreen", vw, vh,
            resources.displayMetrics.densityDpi,
            android.hardware.display.DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            imageReader?.surface, null, null)
        streaming = true
        thread(name = "r-screen") {
            while (streaming && alive) {
                val jpeg = grabFrame(vw, vh)
                if (jpeg != null) {
                    try { RemoteHttp.postBytes(this, "/api/phone/frame", jpeg) }
                    catch (_: Exception) {}
                    if (oneShot) break
                }
                Thread.sleep(if (oneShot) 100 else 350)
            }
            if (oneShot) stopScreen()
        }
    }

    private fun grabFrame(vw: Int, vh: Int): ByteArray? {
        val image = try { imageReader?.acquireLatestImage() } catch (_: Exception) { null }
            ?: return null
        try {
            val plane = image.planes[0]
            val rowStride = plane.rowStride
            val pixelStride = plane.pixelStride
            val bmp = Bitmap.createBitmap(
                vw + (rowStride - pixelStride * vw) / pixelStride, vh, Bitmap.Config.ARGB_8888)
            bmp.copyPixelsFromBuffer(plane.buffer)
            val cropped = Bitmap.createBitmap(bmp, 0, 0, vw, vh)
            val out = ByteArrayOutputStream()
            cropped.compress(Bitmap.CompressFormat.JPEG, 60, out)
            return out.toByteArray()
        } catch (_: Exception) { return null } finally { image.close() }
    }

    private fun stopScreen() {
        streaming = false
        try { imageReader?.close() } catch (_: Exception) {}
        imageReader = null
        try { projection?.stop() } catch (_: Exception) {}
        projection = null
        projectionData = null // consent is per-session; ask again next time
    }
}
