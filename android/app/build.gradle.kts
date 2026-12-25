plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// One R Control version everywhere (like Windows/iPhone):
//   release tag vX.Y.Z  ->  versionName X.Y.Z, versionCode X*10000+Y*100+Z,
//   APK asset R-Control-Android-vX.Y.Z.apk
// CI passes -PversionName / -PversionCode from the release tag; the defaults
// below are the current release for local/manual builds. Bump the defaults
// when a release is cut without CI.
val appVersionName: String = (project.findProperty("versionName") as String?) ?: "3.6.14"
val appVersionCode: Int = (project.findProperty("versionCode") as String?)?.toIntOrNull()
    ?: run {
        val p = appVersionName.split(".").map { it.toIntOrNull() ?: 0 }
        (p.getOrElse(0) { 0 } * 10000) + (p.getOrElse(1) { 0 } * 100) + p.getOrElse(2) { 0 }
    }

// Release signing is optional and secret-driven: CI sets these env vars from
// GitHub secrets (see docs/email-login.md "Release keystore"). Without them
// the release build stays unsigned and CI falls back to the debug APK.
// No keystore or password is ever committed to the repo.
val keystorePath: String? = System.getenv("ANDROID_KEYSTORE_PATH")
val hasReleaseKeystore: Boolean = !keystorePath.isNullOrBlank()

android {
    namespace = "com.rcontrol.android"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.rcontrol.android"
        minSdk = 26
        targetSdk = 34
        versionCode = appVersionCode
        versionName = appVersionName
    }
    signingConfigs {
        if (hasReleaseKeystore) {
            create("release") {
                storeFile = file(keystorePath!!)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: "rcontrol"
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (hasReleaseKeystore) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
