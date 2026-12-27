package com.rcontrol.android

import android.app.Activity
import android.app.AlertDialog
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Build
import android.provider.Settings
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlin.concurrent.thread

/**
 * Android auto-update, mirroring the Windows updater but with Android's
 * rules: check GitHub Releases -> prompt -> download -> verify -> hand to
 * the system installer. There is NO silent install: Android always shows
 * its own confirmation, and the user must also allow "install unknown
 * apps" for R Control once.
 *
 * Security:
 *  - Release metadata only from the hardcoded api.github.com URL for
 *    rushiidariya/pcremote-pro (see UpdateLogic.LATEST_RELEASE_API).
 *  - APK only from https://github.com/rushiidariya/pcremote-pro/releases/
 *    download/<tag>/R-Control-Android-vX.Y.Z.apk (allowlist in UpdateLogic);
 *    redirect hops must stay HTTPS on GitHub's own download hosts.
 *  - Downloaded bytes must match the asset size and, when GitHub provides
 *    it, the asset SHA-256 digest; a malformed digest fails closed.
 *  - Before install, the APK's package name must be com.rcontrol.android
 *    and its versionCode must be newer than the installed one.
 *  - Android itself enforces signature continuity: an update signed with a
 *    different key than the installed app is refused by the system.
 *
 * Install uses a PackageInstaller session instead of a FileProvider
 * ACTION_VIEW intent, so the app needs no AndroidX dependency and the APK
 * file is never exposed through a content provider.
 */
object Updater {

    sealed class Result {
        data class UpdateAvailable(val offer: UpdateLogic.UpdateOffer, val notes: String) : Result()
        data class UpToDate(val latestTag: String, val hasApk: Boolean) : Result()
        data class Failed(val message: String) : Result()
    }

    fun currentVersion(context: Context): String = try {
        context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "0.0.0"
    } catch (_: Exception) {
        "0.0.0"
    }

    private fun currentVersionCode(context: Context): Long = try {
        val info = context.packageManager.getPackageInfo(context.packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode
        else @Suppress("DEPRECATION") info.versionCode.toLong()
    } catch (_: Exception) {
        0L
    }

    /** Paired-laptop manifest first (fast, LAN), then GitHub. */
    fun check(context: Context): Result {
        checkLaptop(context)?.let { return it }
        return checkGitHub(context)
    }

    private fun checkLaptop(context: Context): Result? {
        val host = context.getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
            .getString("host", "")?.trim().orEmpty()
        if (host.isBlank()) return null
        return try {
            val conn = (URL("http://$host/api/android-update").openConnection()
                as HttpURLConnection).apply {
                connectTimeout = 4000; readTimeout = 8000
                setRequestProperty("User-Agent", "R-Control-Android/${currentVersion(context)}")
            }
            if (conn.responseCode !in 200..299) return null
            val json = JSONObject(conn.inputStream.bufferedReader().readText())
            val version = json.optString("version")
            val name = json.optString("name")
            if (!UpdateLogic.isNewer(version, currentVersion(context))) return null
            if (UpdateLogic.assetVersion(name) != version) return null
            val asset = UpdateLogic.Asset(name, "http://$host/api/android-update/apk",
                json.optLong("size", -1), json.optString("digest").ifBlank { null })
            if (asset.size <= 0 || asset.size > UpdateLogic.MAX_APK_BYTES) return null
            Result.UpdateAvailable(UpdateLogic.UpdateOffer(version, asset),
                "Paired laptop par thi update 💧")
        } catch (_: Exception) { null }
    }

    /** Blocking network check; call off the UI thread. */
    fun checkGitHub(context: Context): Result {
        val current = currentVersion(context)
        val json = try {
            val conn = (URL(UpdateLogic.LATEST_RELEASE_API).openConnection()
                as HttpURLConnection).apply {
                connectTimeout = 8000
                readTimeout = 15000
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("User-Agent", "R-Control-Android/$current")
            }
            val code = conn.responseCode
            if (code !in 200..299) return Result.Failed("GitHub HTTP $code")
            JSONObject(conn.inputStream.bufferedReader().readText())
        } catch (e: Exception) {
            return Result.Failed(e.message ?: "network error")
        }

        val tag = json.optString("tag_name")
        val assetsJson = json.optJSONArray("assets")
        val assets = mutableListOf<UpdateLogic.Asset>()
        if (assetsJson != null) {
            for (i in 0 until assetsJson.length()) {
                val a = assetsJson.optJSONObject(i) ?: continue
                assets.add(
                    UpdateLogic.Asset(
                        name = a.optString("name"),
                        downloadUrl = a.optString("browser_download_url"),
                        size = a.optLong("size", -1),
                        digest = if (a.isNull("digest")) null else a.optString("digest")
                    )
                )
            }
        }
        val hasApk = assets.any { UpdateLogic.assetVersion(it.name) != null }
        val offer = UpdateLogic.selectUpdate(assets, current)
            ?: return Result.UpToDate(tag, hasApk)
        return Result.UpdateAvailable(offer, json.optString("body").take(400))
    }

    /**
     * Check on launch (quiet unless an update exists) or manually
     * (manual = true also reports "up to date" / errors).
     */
    fun checkAndPrompt(activity: Activity, manual: Boolean) {
        thread {
            val result = check(activity)
            activity.runOnUiThread {
                if (activity.isFinishing || activity.isDestroyed) return@runOnUiThread
                when (result) {
                    is Result.UpdateAvailable -> downloadAndInstall(activity, result.offer)
                    is Result.UpToDate -> if (manual) {
                        val msg = if (result.hasApk) {
                            "Tu latest version par j chhe bhai 👍🏻 (${currentVersion(activity)})"
                        } else {
                            "Latest release (${result.latestTag}) ma Android APK nathi " +
                                "haju — e Windows/iPhone mate chhe. Tu ${currentVersion(activity)} par chhe."
                        }
                        AlertDialog.Builder(activity)
                            .setTitle("R Control update 💧")
                            .setMessage(msg)
                            .setPositiveButton("OK", null)
                            .show()
                    }
                    is Result.Failed -> if (manual) {
                        AlertDialog.Builder(activity)
                            .setTitle("R Control update 💧")
                            .setMessage("Update check na thayu bhai 😅 ${result.message}")
                            .setPositiveButton("OK", null)
                            .show()
                    }
                }
            }
        }
    }

    /** Periodic background check while app alive: every 6 hours. */
    fun startPeriodicCheck(activity: Activity) {
        thread {
            while (!activity.isFinishing && !activity.isDestroyed) {
                Thread.sleep(6 * 60 * 60 * 1000L)
                if (!activity.isFinishing && !activity.isDestroyed)
                    checkAndPrompt(activity, manual = false)
            }
        }
    }

    private fun promptUpdate(activity: Activity, result: Result.UpdateAvailable) {
        val offer = result.offer
        val sizeMb = String.format("%.1f", offer.asset.size / 1024.0 / 1024.0)
        val message = buildString {
            append("Navu version ${offer.version} aavyu chhe bhai 🎉\n")
            append("Taru version: ${currentVersion(activity)} · APK: $sizeMb MB\n")
            if (result.notes.isNotBlank()) append("\n${result.notes}\n")
            append("\nDownload pachi Android pote install confirm mangse — silent install nahi thay.")
        }
        AlertDialog.Builder(activity)
            .setTitle("R Control update 💧")
            .setMessage(message)
            .setPositiveButton("Update kar") { _, _ -> downloadAndInstall(activity, offer) }
            .setNegativeButton("Pachhi", null)
            .show()
    }

    private fun downloadAndInstall(activity: Activity, offer: UpdateLogic.UpdateOffer) {
        if (!activity.packageManager.canRequestPackageInstalls()) {
            AlertDialog.Builder(activity)
                .setTitle("R Control update 💧")
                .setMessage(
                    "Pehla Android ma R Control ne \"install unknown apps\" ni " +
                        "permission aapvi padse bhai. Settings khulu chhu — " +
                        "allow kari ne pachhi farethi Update dabavje."
                )
                .setPositiveButton("Settings khol") { _, _ ->
                    activity.startActivity(
                        Intent(
                            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:${activity.packageName}")
                        )
                    )
                }
                .setNegativeButton("Pachhi", null)
                .show()
            return
        }

        val progress = AlertDialog.Builder(activity)
            .setTitle("R Control update 💧")
            .setMessage("Download thai chhe… 0%")
            .setCancelable(false)
            .create()
        progress.show()

        thread {
            try {
                val file = downloadVerified(activity, offer) { pct ->
                    activity.runOnUiThread {
                        if (progress.isShowing) {
                            progress.setMessage("Download thai chhe… $pct%")
                        }
                    }
                }
                verifyApkIdentity(activity, file)
                activity.runOnUiThread {
                    progress.dismiss()
                    install(activity, file)
                }
            } catch (e: Exception) {
                activity.runOnUiThread {
                    progress.dismiss()
                    if (!activity.isFinishing && !activity.isDestroyed) {
                        AlertDialog.Builder(activity)
                            .setTitle("R Control update 💧")
                            .setMessage("Update na thayu bhai 😅 ${e.message}")
                            .setPositiveButton("OK", null)
                            .show()
                    }
                }
            }
        }
    }

    /** Download with manual, allowlisted redirects; verify size + SHA-256. */
    private fun downloadVerified(
        context: Context,
        offer: UpdateLogic.UpdateOffer,
        onProgress: (Int) -> Unit
    ): File {
        val asset = offer.asset
        val laptopHost = context.getSharedPreferences("rcontrol", Context.MODE_PRIVATE)
            .getString("host", "")?.trim().orEmpty()
        val laptopUrl = laptopHost.isNotBlank() &&
            asset.downloadUrl == "http://$laptopHost/api/android-update/apk"
        if (!laptopUrl && !UpdateLogic.isAllowedDownloadUrl(asset.downloadUrl, asset.name)) {
            throw Exception("Download URL allowlist ma nathi — roki didhu.")
        }
        val expectedSha = UpdateLogic.expectedSha256(asset.digest)
        if (expectedSha == "") throw Exception("GitHub digest samjayu nahi — roki didhu.")

        var url = asset.downloadUrl
        var conn: HttpURLConnection? = null
        for (hop in 0..5) {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                connectTimeout = 10000
                readTimeout = 30000
                instanceFollowRedirects = false
                setRequestProperty("User-Agent", "R-Control-Android/${currentVersion(context)}")
            }
            val code = conn.responseCode
            if (code in 301..308) {
                val location = conn.getHeaderField("Location")
                    ?: throw Exception("Redirect ma Location nathi.")
                if (!UpdateLogic.isAllowedRedirectUrl(location)) {
                    throw Exception("Redirect allowlist bahaar chhe — roki didhu.")
                }
                conn.disconnect()
                url = location
                continue
            }
            if (code !in 200..299) throw Exception("Download HTTP $code")
            break
        }
        val connection = conn ?: throw Exception("Download start na thayu.")

        val dir = File(context.cacheDir, "updates").apply { mkdirs() }
        val file = File(dir, asset.name)
        val digest = MessageDigest.getInstance("SHA-256")
        var total = 0L
        connection.inputStream.use { input ->
            file.outputStream().use { output ->
                val buffer = ByteArray(64 * 1024)
                while (true) {
                    val read = input.read(buffer)
                    if (read < 0) break
                    total += read
                    if (total > UpdateLogic.MAX_APK_BYTES) {
                        file.delete()
                        throw Exception("APK bahu moto chhe — roki didhu.")
                    }
                    digest.update(buffer, 0, read)
                    output.write(buffer, 0, read)
                    if (asset.size > 0) {
                        onProgress(((total * 100) / asset.size).toInt().coerceIn(0, 100))
                    }
                }
            }
        }
        if (total != asset.size) {
            file.delete()
            throw Exception("Size match na thayu ($total / ${asset.size}) — file kadhi nakhi.")
        }
        // APK is a zip: cheap sanity check before handing it to the installer.
        val magic = file.inputStream().use { it.readNBytesCompat(2) }
        if (magic.size < 2 || magic[0] != 'P'.code.toByte() || magic[1] != 'K'.code.toByte()) {
            file.delete()
            throw Exception("Download thayeli file APK jevi nathi — roki didhu.")
        }
        if (expectedSha != null) {
            val actual = digest.digest().joinToString("") { "%02x".format(it) }
            if (actual != expectedSha) {
                file.delete()
                throw Exception("SHA-256 match na thayu — file kadhi nakhi, install nahi thay.")
            }
        }
        return file
    }

    /** The APK must really be a newer R Control, whatever its file name says. */
    private fun verifyApkIdentity(context: Context, file: File) {
        @Suppress("DEPRECATION")
        val info = context.packageManager.getPackageArchiveInfo(file.absolutePath, 0)
            ?: throw Exception("APK vachayu nahi — roki didhu.")
        if (info.packageName != UpdateLogic.PACKAGE_NAME) {
            file.delete()
            throw Exception("Aa APK R Control nu nathi (${info.packageName}) — roki didhu.")
        }
        val code = if (Build.VERSION.SDK_INT >= 28) info.longVersionCode
        else @Suppress("DEPRECATION") info.versionCode.toLong()
        if (code <= currentVersionCode(context)) {
            file.delete()
            throw Exception("Aa version navu nathi — install nahi karu.")
        }
    }

    /** Hand the verified APK to the system installer (user confirms there). */
    private fun install(activity: Activity, file: File) {
        val installer = activity.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(
            PackageInstaller.SessionParams.MODE_FULL_INSTALL
        ).apply {
            setAppPackageName(UpdateLogic.PACKAGE_NAME)
            setSize(file.length())
        }
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            file.inputStream().use { input ->
                session.openWrite("rcontrol-update.apk", 0, file.length()).use { output ->
                    input.copyTo(output)
                    session.fsync(output)
                }
            }
            val intent = Intent(activity, UpdateInstallReceiver::class.java)
                .setAction(UpdateInstallReceiver.ACTION)
            val pending = PendingIntent.getBroadcast(
                activity, sessionId, intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
            )
            session.commit(pending.intentSender)
        }
    }

    private fun java.io.InputStream.readNBytesCompat(n: Int): ByteArray {
        val buf = ByteArray(n)
        var off = 0
        while (off < n) {
            val r = read(buf, off, n - off)
            if (r < 0) break
            off += r
        }
        return buf.copyOf(off)
    }
}

/**
 * Receives PackageInstaller session results. When Android needs the user to
 * confirm (STATUS_PENDING_USER_ACTION), launch the confirmation intent it
 * provides. Exported=false in the manifest; the PendingIntent we created is
 * what delivers the result.
 */
class UpdateInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1)
        when (status) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                val confirm = if (Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                }
                confirm?.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (confirm != null) context.startActivity(confirm)
            }
            PackageInstaller.STATUS_SUCCESS -> {
                // App restarts as the new version; nothing to do here.
            }
            else -> {
                val msg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                android.widget.Toast.makeText(
                    context,
                    "Update install na thayu 😅 ${msg ?: "status $status"}",
                    android.widget.Toast.LENGTH_LONG
                ).show()
            }
        }
    }

    companion object {
        const val ACTION = "com.rcontrol.android.UPDATE_INSTALL_RESULT"
    }
}
