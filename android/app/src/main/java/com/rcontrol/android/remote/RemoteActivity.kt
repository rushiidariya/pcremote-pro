package com.rcontrol.android.remote

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView

/**
 * Phone-control setup screen on the phone itself.
 * Everything default OFF; user turns on each capability, grants Android
 * permissions, taps Start. Kill switch stops the agent instantly.
 */
class RemoteActivity : Activity() {

    private lateinit var status: TextView
    private val switches = mutableMapOf<String, Switch>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (20 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad)
        }
        root.addView(TextView(this).apply { text = "Phone control 📱💧"; textSize = 24f })
        root.addView(TextView(this).apply {
            text = "Laptop thi aa phone control karva mate. Badhu default OFF chhe bhai. " +
                "Je capability on karish + laptop par pan on hashe + permission aapish, " +
                "ej chalshe. Agent chalu hashe tya sudhi upar notification dekhase — " +
                "chhupai ne kai nahi thay."
            textSize = 14f
        })

        val labels = mapOf(
            "screen" to "Screen jovu (laptop par live screen)",
            "input" to "Tap / swipe / type (Accessibility joie)",
            "notifications" to "Notifications jova / reply (Notification access joie)",
            "files" to "Files mokalva / leva",
            "clipboard" to "Clipboard",
            "device" to "Device info / find ring / lock")
        for (cap in RemotePrefs.CAPABILITIES) {
            val sw = Switch(this).apply {
                text = labels[cap]; textSize = 15f
                isChecked = RemotePrefs.toggle(this@RemoteActivity, cap)
                setOnCheckedChangeListener { _, on ->
                    RemotePrefs.setToggle(this@RemoteActivity, cap, on); refresh()
                }
            }
            switches[cap] = sw; root.addView(sw)
        }

        root.addView(Button(this).apply {
            text = "1. Accessibility permission aap (tap/swipe mate)"
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
            }
        })
        root.addView(Button(this).apply {
            text = "2. Notification access aap"
            setOnClickListener {
                startActivity(Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS"))
            }
        })
        root.addView(Button(this).apply {
            text = "3. Screen permission aap (darek vakhte Allow karvu padse)"
            setOnClickListener {
                val mpm = getSystemService(MediaProjectionManager::class.java)
                @Suppress("DEPRECATION")
                startActivityForResult(mpm.createScreenCaptureIntent(), 9001)
            }
        })
        root.addView(Button(this).apply {
            text = "Battery: R Control ne unrestricted kar (agent bandh na thay)"
            setOnClickListener {
                try {
                    startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:$packageName")))
                } catch (_: Exception) {
                    startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                }
            }
        })

        root.addView(Button(this).apply {
            text = "▶ Agent START kar"
            setOnClickListener {
                if (RemotePrefs.loadToken(this@RemoteActivity).isBlank()) {
                    status.text = "Pehla email login + laptop approval kar bhai 😅 Pachhi ahi aav."
                    return@setOnClickListener
                }
                if (Build.VERSION.SDK_INT >= 33) {
                    requestPermissions(arrayOf("android.permission.POST_NOTIFICATIONS"), 9002)
                }
                AgentService.start(this@RemoteActivity); refresh()
            }
        })
        root.addView(Button(this).apply {
            text = "🛑 KILL SWITCH — agent bandh, badhu off"
            setOnClickListener {
                AgentService.stop(this@RemoteActivity)
                RemotePrefs.CAPABILITIES.forEach {
                    RemotePrefs.setToggle(this@RemoteActivity, it, false)
                    switches[it]?.isChecked = false
                }
                refresh()
            }
        })
        status = TextView(this).apply { textSize = 15f }
        root.addView(status)
        setContentView(ScrollView(this).apply { addView(root) })
        refresh()
    }

    override fun onResume() { super.onResume(); if (::status.isInitialized) refresh() }

    @Deprecated("startActivityForResult for MediaProjection consent")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == 9001) {
            if (resultCode == RESULT_OK && data != null) {
                AgentService.projectionResultCode = resultCode
                AgentService.projectionData = data
                status.text = "Screen permission mali gayi 👍🏻 Have laptop par " +
                    "\"phone screen on\" + phone open kar."
            } else {
                status.text = "Screen permission na aapi bhai 😅 Screen nahi dekhay."
            }
        }
    }

    private fun refresh() {
        status.text = buildString {
            append(if (AgentService.running) "Agent ON chhe 🟢\n" else "Agent OFF chhe ⚪\n")
            append("Accessibility: ")
            append(if (RControlAccessibilityService.isEnabled()) "ON 🟢\n" else "OFF — button 1 thi on kar\n")
            append("Notification access: ")
            append(if (RControlNotificationListener.isEnabled()) "ON 🟢\n" else "OFF — button 2 thi on kar\n")
            append("Screen consent: ")
            append(if (AgentService.projectionData != null) "aapelu chhe 🟢" else "nathi — button 3")
        }
    }
}
