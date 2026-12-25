package com.rcontrol.android

/**
 * Pure update-decision logic (no Android imports, so it can be unit-checked
 * on a plain JVM: see android/tools/UpdateLogicCheck.kt).
 *
 * Version convention (one R Control version everywhere, like Windows/iPhone):
 *  - GitHub release tag:            vX.Y.Z          (e.g. v3.6.15)
 *  - Android versionName:           X.Y.Z           (same numbers)
 *  - Android versionCode:           X*10000+Y*100+Z (e.g. 30615, monotonic
 *                                                    while Y,Z < 100)
 *  - Release APK asset name:        R-Control-Android-vX.Y.Z.apk
 * The asset-name version is what gets compared with the installed
 * versionName; the tag alone never triggers an update, so a Windows/iOS-only
 * release (no APK asset) is handled gracefully and an already-updated phone
 * is never offered the same version again.
 */
object UpdateLogic {

    const val REPO = "rushiidariya/pcremote-pro"
    const val LATEST_RELEASE_API =
        "https://api.github.com/repos/rushiidariya/pcremote-pro/releases/latest"
    const val PACKAGE_NAME = "com.rcontrol.android"

    /** Hard cap so a bad/huge asset can never fill the phone. */
    const val MAX_APK_BYTES: Long = 100L * 1024 * 1024

    data class Asset(
        val name: String,
        val downloadUrl: String,
        val size: Long,
        /** GitHub asset digest, e.g. "sha256:<hex>", or null if absent. */
        val digest: String?
    )

    data class UpdateOffer(
        val version: String,
        val asset: Asset
    )

    private val ASSET_NAME = Regex("""^R-Control-Android-v(\d+\.\d+\.\d+)\.apk$""")

    /** "v3.6.15" / "3.6.15" -> [3,6,15]; anything else -> null. */
    fun parseVersion(raw: String?): List<Int>? {
        val s = raw?.trim()?.removePrefix("v")?.removePrefix("V") ?: return null
        if (!Regex("""^\d+(\.\d+){1,3}$""").matches(s)) return null
        return s.split(".").map { it.toIntOrNull() ?: return null }
    }

    fun isNewer(candidate: String, current: String): Boolean {
        val a = parseVersion(candidate) ?: return false
        val b = parseVersion(current) ?: return false
        val n = maxOf(a.size, b.size)
        for (i in 0 until n) {
            val x = a.getOrElse(i) { 0 }
            val y = b.getOrElse(i) { 0 }
            if (x != y) return x > y
        }
        return false
    }

    /** Version encoded in a release asset name, or null if not our APK. */
    fun assetVersion(assetName: String): String? =
        ASSET_NAME.matchEntire(assetName)?.groupValues?.get(1)

    /**
     * Only ever download from this repo's own GitHub release URLs, over
     * HTTPS, and only the exact versioned APK asset name. Anything else
     * (other repo, other host, http, generic/renamed file) is rejected.
     */
    fun isAllowedDownloadUrl(url: String, assetName: String): Boolean {
        if (assetVersion(assetName) == null) return false
        val prefix = "https://github.com/$REPO/releases/download/"
        if (!url.startsWith(prefix)) return false
        val rest = url.removePrefix(prefix)
        // <tag>/<asset-name> exactly: one tag segment, no query/fragment.
        val parts = rest.split("/")
        if (parts.size != 2) return false
        if (parts[0].isBlank() || parts[0].contains("?") || parts[0].contains("#")) return false
        return parts[1] == assetName
    }

    /**
     * Redirect targets GitHub itself uses for release downloads. The first
     * URL is allowlisted above; each redirect hop must stay HTTPS on one of
     * these hosts, otherwise the download aborts.
     */
    fun isAllowedRedirectUrl(url: String): Boolean {
        if (!url.startsWith("https://")) return false
        val host = url.removePrefix("https://").substringBefore("/").substringBefore(":")
        return host == "github.com" ||
            host == "objects.githubusercontent.com" ||
            host == "release-assets.githubusercontent.com"
    }

    /**
     * Pick the update to offer, or null when there is nothing to install:
     * no APK asset (Windows/iOS-only release), asset not newer than the
     * installed version, bad URL, or implausible size. If several versioned
     * APKs are attached, the newest valid one wins.
     */
    fun selectUpdate(assets: List<Asset>, currentVersion: String): UpdateOffer? {
        var best: UpdateOffer? = null
        for (asset in assets) {
            val version = assetVersion(asset.name) ?: continue
            if (!isNewer(version, currentVersion)) continue
            if (!isAllowedDownloadUrl(asset.downloadUrl, asset.name)) continue
            if (asset.size <= 0 || asset.size > MAX_APK_BYTES) continue
            if (best == null || isNewer(version, best.version)) {
                best = UpdateOffer(version, asset)
            }
        }
        return best
    }

    /**
     * Expected SHA-256 hex from a GitHub digest field, or null when GitHub
     * sent no digest. A present-but-unrecognised digest returns "" so the
     * caller fails closed instead of silently skipping verification.
     */
    fun expectedSha256(digest: String?): String? {
        if (digest.isNullOrBlank()) return null
        val m = Regex("""^sha256:([0-9a-fA-F]{64})$""").matchEntire(digest.trim())
        return m?.groupValues?.get(1)?.lowercase() ?: ""
    }
}
