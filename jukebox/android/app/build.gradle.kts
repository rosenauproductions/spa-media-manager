plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.rosenau.jukebox"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.rosenau.jukebox"
        minSdk = 22          // Fire OS 5 (first Fire TV Stick) and newer
        targetSdk = 34
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "0.1." + (System.getenv("GITHUB_RUN_NUMBER") ?: "0")
    }

    signingConfigs {
        // One fixed key so a new APK installs over the old one. Only for this sideloaded hobby app.
        create("sideload") {
            storeFile = file("../jukebox-sideload.keystore")
            storePassword = "jukebox"
            keyAlias = "jukebox"
            keyPassword = "jukebox"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("sideload")
        }
        debug {
            signingConfig = signingConfigs.getByName("sideload")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
