# Descargador HiFi 2

App Android para descargar música de TIDAL, Qobuz y Apple Music directo a la biblioteca del teléfono, con portada, etiquetas y letras sincronizadas, y comparando la calidad descargada con la del origen cuando el servicio la informa.

**Versión actual: 1.0** (pre-release, sin probar aún en el teléfono). Ver [docs/NOTAS-1.0.md](docs/NOTAS-1.0.md).

## Qué hace

- **TIDAL y Qobuz:** pegas o compartes un enlace de álbum, canción o playlist. La app descarga en la máxima calidad que tu cuenta permite y compara cada archivo con lo que el servicio informa para esa pista.
- **Apple Music:** igual que los anteriores, pero Apple no informa la calidad real por API, así que la app no puede compararla. Eliges el codec al descargar:
  - AAC (con pérdida, siempre disponible);
  - ALAC (sin pérdida, hasta 24/192);
  - Dolby Atmos (E-AC-3);
  - Dolby Digital (AC-3).
- **Portada y etiquetas:** cada canción sale con portada, título, artista, artista del álbum, álbum, año, número de pista y disco. La app revisa que estén todas y avisa las que falten.
- **Letras:** solo las sincronizadas, en un archivo `.lrc` junto a cada canción.
- **Biblioteca:** cada álbum queda en `Artista / Año - Álbum`, con el mismo orden para los tres servicios.
- **Cola:** hasta 5 descargas a la vez, en segundo plano (sigue aunque cierres la app).

## Requisitos

- Cuenta activa en TIDAL, Qobuz o Apple Music. Para la calidad máxima, la suscripción debe incluirla.
- Para Apple Music: exportar las cookies de music.apple.com con una extensión tipo «cookies.txt» (formato Netscape) y pegarlas en Ajustes › Cuentas. Las cookies deben incluir `media-user-token`.

## Compilar

- JDK 17, Android SDK 35 y Python 3.12 en el PC. Chaquopy usa el Python 3.12 para instalar los paquetes.
- `python tools/compilar.py`, o `./gradlew :app:assembleDebug`.
- La APK se firma con `firma/debug.keystore`, propio de esta app.

## Estructura

- `app/src/main/python/motor.py`: motor de descarga, validación e importación (Python con Chaquopy).
- `app/src/main/java/cl/den/descargadorhifi/`: interfaz (`MainActivity.kt`), cola (`Cola.kt`) y servicio en primer plano (`DescargaService.kt`).
- `app/src/main/jniLibs/arm64-v8a/`: binarios para Android: `libffmpeg.so` (FFmpeg), `libmp4decrypt.so` (Bento4, para ALAC, Atmos y AC3) y `libc++_shared.so`.
- `app/libs/`: wheels locales para Android (pydantic-core, pycryptodome).
- `herramientas/`: compilación de FFmpeg para Android.
- `tools/`: scripts de compilación.

## Tokens y cuentas

Los inicios de sesión de TIDAL, Qobuz y Apple Music se guardan solo en el teléfono, en su carpeta de configuración. Nunca se suben al repositorio. El `.gitignore` excluye tokens (`*.token`) y las APK de `salida/`.

## Licencias y dependencias

- gamdl 2.4.2 (MIT): descarga desde Apple Music.
- Bento4 (GPL o licencia comercial): `mp4decrypt`. Revisar antes de distribuir la app fuera de uso privado.
- FFmpeg (LGPL/GPL según la compilación).
