import java.util.Properties
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("rust")
}

val tauriProperties = Properties().apply {
    val propFile = file("tauri.properties")
    if (propFile.exists()) {
        propFile.inputStream().use { load(it) }
    }
}

// One tracked project serves both app identities. The Tauri CLI writes the identity being built
// (tauri.conf.json, or tauri.qa.conf.json merged over it) into the assets before Gradle runs; the
// package, application id, app name and Kotlin sources follow it. Anything else is refused, so a
// build can never come out under an identity this project doesn't know.
val knownIdentities = mapOf("app.gravitre.mobile" to "Gravitre", "app.gravitre.mobile.qa" to "Gravitre QA")
// Read through Gradle's file provider so the configuration cache is invalidated when the identity changes.
val tauriConf = layout.projectDirectory.file("src/main/assets/tauri.conf.json")
val tauriIdentity: String = run {
    require(tauriConf.asFile.exists()) { "Build through the Tauri CLI (tauri android build/dev): src/main/assets/tauri.conf.json is missing" }
    val text = providers.fileContents(tauriConf).asText.get()
    Regex("\"identifier\"\\s*:\\s*\"([^\"]+)\"").find(text)?.groupValues?.get(1)
        ?: error("no identifier in src/main/assets/tauri.conf.json")
}
require(tauriIdentity in knownIdentities) { "unknown app identity $tauriIdentity" }
val isQa = tauriIdentity == "app.gravitre.mobile.qa"

android {
    compileSdk = 37
    namespace = tauriIdentity
    defaultConfig {
        manifestPlaceholders["usesCleartextTraffic"] = "false"
        applicationId = tauriIdentity
        resValue("string", "app_name", knownIdentities.getValue(tauriIdentity))
        resValue("string", "main_activity_title", knownIdentities.getValue(tauriIdentity))
        minSdk = 26
        targetSdk = 37
        versionCode = tauriProperties.getProperty("tauri.android.versionCode", "1").toInt()
        versionName = tauriProperties.getProperty("tauri.android.versionName", "1.0")
    }
    buildTypes {
        getByName("debug") {
            manifestPlaceholders["usesCleartextTraffic"] = "true"
            isDebuggable = true
            isJniDebuggable = true
            isMinifyEnabled = false
            packaging {
                jniLibs.keepDebugSymbols.add("*/arm64-v8a/*.so")
                jniLibs.keepDebugSymbols.add("*/armeabi-v7a/*.so")
                jniLibs.keepDebugSymbols.add("*/x86/*.so")
                jniLibs.keepDebugSymbols.add("*/x86_64/*.so")
            }
        }
        getByName("release") {
            optimization {
               enable = true
            }
            proguardFiles(
                *fileTree(".") {
                  include("**/*.pro")
                  exclude("build/**")
                }.files.toTypedArray()
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    buildFeatures {
        buildConfig = true
        resValues = true
    }
}

// Each identity compiles only its own activity and the Kotlin the build generates for it.
val activeKotlinDir = "src/main/java/" + tauriIdentity.replace('.', '/')
tasks.withType<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>().configureEach {
    // Tauri's Rust build writes these for the identity being built. A Rust build cache shared with
    // the other identity can skip that step; say how to fix it instead of failing on missing classes.
    val generatedActivity = file("$activeKotlinDir/generated/TauriActivity.kt")
    val identity = tauriIdentity
    doFirst {
        if (!generatedActivity.exists()) {
            throw GradleException(
                "Tauri's generated Kotlin for $identity is missing (the Rust build was cached for the other identity). " +
                "Run `cargo clean -p tauri -p wry --target <rust target>` in src-tauri, then build again."
            )
        }
    }
    if (isQa) {
        exclude("app/gravitre/mobile/*.kt", "app/gravitre/mobile/generated/**")
    } else {
        exclude("app/gravitre/mobile/qa/**")
    }
}

kotlin {
    compilerOptions {
        jvmTarget = JvmTarget.JVM_1_8
    }
}

rust {
    rootDirRel = "../../../"
}

dependencies {
    implementation("androidx.webkit:webkit:1.14.0")
    implementation("androidx.appcompat:appcompat:1.7.1")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("com.google.android.material:material:1.12.0")
    implementation("androidx.lifecycle:lifecycle-process:2.10.0")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.1.4")
    androidTestImplementation("androidx.test.espresso:espresso-core:3.5.0")
}

apply(from = file("tauri.build.gradle.kts"))
