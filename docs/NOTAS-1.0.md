# Descargador HiFi 2 · 1.0

**Estado: pre-release.** Compila, pero no está probado en el teléfono con cuentas reales.

## Qué incluye

- Descarga desde TIDAL, Qobuz y Apple Music, con validación de calidad contra el origen en TIDAL y Qobuz.
- Apple Music con selector de codec: AAC, ALAC, Dolby Atmos y Dolby Digital.
- Portada, etiquetas estándar y letras sincronizadas (`.lrc`) para Apple Music, con revisión de datos faltantes.
- Importación a la biblioteca en `Artista / Año - Álbum`.
- Cola de hasta 5 descargas simultáneas, en primer plano.

## Verificado

- Compila (`assembleDebug`) con gamdl 2.4.2 y las librerías para Android.
- La lógica de enlaces funciona en el PC: detección de servicio y limpieza de URLs de Apple, incluido `?i=` para canciones.
- `gamdl` se importa sin errores en el PC.
- `libffmpeg.so` es ARM64 y trae soporte para `decryption_key`.
- `mp4decrypt` (Bento4) compila para ARM64 con alineación de 16 KB.

## No verificado

- Ninguna descarga real de Apple Music (requiere cuenta con suscripción y el teléfono).
- ALAC, Atmos y AC3: el binario compila, pero no se ha descargado nada con esos codecs.
- Login de Apple con cookies reales.
- Que la app se ejecute en el teléfono con Chaquopy (versiones de pillow y demás paquetes).
- El orden final en la biblioteca con álbumes reales de Apple.

## Limitaciones conocidas

- Apple Music no informa la calidad real por API, así que sus descargas no se comparan con el origen y quedan en «Para revisar».
- gamdl 2.4.2 solo ofrece `aac-legacy`, `alac`, `atmos` y `ac3`. No hay separación entre ALAC hasta 48 kHz y hi-res.

## Para probar

1. Instalar encima de la versión anterior con `adb install -r` (no desinstalar).
2. Login de Apple: pegar las cookies en Ajustes › Cuentas.
3. Descargar un álbum en AAC y revisar: portada, etiquetas, `.lrc` y carpeta en la biblioteca.
4. Repetir con ALAC para confirmar que `mp4decrypt` funciona.
