package com.rcontrol.android

import android.app.Activity
import android.content.Context
import android.os.Build
import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import android.view.Gravity
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlin.concurrent.thread

/**
 * R Control Android: email login -> laptop approval -> mobile UI (WebView).
 *
 * The device token issued after laptop approval is stored encrypted with an
 * Android Keystore AES-GCM key. It is sent to the receiver in the same
 * `pin` parameter the iPhone uses, so every existing endpoint works.
 */
class MainActivity : Activity() {

    private val prefs by lazy { getSharedPreferences("rcontrol", Context.MODE_PRIVATE) }
    private lateinit var status: TextView
    private var webView: WebView? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val host = prefs.getString("host", "") ?: ""
        val token = loadToken()
        if (host.isNotBlank() && token.isNotBlank()) showRemote(host, token) else showLogin()
        // Quiet auto-update check on launch (GitHub Releases, like Windows):
        // only speaks up when a newer Android APK is actually attached.
        Updater.checkAndPrompt(this, manual = false)
        Updater.startPeriodicCheck(this)
    }

    // ---------- login screen (programmatic, no extra dependencies) ----------
    private fun showLogin() {
        val pad = (20 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        fun label(text: String) = TextView(this).apply { this.text = text; textSize = 13f }
        fun field(hint: String, value: String = "", password: Boolean = false) =
            EditText(this).apply {
                this.hint = hint; setText(value); textSize = 16f
                if (password) inputType =
                    android.text.InputType.TYPE_CLASS_TEXT or
                    android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            }

        root.addView(TextView(this).apply { text = "R Control 💧"; textSize = 26f })
        root.addView(TextView(this).apply {
            text = "Email thi login kar bhai. Pachhi laptop par approve karvu padse — " +
                "approval vagar phone pair nahi thay."
            textSize = 14f
        })
        val hostField = field("Laptop address, e.g. 192.168.1.73:8765",
            prefs.getString("host", "") ?: "")
        val deviceField = field("Device name",
            prefs.getString("device_name", "")?.ifBlank { Build.MODEL } ?: Build.MODEL)
        val emailField = field("Email", prefs.getString("email", "") ?: "")
        val passwordField = field("Password", password = true)
        val codeField = field("6-digit code (email / laptop par \"login code\")")

        root.addView(label("Laptop")); root.addView(hostField)
        root.addView(label("Device name")); root.addView(deviceField)
        root.addView(label("Email")); root.addView(emailField)
        root.addView(label("Password")); root.addView(passwordField)

        fun baseBody() = JSONObject()
            .put("email", emailField.text.toString().trim())
            .put("device_name", deviceField.text.toString().trim().ifBlank { Build.MODEL })
            .put("platform", "Android")

        fun begin(host: String, pending: JSONObject) {
            prefs.edit()
                .putString("host", host)
                .putString("email", emailField.text.toString().trim())
                .putString("device_name", deviceField.text.toString().trim())
                .apply()
            val requestId = pending.getString("request_id")
            setStatus("Request mokli didhi 👍🏻 Laptop par R bar ma lakho:\npending\n" +
                "pachhi: approve $requestId\nApproval ni raah jou chhu…")
            thread { pollApproval(host, requestId, pending.getString("claim_secret")) }
        }

        root.addView(Button(this).apply {
            text = "Login"
            setOnClickListener {
                val host = normalizeHost(hostField.text.toString())
                if (host == null) { setStatus("Laptop address barabar lakho bhai 😅"); return@setOnClickListener }
                setStatus("Login check thai chhe…")
                thread {
                    try {
                        val pending = postJson(host, "/api/login/request",
                            baseBody().put("password", passwordField.text.toString()))
                        runOnUiThread { begin(host, pending) }
                    } catch (e: Exception) {
                        runOnUiThread { setStatus("Na thayu bhai 😅 ${e.message}") }
                    }
                }
            }
        })
        root.addView(label("— athva one-time code —"))
        root.addView(codeField)
        root.addView(Button(this).apply {
            text = "Send / show code"
            setOnClickListener {
                val host = normalizeHost(hostField.text.toString())
                if (host == null) { setStatus("Laptop address barabar lakho bhai 😅"); return@setOnClickListener }
                thread {
                    try {
                        val r = postJson(host, "/api/login/code/request",
                            JSONObject().put("email", emailField.text.toString().trim()))
                        runOnUiThread {
                            setStatus(if (r.optString("delivery") == "email")
                                "Code email ma moklyo chhe 📧"
                            else "Code laptop par chhe bhai 💻 R bar ma \"login code\" lakhi ne joi le.")
                        }
                    } catch (e: Exception) {
                        runOnUiThread { setStatus("Na thayu bhai 😅 ${e.message}") }
                    }
                }
            }
        })
        root.addView(Button(this).apply {
            text = "Verify code"
            setOnClickListener {
                val host = normalizeHost(hostField.text.toString())
                if (host == null) { setStatus("Laptop address barabar lakho bhai 😅"); return@setOnClickListener }
                thread {
                    try {
                        val pending = postJson(host, "/api/login/code/verify",
                            baseBody().put("code", codeField.text.toString().trim()))
                        runOnUiThread { begin(host, pending) }
                    } catch (e: Exception) {
                        runOnUiThread { setStatus("Na thayu bhai 😅 ${e.message}") }
                    }
                }
            }
        })
        status = TextView(this).apply { textSize = 15f }
        root.addView(status)
        root.addView(Button(this).apply {
            text = "Update check (v${Updater.currentVersion(this@MainActivity)})"
            setOnClickListener { Updater.checkAndPrompt(this@MainActivity, manual = true) }
        })
        setContentView(ScrollView(this).apply { addView(root) })
    }

    private fun setStatus(text: String) { if (::status.isInitialized) status.text = text }

    private fun normalizeHost(raw: String): String? {
        var host = raw.trim().removePrefix("http://").removePrefix("https://").trimEnd('/')
        if (host.isBlank()) return null
        if (!host.contains(":")) host += ":8765"
        return host
    }

    // ---------- approval polling ----------
    private fun pollApproval(host: String, requestId: String, claimSecret: String) {
        repeat(200) {
            Thread.sleep(3000)
            try {
                val s = getJson(host, "/api/login/status?request_id=$requestId", claimSecret)
                when (s.optString("status")) {
                    "approved" -> {
                        val token = s.optString("token")
                        if (token.isNotBlank()) {
                            saveToken(token)
                            runOnUiThread { showRemote(host, token) }
                            return
                        }
                    }
                    "rejected" -> { runOnUiThread { setStatus("Laptop par reject thayu 😅 Farethi try karje.") }; return }
                    "expired" -> { runOnUiThread { setStatus("Request expire thai gayi 😅 Farethi login karje.") }; return }
                }
            } catch (_: Exception) { /* laptop may be briefly unreachable; keep polling */ }
        }
        runOnUiThread { setStatus("Bahuj var lagi 😅 Farethi login karje.") }
    }

    // ---------- remote UI ----------
    private fun showRemote(host: String, token: String) {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
        }
        bar.addView(TextView(this).apply { text = "  R Control 💧  $host"; textSize = 13f },
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        bar.addView(Button(this).apply {
            text = "Phone"
            setOnClickListener {
                startActivity(android.content.Intent(
                    this@MainActivity,
                    com.rcontrol.android.remote.RemoteActivity::class.java))
            }
        })
        bar.addView(Button(this).apply {
            text = "Clean"
            setOnClickListener {
                val r = FileCleaner.cleanWithConsent(this@MainActivity, 4712)
                android.widget.Toast.makeText(this@MainActivity,
                    "Installer file delete: ${r.optJSONArray("deleted")} " +
                    "(${r.optLong("freed_bytes") / 1024} KB free)" +
                    if (r.optBoolean("needs_consent")) " — Allow dabav bhai" else "",
                    android.widget.Toast.LENGTH_LONG).show()
            }
        })
        bar.addView(Button(this).apply {
            text = "Update"
            setOnClickListener { Updater.checkAndPrompt(this@MainActivity, manual = true) }
        })
        bar.addView(Button(this).apply {
            text = "Logout"
            setOnClickListener {
                prefs.edit().remove("token_enc").apply()
                webView?.destroy(); webView = null
                showLogin()
            }
        })
        root.addView(bar)
        val wv = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = WebViewClient()
            webChromeClient = WebChromeClient()
            loadUrl("http://$host/?pin=${java.net.URLEncoder.encode(token, "UTF-8")}")
        }
        webView = wv
        root.addView(wv, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))
        setContentView(root)
    }

    override fun onBackPressed() {
        val wv = webView
        if (wv != null && wv.canGoBack()) wv.goBack() else super.onBackPressed()
    }

    // ---------- HTTP (stdlib only) ----------
    private fun postJson(host: String, path: String, body: JSONObject): JSONObject {
        val conn = (URL("http://$host$path").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; connectTimeout = 8000; readTimeout = 15000
            doOutput = true; setRequestProperty("Content-Type", "application/json")
        }
        conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
        return readJson(conn)
    }

    private fun getJson(host: String, path: String, claimSecret: String): JSONObject {
        val conn = (URL("http://$host$path").openConnection() as HttpURLConnection).apply {
            connectTimeout = 8000; readTimeout = 15000
            setRequestProperty("X-Claim-Secret", claimSecret)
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

    // ---------- token storage: Android Keystore AES-GCM ----------
    private fun keystoreKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey("rcontrol_token", null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder("rcontrol_token",
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .build())
        return gen.generateKey()
    }

    private fun saveToken(token: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, keystoreKey())
        val packed = cipher.iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        prefs.edit().putString("token_enc",
            Base64.encodeToString(packed, Base64.NO_WRAP)).apply()
    }

    private fun loadToken(): String {
        val stored = prefs.getString("token_enc", "") ?: ""
        if (stored.isBlank()) return ""
        return try {
            val packed = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, keystoreKey(),
                GCMParameterSpec(128, packed.copyOfRange(0, 12)))
            String(cipher.doFinal(packed.copyOfRange(12, packed.size)), Charsets.UTF_8)
        } catch (_: Exception) { "" }
    }
}
