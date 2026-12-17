plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.genarocds.simplymusic"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.genarocds.simplymusic"
        minSdk = 24
        targetSdk = 36
        versionCode = 1
        versionName = "0.6.0"
        ndk {
            // Teléfonos actuales (arm64) y el emulador (x86_64)
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    // Firma estable para poder actualizar la app sin desinstalarla (ver docs/APP.md)
    val keystore = System.getenv("SIMPLY_MUSIC_KEYSTORE")
    if (keystore != null) {
        signingConfigs {
            create("stable") {
                storeFile = file(keystore)
                storePassword = System.getenv("SIMPLY_MUSIC_KEYSTORE_PASSWORD")
                keyAlias = "simplymusic"
                keyPassword = System.getenv("SIMPLY_MUSIC_KEYSTORE_PASSWORD")
            }
        }
    }
    buildTypes {
        getByName("debug") {
            if (keystore != null) signingConfig = signingConfigs.getByName("stable")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin {
    jvmToolchain(17)
}

// El motor es el mismo paquete Python del repositorio: se copia al compilar, no se duplica en git.
val copyEngine by tasks.registering(Sync::class) {
    from(rootDir.resolve("../simply_music")) {
        exclude("__pycache__")
    }
    into(layout.buildDirectory.dir("engine/simply_music"))
}
tasks.named("preBuild") { dependsOn(copyEngine) }
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }.configureEach {
    dependsOn(copyEngine)
}

chaquopy {
    defaultConfig {
        version = "3.13"
        pip {
            install("mutagen>=1.47,<2")
            install("requests>=2.31,<3")
            install("PyYAML==6.0.3")
            install("pillow==11.0.0")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir("build/engine")
        }
    }
}
