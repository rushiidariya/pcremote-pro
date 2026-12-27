plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
// Same one-version convention as phone/Windows: tag vX.Y.Z -> X.Y.Z.
val appVersionName: String = (project.findProperty("versionName") as String?) ?: "3.6.14"
val appVersionCode: Int = (project.findProperty("versionCode") as String?)?.toIntOrNull()
    ?: run {
        val p = appVersionName.split(".").map { it.toIntOrNull() ?: 0 }
        (p.getOrElse(0) { 0 } * 10000) + (p.getOrElse(1) { 0 } * 100) + p.getOrElse(2) { 0 }
    }
android {
    namespace = "com.rcontrol.wear"
    compileSdk = 34
    defaultConfig {
        applicationId = "com.rcontrol.wear"
        minSdk = 30 // Galaxy Watch 4 = Wear OS 3+ (API 30+)
        targetSdk = 34
        versionCode = appVersionCode
        versionName = appVersionName
    }
    buildTypes { release { isMinifyEnabled = false } }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    // Wear OS tile (R status on Galaxy Watch 4)
    implementation("androidx.wear.tiles:tiles:1.4.0")
    implementation("androidx.wear.protolayout:protolayout:1.2.0")
}
