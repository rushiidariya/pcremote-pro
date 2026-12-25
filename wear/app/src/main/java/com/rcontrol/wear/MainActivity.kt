package com.rcontrol.wear

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.location.LocationManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import android.util.Base64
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
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import javax.crypto.spec.GCMParameterSpec
import kotlin.concurrent.thread

/**
 * R Control for Wear OS (Galaxy Watch 4).
 *
 * Why: the Watch 4 does not pair properly with the iPhone, so the watch
 * talks to the laptop directly over Wi-Fi (same network / Tailscale IP).
 * Pairing = same email login as the phone, code flow (typing a password
 * on a watch is pain): request code -> type 6 digits -> approve on laptop.
 *
 * Features: R notifications (poll + vibrate), attendance location send,
 * device status, voice command to R (server allowlist; anything else is
 * shown on the laptop for confirmation, never run blindly), and login
 * approval ONLY if the owner enabled "watch approve" on the laptop
 * (default OFF — approval stays laptop-only).
 */
class MainActivity : Activity() {

    private val prefs by lazy { getSharedPreferences("rcontrol_wear", Context.MODE_PRIVATE) }
    private lateinit var status: TextView
    @Volatile private var lastNotifAt = 0.0
    @Volatile private var polling = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (loadToken().isNotBlank() && host().isNotBlank()) showHome() else showLogin()
    }

    // ---------- login (one-time code flow) ----------
    private fun showLogin() {
        val root = column()
        root.addView(title("R Control ⌚💧"))
        root.addView(TextView(this).apply {
            text = "Email code thi login kar bhai. Pachhi laptop par approve karvu padse."
            textSize = 13f
        })
        val hostField = field("Laptop IP:8765", host())
        val emailField = field("Email", prefs.getString("email", "") ?: "")
        val codeField = field("6-digit code")
        root.addView(hostField); root.addView(emailField)
        root.addView(Button(this).apply {
            text = "Code mokal"
            setOnClickListener {
                val h = normalizeHost(hostField.text.toString()) ?: return@setOnClickListener
                saveHostEmail(h, emailField.text.toString())
                thread {
                    try {
                        val r = postJson(h, "/api/login/code/request", null,
                            JSONObject().put("email", emailField.text.toString().trim()))
                        ui(if (r.optString("delivery") == "email") "Code email ma gayo 📧"
                           else "Code laptop par chhe 💻 R bar: login code")
                    } catch (e: Exception) { ui("Na thayu 😅 ${e.message}") }
                }
            }
        })
        root.addView(codeField)
        root.addView(Button(this).apply {
            text = "Verify + pair"
            setOnClickListener {
                val h = normalizeHost(hostField.text.toString()) ?: return@setOnClickListener
                saveHostEmail(h, emailField.text.toString())
                thread {
                    try {
                        val pending = postJson(h, "/api/login/code/verify", null, JSONObject()
                            .put("email", emailField.text.toString().trim())
                            .put("code", codeField.text.toString().trim())
                            .put("device_name", "Galaxy Watch 4")
                            .put("platform", "Wear OS"))
                        ui("Laptop par approve kar bhai 💻\npending → approve " +
                            pending.optString("request_id"))
                        pollApproval(h, pending.getString("request_id"),
                            pending.getString("claim_secret"))
                    } catch (e: Exception) { ui("Na thayu 😅 ${e.message}") }
                }
            }
        })
        status = TextView(this).apply { textSize = 13f }; root.addView(status)
        setContentView(ScrollView(this).apply { addView(root) })
    }

    private fun pollApproval(host: String, requestId: String, claimSecret: String) {
        repeat(200) {
            Thread.sleep(3000)
            try {
                val s = getJson(host, "/api/login/status?request_id=$requestId", null, claimSecret)
                when (s.optString("status")) {
                    "approved" -> {
                        val token = s.optString("token")
                        if (token.isNotBlank()) {
                            saveToken(token)
                            runOnUiThread { showHome() }
                            return
                        }
                    }
                    "rejected", "expired" -> { ui("Reject/expire thayu 😅 Farethi try kar."); return }
                }
            } catch (_: Exception) {}
        }
    }

    // ---------- home ----------
    private fun showHome() {
        val root = column()
        root.addView(title("R 💧 ${host()}"))
        root.addView(Button(this).apply {
            text = "🎤 R ne keh (voice)"
            setOnClickListener {
                val i = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL,
                        RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    putExtra(RecognizerIntent.EXTRA_PROMPT, "R ne su kehvu chhe bhai?")
                }
                try { @Suppress("DEPRECATION") startActivityForResult(i, 7001) }
                catch (_: Exception) { ui("Voice input nathi maltu bhai 😅") }
            }
        })
        root.addView(Button(this).apply {
            text = "📍 Attendance location mokal"
            setOnClickListener { sendAttendance() }
        })
        root.addView(Button(this).apply {
            text = "📱 Status (battery / laptop)"
            setOnClickListener {
                thread {
                    try {
                        val r = postJson(host(), "/api/phone/hello", loadToken(), JSONObject()
                            .put("model", Build.MODEL).put("battery", battery()))
                        ui("Watch battery ${battery()}% ⌚\nLaptop connected 👍🏻\n" +
                            "Phone toggles: ${r.optJSONObject("laptop_toggles")}")
                    } catch (e: Exception) { ui("Laptop na malyu 😅 ${e.message}") }
                }
            }
        })
        root.addView(Button(this).apply {
            text = "✅ Pending login approve"
            setOnClickListener {
                // Server refuses unless laptop enabled watch-approve (default OFF).
                thread {
                    try {
                        val r = postJson(host(), "/api/phone/watch/approve", loadToken(),
                            JSONObject().put("request_id", ""))
                        ui("Approve thayu 👍🏻 $r")
                    } catch (e: Exception) {
                        ui("Watch thi approve bandh chhe bhai 🔒 Laptop par j approve kar " +
                            "(pending → approve <id>). Chalu karvu hoy to laptop R bar: " +
                            "phone watch approve on")
                    }
                }
            }
        })
        root.addView(Button(this).apply {
            text = "Logout"
            setOnClickListener { prefs.edit().remove("token_enc").apply(); polling = false; showLogin() }
        })
        status = TextView(this).apply { textSize = 13f }; root.addView(status)
        setContentView(ScrollView(this).apply { addView(root) })
        startNotificationPoll()
    }

    /** R -> watch notifications: poll, show, vibrate. */
    private fun startNotificationPoll() {
        if (polling) return
        polling = true
        thread(name = "r-watch-notif") {
            while (polling) {
                try {
                    val r = getJson(host(),
                        "/api/phone/watch/notifications?since=$lastNotifAt", loadToken())
                    lastNotifAt = r.optDouble("now", lastNotifAt)
                    val items = r.optJSONArray("items")
                    if (items != null && items.length() > 0) {
                        val last = items.getJSONObject(items.length() - 1)
                        val text = last.optJSONObject("data")?.optString("text")
                            ?: last.optJSONObject("data")?.optString("title") ?: ""
                        vibrate()
                        ui("🔔 R: $text")
                    }
                } catch (_: Exception) {}
                Thread.sleep(15000)
            }
        }
    }

    private fun sendAttendance() {
        if (checkSelfPermission("android.permission.ACCESS_FINE_LOCATION") !=
            android.content.pm.PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf("android.permission.ACCESS_FINE_LOCATION"), 7002)
            ui("Location permission aap bhai 📍 Pachhi farethi dabav.")
            return
        }
        thread {
            try {
                val lm = getSystemService(LocationManager::class.java)
                @Suppress("MissingPermission")
                val loc = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER)
                    ?: lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER)
                val event = JSONObject().put("kind", "attendance")
                    .put("lat", loc?.latitude ?: JSONObject.NULL)
                    .put("lon", loc?.longitude ?: JSONObject.NULL)
                    .put("battery", battery())
                postJson(host(), "/api/phone/event", loadToken(), event)
                ui(if (loc != null) "Attendance location laptop par mokli didhu 📍👍🏻"
                   else "Location na malyu 😅 Pan attendance event mokli didho.")
            } catch (e: Exception) { ui("Na thayu 😅 ${e.message}") }
        }
    }

    @Deprecated("voice result")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 7001 && resultCode == RESULT_OK) {
            val said = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
                ?.firstOrNull() ?: return
            ui("🎤 \"$said\" — R ne moklu chhu…")
            thread {
                try {
                    val r = postJson(host(), "/api/phone/watch/voice", loadToken(),
                        JSONObject().put("text", said))
                    ui(r.optString("message", "Done 👍🏻"))
                } catch (e: Exception) { ui("Na thayu 😅 ${e.message}") }
            }
        }
    }

    // ---------- helpers ----------
    private fun column(): LinearLayout {
        val pad = (14 * resources.displayMetrics.density).toInt()
        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad)
        }
    }
    private fun title(t: String) = TextView(this).apply { text = t; textSize = 18f }
    private fun field(hint: String, value: String = "") = EditText(this).apply {
        this.hint = hint; setText(value); textSize = 14f
    }
    private fun ui(msg: String) = runOnUiThread { if (::status.isInitialized) status.text = msg }
    private fun host() = prefs.getString("host", "") ?: ""
    private fun battery(): Int =
        getSystemService(BatteryManager::class.java)
            ?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
    private fun vibrate() {
        val v = getSystemService(Vibrator::class.java) ?: return
        if (Build.VERSION.SDK_INT >= 26)
            v.vibrate(VibrationEffect.createOneShot(250, VibrationEffect.DEFAULT_AMPLITUDE))
        else @Suppress("DEPRECATION") v.vibrate(250)
    }
    private fun normalizeHost(raw: String): String? {
        var h = raw.trim().removePrefix("http://").removePrefix("https://").trimEnd('/')
        if (h.isBlank()) return null
        if (!h.contains(":")) h += ":8765"
        return h
    }
    private fun saveHostEmail(h: String, email: String) =
        prefs.edit().putString("host", h).putString("email", email.trim()).apply()

    private fun conn(host: String, path: String, token: String?, method: String,
                     claimSecret: String? = null): HttpURLConnection {
        var url = "http://$host$path"
        if (!token.isNullOrBlank())
            url += (if (path.contains("?")) "&" else "?") +
                "pin=" + java.net.URLEncoder.encode(token, "UTF-8")
        return (URL(url).openConnection() as HttpURLConnection).apply {
            requestMethod = method; connectTimeout = 8000; readTimeout = 20000
            if (claimSecret != null) setRequestProperty("X-Claim-Secret", claimSecret)
        }
    }
    private fun postJson(host: String, path: String, token: String?, body: JSONObject): JSONObject {
        val c = conn(host, path, token, "POST").apply {
            doOutput = true; setRequestProperty("Content-Type", "application/json")
        }
        c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
        return readJson(c)
    }
    private fun getJson(host: String, path: String, token: String?,
                        claimSecret: String? = null): JSONObject =
        readJson(conn(host, path, token, "GET", claimSecret))
    private fun readJson(c: HttpURLConnection): JSONObject {
        val code = c.responseCode
        val stream = if (code in 200..299) c.inputStream else c.errorStream
        val text = stream?.bufferedReader()?.readText() ?: "{}"
        val json = try { JSONObject(text) } catch (_: Exception) { JSONObject() }
        if (code !in 200..299) throw Exception(json.optString("detail", "HTTP $code"))
        return json
    }

    // Token encrypted with Android Keystore, same as the phone app.
    private fun keystoreKey(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey("rcontrol_wear_token", null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(KeyGenParameterSpec.Builder("rcontrol_wear_token",
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return gen.generateKey()
    }
    private fun saveToken(token: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, keystoreKey())
        val packed = cipher.iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        prefs.edit().putString("token_enc", Base64.encodeToString(packed, Base64.NO_WRAP)).apply()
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
