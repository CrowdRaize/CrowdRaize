import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// Push needs the files of the Firebase project, which are not in the repository (README.md). Without them the app
// builds and runs with push switched off.
if (file("google-services.json").exists() || file("src/dev/google-services.json").exists() || file("src/prod/google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
}

// The store key, kept outside the repository (README.md).
val storeKey = Properties().apply {
    val keyFile = rootProject.file("key.properties")
    if (keyFile.exists()) keyFile.inputStream().use { load(it) }
}

android {
    namespace = "com.crowdraise.app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.crowdraise.app"
        minSdk = maxOf(24, flutter.minSdkVersion)
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        // The host whose https links open in this app (WEB_URL). Its assetlinks.json must name this app: see deploy/.
        manifestPlaceholders["webHost"] = System.getenv("MOBILE_WEB_HOST") ?: "crowdraise.invalid"
    }

    flavorDimensions += "stage"
    productFlavors {
        create("dev") {
            dimension = "stage"
            applicationIdSuffix = ".dev"
            manifestPlaceholders["appName"] = "CrowdRaise Dev"
        }
        create("prod") {
            dimension = "stage"
            manifestPlaceholders["appName"] = "CrowdRaise"
        }
    }

    signingConfigs {
        if (storeKey.isNotEmpty()) {
            create("release") {
                storeFile = rootProject.file(storeKey.getProperty("storeFile"))
                storePassword = storeKey.getProperty("storePassword")
                keyAlias = storeKey.getProperty("keyAlias")
                keyPassword = storeKey.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            // The debug key only lets a release build run on a test phone; the store doesn't accept it.
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
