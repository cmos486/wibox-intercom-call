import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

dependencies {
    // QR scanning for pairing, without Google Play services (Apache-2.0).
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("androidx.core:core:1.13.1")  // the scanner calls ContextCompat but does not bring it
    // WebRTC (libwebrtc, prebuilt and maintained by Stream, Apache-2.0/BSD) and its TextureView renderer.
    implementation("io.getstream:stream-webrtc-android:1.3.10")
    implementation("io.getstream:stream-webrtc-android-ui:1.3.10")
    // The signalling WebSocket to Home Assistant.
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    testImplementation("com.google.zxing:core:3.5.3")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}

android {
    namespace = "es.cmos486.wiboxcall"
    compileSdk = 35
    defaultConfig {
        applicationId = "es.cmos486.wiboxcall"
        minSdk = 26
        targetSdk = 35
        versionCode = 16
        versionName = "0.3.5"
        // Phones only (libwebrtc is large): 64-bit ARM and older 32-bit ARM.
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
    }
    // Release builds are signed with the key in android/signing/ (never committed, see .gitignore): an update only installs over
    // the app when it is signed with the same key, so the key must be kept and backed up. Without it, release stays unsigned.
    val signing = rootProject.file("signing/signing.properties")
    if (signing.exists()) {
        val keys = Properties().apply { signing.inputStream().use { load(it) } }
        signingConfigs.create("release") {
            storeFile = rootProject.file(keys.getProperty("storeFile"))
            storePassword = keys.getProperty("storePassword")
            keyAlias = keys.getProperty("keyAlias")
            keyPassword = keys.getProperty("keyPassword")
        }
        buildTypes.getByName("release").signingConfig = signingConfigs.getByName("release")
    }
    lint { checkReleaseBuilds = false }  // the vital check downloads lint itself; the release is built offline too
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
