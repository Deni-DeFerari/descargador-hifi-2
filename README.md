# Descargador HiFi 2

App Android (Chaquopy) para descargar música en calidad original desde TIDAL y Qobuz a la biblioteca del teléfono.

Versión inicial: **1.0**, con TIDAL y Qobuz.

Apple Music (gamdl) entra en esta misma app solo si gamdl compila para Android. Si no, irá en una APK aparte. Hoy gamdl 5.0 trae código Rust y no compila para Android.

## Compilar

- JDK 17, Android SDK 35 y Python 3.12 en el PC (Chaquopy lo usa para instalar los paquetes).
- `python tools/compilar.py`, o `./gradlew :app:assembleDebug`.
- La APK se firma con `firma/debug.keystore`, que es propio de esta app.

## Estructura

- `app/src/main/python/motor.py`: motor de descarga y validación.
- `app/src/main/java/...`: interfaz y servicio en primer plano.
- `app/libs/`: wheels locales para Android (pydantic-core, pycryptodome).
- `herramientas/`: compilación de FFmpeg para Android.
- `tools/`: scripts de compilación y pruebas.

## Tokens

Los inicios de sesión de TIDAL y Qobuz se guardan solo en el teléfono. Nunca se suben al repositorio.
