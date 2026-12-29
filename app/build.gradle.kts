plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "cl.den.descargadorhifi"
    compileSdk = 35

    defaultConfig {
        applicationId = "cl.den.descargadorhifi2"
        minSdk = 26
        targetSdk = 35
        versionCode = 2
        versionName = "1.0.1"

        ndk {
            abiFilters += "arm64-v8a"
        }
    }

    // La misma llave en los dos computadores (la de depuración del PC donde nació la app, SHA-256 22:63:04:BB:…:67:87),
    // para que la APK compilada en cualquiera se instale encima sin desinstalar
    signingConfigs {
        getByName("debug") {
            storeFile = rootProject.file("firma/debug.keystore")
            storePassword = "android"; keyAlias = "androiddebugkey"; keyPassword = "android"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    packaging { jniLibs { useLegacyPackaging = true } }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip {
            // ---- Wheels locales (carpeta libs/) ----
            // Wheel local de pydantic-core cp312 / Android arm64, parcheado para enlazar libpython3.12.so de Chaquopy
            install("libs/pydantic_core-2.46.5-1-cp312-cp312-android_24_arm64_v8a.whl")
            // pydantic 2.13.5 es la única versión que exige exactamente pydantic-core 2.46.5
            install("pydantic==2.13.5")

            // pycryptodome 3.24.1 (namespace Crypto) compilado para Android con build-wheel.py de Chaquopy; lo usa pywidevine
            install("libs/pycryptodome-3.24.1-0-cp312-cp312-android_24_arm64_v8a.whl")

            // Cryptodome (pycryptodomex) NO aparece en la resolución de gamdl 5.0 + pywidevine 1.9.0.
            // Descomenta solo si al ejecutar aparece "No module named Cryptodome":
            // install("libs/pycryptodomex-3.21.0-cp312-cp312-android_24_arm64_v8a.whl")

            // ---- Restricciones de versión compartidas ----
            // tidaler exige rich<15 y typer<0.21. Se fijan aquí para que pip falle al resolver si alguna
            // dependencia pide algo incompatible.
            install("rich<15")
            install("typer<0.21")

            // ---- Paquetes de la app ----
            install("tidaler==0.1.8")
            // qobuz-cli 0.0.2 no fija versiones, por eso es la única que convive con tidaler.
            install("qobuz-cli==0.0.2")
            // Apple Music: gamdl 2.4.2 va copiado en app/src/main/python/gamdl (con regex de token/bundle actualizadas).
            // Aquí solo sus dependencias, sin instalar el paquete gamdl desde PyPI.
            install("click")
            install("colorama")
            install("inquirerpy")
            install("m3u8")
            install("mutagen")
            install("pillow")
            install("pywidevine")
            install("yt-dlp")
        }
    }
}
