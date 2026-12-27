package com.rcontrol.android

import android.app.Activity
import android.app.RecoverableSecurityException
import android.content.ContentUris
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Deletes ONLY R Control installer APKs from Downloads (TV storage clean).
 * Allowlist by exact name pattern, Downloads collection only, no arbitrary
 * paths. If Android needs user consent (file owned by Browser/Downloader),
 * returns the consent IntentSender for the Activity to launch.
 */
object FileCleaner {
    private val ALLOWED = Regex("""(?i)^(r\.apk|R-Control-TV\.apk|R-Control-Android(-v[0-9.]+)?\.apk)$""")

    fun isAllowed(name: String): Boolean = ALLOWED.matches(name.substringAfterLast("/"))

    fun clean(context: Context): JSONObject {
        val deleted = JSONArray(); var freed = 0L; var consent: android.content.IntentSender? = null
        // Direct files in public Downloads (works when we own / can access them)
        try {
            val dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
            dir?.listFiles()?.filter { isAllowed(it.name) }?.forEach { f ->
                val size = f.length()
                if (f.delete()) { deleted.put(f.name); freed += size }
            }
        } catch (_: Exception) {}
        // MediaStore Downloads entries (Browser/Downloader-owned files)
        if (Build.VERSION.SDK_INT >= 29) {
            val cols = arrayOf(MediaStore.Downloads._ID,
                MediaStore.Downloads.DISPLAY_NAME, MediaStore.Downloads.SIZE)
            try {
                context.contentResolver.query(MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                    cols, null, null, null)?.use { c ->
                    while (c.moveToNext()) {
                        val name = c.getString(1) ?: continue
                        if (!isAllowed(name)) continue
                        val uri = ContentUris.withAppendedId(
                            MediaStore.Downloads.EXTERNAL_CONTENT_URI, c.getLong(0))
                        try {
                            if (context.contentResolver.delete(uri, null, null) > 0) {
                                deleted.put(name); freed += c.getLong(2)
                            }
                        } catch (e: RecoverableSecurityException) {
                            if (Build.VERSION.SDK_INT >= 30) consent = e.userAction.actionIntent.intentSender
                        } catch (_: Exception) {}
                    }
                }
            } catch (_: Exception) {}
        }
        val r = JSONObject().put("deleted", deleted).put("freed_bytes", freed)
            .put("needs_consent", consent != null)
        if (consent != null) pendingConsent = consent
        return r
    }
    @Volatile var pendingConsent: android.content.IntentSender? = null

    fun cleanWithConsent(activity: Activity, requestCode: Int): JSONObject {
        val r = clean(activity)
        val sender = pendingConsent
        if (sender != null) {
            pendingConsent = null
            try { activity.startIntentSenderForResult(sender, requestCode, null, 0, 0, 0) }
            catch (_: Exception) {}
        }
        return r
    }
}
