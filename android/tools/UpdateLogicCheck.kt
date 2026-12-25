package com.rcontrol.android

/**
 * Plain-JVM checks for UpdateLogic (no JUnit/Android needed):
 *   kotlinc app/src/main/java/com/rcontrol/android/UpdateLogic.kt \
 *           tools/UpdateLogicCheck.kt -include-runtime -d /tmp/check.jar
 *   java -jar /tmp/check.jar
 * Exits non-zero on the first failed check.
 */
private var passed = 0

private fun check(name: String, cond: Boolean) {
    if (!cond) throw AssertionError("FAILED: $name")
    passed++
    println("ok - $name")
}

private fun asset(
    name: String,
    url: String = "https://github.com/rushiidariya/pcremote-pro/releases/download/v3.6.15/$name",
    size: Long = 2_300_000,
    digest: String? = "sha256:" + "a".repeat(64)
) = UpdateLogic.Asset(name, url, size, digest)

fun main() {
    // Version parsing / comparison
    check("parse v3.6.15", UpdateLogic.parseVersion("v3.6.15") == listOf(3, 6, 15))
    check("parse junk", UpdateLogic.parseVersion("latest") == null)
    check("3.6.15 > 3.6.14", UpdateLogic.isNewer("3.6.15", "3.6.14"))
    check("same not newer", !UpdateLogic.isNewer("3.6.14", "3.6.14"))
    check("older not newer", !UpdateLogic.isNewer("3.6.13", "3.6.14"))
    check("3.7.0 > 3.6.99", UpdateLogic.isNewer("3.7.0", "3.6.99"))
    check("junk candidate", !UpdateLogic.isNewer("vNext", "3.6.14"))

    // Asset naming convention
    check("asset version", UpdateLogic.assetVersion("R-Control-Android-v3.6.15.apk") == "3.6.15")
    check("generic apk rejected", UpdateLogic.assetVersion("R-Control-Android.apk") == null)
    check("windows exe rejected", UpdateLogic.assetVersion("R-Control-Setup.exe") == null)
    check("debug apk rejected", UpdateLogic.assetVersion("app-debug.apk") == null)

    // URL allowlist
    check(
        "own release url ok",
        UpdateLogic.isAllowedDownloadUrl(
            "https://github.com/rushiidariya/pcremote-pro/releases/download/v3.6.15/R-Control-Android-v3.6.15.apk",
            "R-Control-Android-v3.6.15.apk"
        )
    )
    check(
        "other repo rejected",
        !UpdateLogic.isAllowedDownloadUrl(
            "https://github.com/evil/pcremote-pro/releases/download/v9.9.9/R-Control-Android-v9.9.9.apk",
            "R-Control-Android-v9.9.9.apk"
        )
    )
    check(
        "http rejected",
        !UpdateLogic.isAllowedDownloadUrl(
            "http://github.com/rushiidariya/pcremote-pro/releases/download/v3.6.15/R-Control-Android-v3.6.15.apk",
            "R-Control-Android-v3.6.15.apk"
        )
    )
    check(
        "name mismatch rejected",
        !UpdateLogic.isAllowedDownloadUrl(
            "https://github.com/rushiidariya/pcremote-pro/releases/download/v3.6.15/R-Control-Android-v3.6.16.apk",
            "R-Control-Android-v3.6.15.apk"
        )
    )
    check(
        "extra path rejected",
        !UpdateLogic.isAllowedDownloadUrl(
            "https://github.com/rushiidariya/pcremote-pro/releases/download/v3.6.15/x/R-Control-Android-v3.6.15.apk",
            "R-Control-Android-v3.6.15.apk"
        )
    )
    check(
        "redirect github host ok",
        UpdateLogic.isAllowedRedirectUrl("https://release-assets.githubusercontent.com/abc?sig=1")
    )
    check(
        "redirect evil host rejected",
        !UpdateLogic.isAllowedRedirectUrl("https://evil.example.com/R-Control-Android-v3.6.15.apk")
    )
    check(
        "redirect http rejected",
        !UpdateLogic.isAllowedRedirectUrl("http://objects.githubusercontent.com/abc")
    )

    // Selection: graceful no-APK release (today's Windows-only releases)
    check(
        "windows-only release -> no offer",
        UpdateLogic.selectUpdate(listOf(asset("R-Control-Setup.exe")), "3.6.14") == null
    )
    check("no assets -> no offer", UpdateLogic.selectUpdate(emptyList(), "3.6.14") == null)
    check(
        "same version -> no offer",
        UpdateLogic.selectUpdate(listOf(asset("R-Control-Android-v3.6.14.apk")), "3.6.14") == null
    )
    check(
        "newer apk offered",
        UpdateLogic.selectUpdate(
            listOf(asset("R-Control-Setup.exe"), asset("R-Control-Android-v3.6.15.apk")),
            "3.6.14"
        )?.version == "3.6.15"
    )
    check(
        "newest of several wins",
        UpdateLogic.selectUpdate(
            listOf(asset("R-Control-Android-v3.6.15.apk"), asset("R-Control-Android-v3.7.0.apk")),
            "3.6.14"
        )?.version == "3.7.0"
    )
    check(
        "oversized asset rejected",
        UpdateLogic.selectUpdate(
            listOf(asset("R-Control-Android-v3.6.15.apk", size = UpdateLogic.MAX_APK_BYTES + 1)),
            "3.6.14"
        ) == null
    )
    check(
        "zero-size asset rejected",
        UpdateLogic.selectUpdate(
            listOf(asset("R-Control-Android-v3.6.15.apk", size = 0)), "3.6.14"
        ) == null
    )
    check(
        "evil-url asset rejected",
        UpdateLogic.selectUpdate(
            listOf(
                asset(
                    "R-Control-Android-v9.9.9.apk",
                    url = "https://evil.example.com/R-Control-Android-v9.9.9.apk"
                )
            ),
            "3.6.14"
        ) == null
    )

    // Digest handling
    check("no digest -> null", UpdateLogic.expectedSha256(null) == null)
    check(
        "sha256 digest parsed",
        UpdateLogic.expectedSha256("sha256:" + "AB".repeat(32)) == "ab".repeat(32)
    )
    check("malformed digest -> fail closed", UpdateLogic.expectedSha256("md5:abc") == "")

    println("ALL $passed CHECKS PASSED")
}
