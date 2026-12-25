package com.rcontrol.android.remote

import android.content.Context
import android.util.Base64
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec

/**
 * Shared bits for phone control (laptop -> this phone).
 *
 * Double gate: a capability works only if the LAPTOP toggle is on AND the
 * phone toggle here is on AND Android's own consent was given (MediaProjection
 * dialog / Accessibility settings / Notification access settings).
 * Phone toggles default OFF. Nothing runs until the user taps Start in
 * RemoteActivity, and a persistent notification shows while the agent runs.
 */
object RemotePrefs {
    val CAPABILITIES = listOf("screen", "input", "notifications", "files", "clipboard", "device")

    fun prefs(ctx: Context) = ctx.getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
    fun host(ctx: Context): String = prefs(ctx).getString("host", "") ?: ""
    fun toggle(ctx: Context, cap: String): Boolean =
        prefs(ctx).getBoolean("remote_$cap", false)
    fun setToggle(ctx: Context, cap: String, on: Boolean) =
        prefs(ctx).edit().putBoolean("remote_$cap", on).apply()
    fun togglesJson(ctx: Context): JSONObject =
        JSONObject().apply { CAPABILITIES.forEach { put(it, toggle(ctx, it)) } }

    /** Same Keystore-encrypted token MainActivity saved after laptop approval. */
    fun loadToken(ctx: Context): String {
        val stored = prefs(ctx).getString("token_enc", "") ?: ""
        if (stored.isBlank()) return ""
        return try {
            val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            val key = ks.getKey("rcontrol_token", null) ?: return ""
            val packed = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, packed.copyOfRange(0, 12)))
            String(cipher.doFinal(packed.copyOfRange(12, packed.size)), Charsets.UTF_8)
        } catch (_: Exception) { "" }
    }
}

object RemoteHttp {
    private fun conn(ctx: Context, path: String, method: String = "GET"): HttpURLConnection {
        val host = RemotePrefs.host(ctx)
        val token = RemotePrefs.loadToken(ctx)
        val sep = if (path.contains("?")) "&" else "?"
        val url = URL("http://$host$path${sep}pin=${java.net.URLEncoder.encode(token, "UTF-8")}")
        return (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 8000
            readTimeout = 30000
        }
    }

    fun postJson(ctx: Context, path: String, body: JSONObject): JSONObject {
        val c = conn(ctx, path, "POST").apply {
            doOutput = true; setRequestProperty("Content-Type", "application/json")
        }
        c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
        return readJson(c)
    }

    fun getJson(ctx: Context, path: String): JSONObject = readJson(conn(ctx, path))

    fun postBytes(ctx: Context, path: String, bytes: ByteArray) {
        val c = conn(ctx, path, "POST").apply {
            doOutput = true; setRequestProperty("Content-Type", "image/jpeg")
        }
        c.outputStream.use { it.write(bytes) }
        c.responseCode // drain
        c.disconnect()
    }

    private fun readJson(c: HttpURLConnection): JSONObject {
        val code = c.responseCode
        val stream = if (code in 200..299) c.inputStream else c.errorStream
        val text = stream?.bufferedReader()?.readText() ?: "{}"
        val json = try { JSONObject(text) } catch (_: Exception) { JSONObject() }
        if (code !in 200..299) throw Exception(json.optString("detail", "HTTP $code"))
        return json
    }
}
