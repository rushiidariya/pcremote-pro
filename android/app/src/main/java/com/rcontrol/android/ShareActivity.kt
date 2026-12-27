package com.rcontrol.android

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlin.concurrent.thread

/**
 * R Drop Share — Android share-sheet target ("Send with R 💧").
 *
 * Appears in the system share sheet from Gallery / Files / any app via
 * ACTION_SEND / ACTION_SEND_MULTIPLE. Content URIs are copied into the
 * app cache with size limits (no broad storage permission needed), an
 * offer is created on the paired laptop, and bytes move only after the
 * laptop accept prompt — same flow as iPhone/Windows.
 */
class ShareActivity : Activity() {

    private lateinit var status: TextView
    private lateinit var progress: ProgressBar

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (24 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(pad, pad, pad, pad)
        }
        root.addView(TextView(this).apply {
            text = "💧 R Drop Share"; textSize = 22f; gravity = Gravity.CENTER
        })
        status = TextView(this).apply {
            text = "Taiyaar karu chhu…"; textSize = 15f; gravity = Gravity.CENTER
        }
        root.addView(status)
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100; progress = 0
        }
        root.addView(progress)
        root.addView(Button(this).apply {
            text = "Bandh kar"
            setOnClickListener { finish() }
        })
        setContentView(root)

        val uris = sharedUris(intent)
        val text = intent.getStringExtra(Intent.EXTRA_TEXT) ?: ""
        thread { runShare(uris, text) }
    }

    private fun sharedUris(intent: Intent): List<Uri> {
        val out = mutableListOf<Uri>()
        when (intent.action) {
            Intent.ACTION_SEND -> {
                @Suppress("DEPRECATION")
                (intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))?.let { out.add(it) }
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                @Suppress("DEPRECATION")
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)
                    ?.let { out.addAll(it) }
            }
        }
        return out.take(20)
    }

    private fun say(msg: String) = runOnUiThread { status.text = msg }

    private fun runShare(uris: List<Uri>, text: String) {
        try {
            val prefs = getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
            val host = prefs.getString("host", "") ?: ""
            val token = loadToken()
            if (host.isBlank() || token.isBlank()) {
                say("Pehla R Control app kholi ne laptop sathe pair kar bhai 📱\nPachhi share ma \"Send with R\" thi mokli shakase.")
                return
            }
            if (uris.isEmpty() && text.isBlank()) {
                say("Share ma kai malyu nahi bhai 😅")
                return
            }
            // Copy content URIs to cache with limits; originals untouched.
            val cacheDir = File(cacheDir, "r-drop-share").apply { mkdirs() }
            val staged = mutableListOf<Pair<String, File>>()
            for ((i, uri) in uris.withIndex()) {
                val name = displayName(uri) ?: "shared-$i.bin"
                val dest = File(cacheDir, "$i-$name")
                var total = 0L
                contentResolver.openInputStream(uri)?.use { input ->
                    dest.outputStream().use { output ->
                        val buf = ByteArray(1024 * 1024)
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            total += n
                            if (total > 1024L * 1024 * 1024) {
                                dest.delete()
                                throw Exception("File bau moti chhe (1 GiB max)")
                            }
                            output.write(buf, 0, n)
                        }
                    }
                } ?: throw Exception("File vachi na shakayu: $name")
                staged.add(name to dest)
            }

            say("Laptop ne puchhu chhu… tya accept karje 👍🏻")
            val filesJson = JSONArray()
            for ((name, file) in staged) {
                filesJson.put(JSONObject().put("name", name).put("size", file.length()))
            }
            val offer = postJson(host, "/api/drop-share/offers?pin=${enc(token)}",
                JSONObject()
                    .put("sender_name", "Android phone")
                    .put("sender_platform", "Android")
                    .put("files", filesJson)
                    .put("text", text))
            val offerId = offer.getString("id")
            var state = offer.optString("status", "pending")
            var tries = 0
            while (state == "pending" && tries < 60) {
                Thread.sleep(2000); tries++
                state = getJson(host, "/api/drop-share/offers/$offerId?pin=${enc(token)}")
                    .optString("status", state)
            }
            if (state == "declined") { say("Laptop par decline thai gayu bhai 😅"); return }
            if (state != "accepted" && state != "completed") {
                say("Accept no jawab na malyo bhai ⏳ Laptop chalu chhe ne joi le."); return
            }
            for ((i, pair) in staged.withIndex()) {
                val (name, file) = pair
                say("Moklu chhu: $name…")
                uploadFile(host, "/api/drop-share/offers/$offerId/files/$i?pin=${enc(token)}",
                    name, file) { frac ->
                    runOnUiThread {
                        progress.progress = ((i + frac) * 100 / staged.size).toInt()
                    }
                }
                file.delete()
            }
            runOnUiThread { progress.progress = 100 }
            say("Badhu laptop par pahonchi gayu bhai 🎉\nPhoto Pictures\\R Control ma, file Downloads\\R Control ma.")
        } catch (e: Exception) {
            say("Na gayu bhai 😅 ${e.message ?: "farethi try karje"}")
        }
    }

    private fun displayName(uri: Uri): String? {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME),
            null, null, null)?.use { cursor ->
            if (cursor.moveToFirst()) {
                val idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (idx >= 0) return cursor.getString(idx)
            }
        }
        return uri.lastPathSegment
    }

    private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8")

    private fun postJson(host: String, path: String, body: JSONObject): JSONObject {
        val conn = (URL("http://$host$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 8000; readTimeout = 30000
            doOutput = true
            setRequestProperty("Content-Type", "application/json")
        }
        conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
        return readJson(conn)
    }

    private fun getJson(host: String, path: String): JSONObject {
        val conn = (URL("http://$host$path").openConnection() as HttpURLConnection).apply {
            connectTimeout = 8000; readTimeout = 30000
        }
        return readJson(conn)
    }

    private fun readJson(conn: HttpURLConnection): JSONObject {
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.bufferedReader()?.readText() ?: "{}"
        val json = try { JSONObject(text) } catch (_: Exception) { JSONObject() }
        if (code !in 200..299) throw Exception(json.optString("detail", "HTTP $code"))
        return json
    }

    private fun uploadFile(host: String, path: String, name: String, file: File,
                           onProgress: (Double) -> Unit) {
        val boundary = "RDropShare" + System.currentTimeMillis()
        val conn = (URL("http://$host$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 8000; readTimeout = 120000
            doOutput = true
            setChunkedStreamingMode(1024 * 1024)
            setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        }
        conn.outputStream.use { out ->
            out.write(("--$boundary\r\n" +
                "Content-Disposition: form-data; name=\"file\"; filename=\"$name\"\r\n" +
                "Content-Type: application/octet-stream\r\n\r\n").toByteArray(Charsets.UTF_8))
            var sent = 0L
            file.inputStream().use { input ->
                val buf = ByteArray(1024 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    sent += n
                    if (file.length() > 0) onProgress(sent.toDouble() / file.length())
                }
            }
            out.write("\r\n--$boundary--\r\n".toByteArray(Charsets.UTF_8))
        }
        readJson(conn)
    }

    // Same Keystore-encrypted token MainActivity stores after pairing.
    private fun loadToken(): String {
        val prefs = getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
        val stored = prefs.getString("token_enc", "") ?: ""
        if (stored.isBlank()) return ""
        return try {
            val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            val key = (ks.getKey("rcontrol_token", null) as? SecretKey) ?: run {
                val gen = KeyGenerator.getInstance(
                    KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
                gen.init(KeyGenParameterSpec.Builder("rcontrol_token",
                    KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .build())
                gen.generateKey()
            }
            val packed = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key,
                GCMParameterSpec(128, packed.copyOfRange(0, 12)))
            String(cipher.doFinal(packed.copyOfRange(12, packed.size)), Charsets.UTF_8)
        } catch (_: Exception) { "" }
    }
}
